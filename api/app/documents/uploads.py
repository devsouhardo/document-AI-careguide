"""Uploads go straight to storage. The API hands out links, then checks what arrived."""

import hashlib
import logging
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.db import Connection, connect
from app.documents import kinds
from app.files.steps import OPEN
from app.jobs import add, limits, start_worker
from app.logs import where
from app.storage import bucket, empty, folder, upload_link

log = logging.getLogger("uploads")

LINK_LASTS = timedelta(minutes=15)


def begin(db: Connection, owner: str, filename: str, size: int, sha256: str) -> dict[str, Any]:
    """Make room for one file and return its link, or say why it can't be uploaded."""
    if reason := kinds.problem(filename, size):
        return {"filename": filename, "error": reason}
    # One at a time for each person, or the same file sent twice at once would become two.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 43))", [owner])
    if again := _unfinished(db, owner, filename, size, sha256):
        # The link never replaces a file. If the first try did arrive, there is nothing to send.
        there = bucket().get_blob(again["storage_key"], timeout=10) is not None
        link = upload_link(again["storage_key"], again["content_type"], size, LINK_LASTS)
        return {"filename": filename, "id": again["id"], "upload": None if there else link}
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
    if reason := limits.take_file(db, owner):
        return {"filename": filename, "error": reason}
    document, content_type = uuid4(), kinds.content_type(filename)
    key = f"{folder(document)}original"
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


def _unfinished(
    db: Connection, owner: str, filename: str, size: int, sha256: str
) -> dict[str, Any] | None:
    """The same file, begun before and not finished. Its time starts again, so that it isn't
    removed as unfinished right now."""
    return db.execute(
        "UPDATE documents SET created_at = now() WHERE status = 'uploading' AND id = ("
        "SELECT id FROM documents one WHERE owner_id = %(owner)s AND sha256 = %(sha256)s "
        "AND filename = %(filename)s AND size_bytes = %(size)s AND status = 'uploading' "
        "AND NOT EXISTS (SELECT 1 FROM documents WHERE owner_id = one.owner_id "
        "AND sha256 = one.sha256 AND status IN ('processing', 'done')) "
        "ORDER BY created_at LIMIT 1) RETURNING id, storage_key, content_type",
        {"owner": owner, "sha256": sha256, "filename": filename, "size": size},
    ).fetchone()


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
        empty(folder(document["id"]))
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
        log.error("The worker could not be started: %s", where(error))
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
    return kinds.mismatch(document["filename"], head)
