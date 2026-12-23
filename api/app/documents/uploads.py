"""Uploads go straight to storage. The API hands out links, then checks what arrived."""

import hashlib
import logging
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from google.api_core.exceptions import NotFound

from app.db import Connection, connect
from app.documents import kinds
from app.files.steps import OPEN
from app.jobs import add, start_worker
from app.storage import bucket, upload_link

log = logging.getLogger("uploads")

LINK_LASTS = timedelta(minutes=15)
# An upload nobody finished is removed after this long.
UNFINISHED_LASTS = timedelta(days=1)


def begin(db: Connection, owner: str, filename: str, size: int, sha256: str) -> dict[str, Any]:
    """Make room for one file and return its link, or say why it can't be uploaded."""
    if reason := kinds.problem(filename, size):
        return {"filename": filename, "error": reason}
    # A file that failed before may be tried again.
    earlier = db.execute(
        "SELECT id FROM documents WHERE owner_id = %s AND sha256 = %s "
        "AND status IN ('processing', 'done') ORDER BY created_at LIMIT 1",
        [owner, sha256],
    ).fetchone()
    if earlier:
        return {
            "filename": filename,
            "error": "You already uploaded this file",
            "duplicate_of": earlier["id"],
        }
    document, content_type = uuid4(), kinds.content_type(filename)
    key = f"documents/{document}/original"
    db.execute(
        "INSERT INTO documents (id, owner_id, filename, content_type, size_bytes, sha256, "
        "storage_key) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        [document, owner, filename, content_type, size, sha256, key],
    )
    return {
        "filename": filename,
        "id": document,
        "upload": upload_link(key, content_type, size, LINK_LASTS),
    }


def complete(document: dict[str, Any]) -> None:
    """Check the stored file and start processing it. Doing this twice changes nothing."""
    if document["status"] != "uploading":
        return
    if reason := _problem(document):
        with connect() as db:
            db.execute(
                "UPDATE documents SET status = 'failed', error = %s, finished_at = now() "
                "WHERE id = %s AND status = 'uploading'",
                [reason, document["id"]],
            )
        _delete_file(document["storage_key"])
        return
    with connect() as db:
        started = db.execute(
            "UPDATE documents SET status = 'processing' WHERE id = %s AND status = 'uploading' "
            "RETURNING id",
            [document["id"]],
        ).fetchone()
        if not started:
            return
        add(db, document["owner_id"], document["id"], OPEN)
    try:
        start_worker()
    except Exception as error:
        log.exception("The worker could not be started")
        _undo(document["id"])
        raise HTTPException(503, "Processing can't start right now. Try again") from error


def _undo(document: UUID) -> None:
    """Take the work back so that the person can try again, unless another worker has begun."""
    with connect() as db:
        waiting = db.execute(
            "DELETE FROM jobs WHERE document_id = %s AND kind = %s AND attempts = 0 RETURNING id",
            [document, OPEN],
        ).fetchone()
        if waiting:
            db.execute("UPDATE documents SET status = 'uploading' WHERE id = %s", [document])


def _problem(document: dict[str, Any]) -> str | None:
    """Compare what is stored with what was promised."""
    blob = bucket().get_blob(document["storage_key"], timeout=10)
    if blob is None:
        raise HTTPException(409, "The upload hasn't finished")
    if blob.size != document["size_bytes"]:
        return "The stored file has a different size. Upload it again"
    digest = hashlib.sha256()
    head = b""
    with blob.open("rb", chunk_size=4 * 1024 * 1024) as file:
        while part := file.read(4 * 1024 * 1024):
            head = head or part[: kinds.HEAD]
            digest.update(part)
    if digest.hexdigest() != document["sha256"]:
        return "The stored file isn't the one you chose. Upload it again"
    if not kinds.looks_right(document["filename"], head):
        name = kinds.ending(document["filename"])[1:].upper()
        return f"This file isn't really a {name} file"
    return None


def remove_unfinished() -> int:
    """Delete uploads that were started long ago and never finished."""
    with connect() as db:
        rows = db.execute(
            "DELETE FROM documents WHERE status = 'uploading' AND created_at < now() - %s "
            "RETURNING storage_key",
            [UNFINISHED_LASTS],
        ).fetchall()
    for row in rows:
        _delete_file(row["storage_key"])
    return len(rows)


def _delete_file(key: str) -> None:
    try:
        bucket().blob(key).delete(timeout=10)
    except NotFound:
        pass
