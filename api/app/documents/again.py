"""Reads a file again: only what failed, or everything. See docs/documents.md."""

from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException
from psycopg.types.json import Json

from app import results
from app.db import Connection
from app.files.steps import CHECK, OPEN
from app.jobs import LAST, add, redo
from app.jobs.queue import EMBED, OPTIONAL

type What = Literal["failed", "all"]


def begin(db: Connection, document: dict[str, Any], what: What, *, fresh: bool) -> bool:
    """Queue the work. False when the file is being read already, so a second press does nothing."""
    owner, file = document["owner_id"], document["id"]
    # `finished_at` stays: it tells the pages that are read now from those that were finished.
    started = db.execute(
        "UPDATE documents SET status = 'processing', error = NULL, "
        "fresh_since = CASE WHEN %s THEN now() ELSE fresh_since END "
        "WHERE id = %s AND status IN ('done', 'failed') RETURNING id",
        [fresh, file],
    ).fetchone()
    if not started:
        return False
    if not has_tasks(db, file):
        # It was refused when it arrived, and wasn't kept.
        raise HTTPException(409, "This file wasn't kept. Upload it again")
    _remember(db, document)
    if what == "all":
        db.execute("DELETE FROM jobs WHERE document_id = %s", [file])
        add(db, owner, file, OPEN)
    else:
        _only_failed(db, owner, file)
    db.execute(
        "INSERT INTO processing_history (owner_id, document_id, event, detail) "
        "VALUES (%s, %s, 'read_again', %s)",
        [owner, file, f"{what}{', fresh' if fresh else ''}"],
    )
    return True


def has_tasks(db: Connection, file: UUID) -> bool:
    query = "SELECT 1 FROM jobs WHERE document_id = %s LIMIT 1"
    return db.execute(query, [file]).fetchone() is not None


def _only_failed(db: Connection, owner: str, file: UUID) -> None:
    failed = db.execute(
        "SELECT kind, page_number FROM jobs WHERE document_id = %s AND status = 'failed' "
        "AND kind <> ALL(%s)",
        [file, [*OPTIONAL, EMBED]],
    ).fetchall()
    if not failed:
        raise HTTPException(409, "Nothing in this file failed")
    for task in failed:
        redo(db, owner, file, task["kind"], task["page_number"])
    pages = [task["page_number"] for task in failed if task["page_number"]]
    if pages:
        # A page that is read again may need a second reading again. No other page gets one.
        db.execute(
            "DELETE FROM jobs WHERE document_id = %s AND kind = ANY(%s) "
            "AND (page_number IS NULL OR page_number = ANY(%s))",
            [file, OPTIONAL, pages],
        )
        add(db, owner, file, CHECK)
        redo(db, owner, file, LAST, None)


def _remember(db: Connection, document: dict[str, Any]) -> None:
    """Keep the result as it is now, with the corrections in it."""
    result = results.load(db, document["id"])
    if result.invoices:
        db.execute(
            "INSERT INTO earlier_results (owner_id, document_id, result, error) "
            "VALUES (%s, %s, %s, %s)",
            [
                document["owner_id"],
                document["id"],
                Json(result.model_dump(mode="json")),
                document["error"],
            ],
        )
