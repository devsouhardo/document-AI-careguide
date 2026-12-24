"""The only way a file is deleted, whether a person asked for it or it is too old.

First the document goes from the database, with everything that points at it, and its ID goes into
`deletions`. That is one transaction. Then a worker empties its folder in storage, and tries again
until that has worked. docs/security.md explains it.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID

from app import storage
from app.db import Connection, connect
from app.logs import where
from app.settings import get_settings

log = logging.getLogger("deletion")

# An upload nobody finished is removed after this long.
UNFINISHED_LASTS = timedelta(days=1)
# Something can still arrive after a file is deleted: an upload link works for 15 minutes, and a
# worker may be in the middle of a page. So the folder is emptied once more after this long, when
# nothing can come any more.
LATE = timedelta(days=1)
# The most time one worker spends on this. The next one goes on.
CLEANING_LASTS = timedelta(minutes=8)


def forget(db: Connection, document: UUID) -> None:
    """Delete everything the database has about a file, and remember to empty its folder."""
    db.execute(
        "WITH gone AS (DELETE FROM documents WHERE id = %s RETURNING id) "
        "INSERT INTO deletions (document_id) SELECT id FROM gone",
        [document],
    )


def erase(document: UUID) -> None:
    """Empty the folder of a deleted file. Safe to repeat, and to do twice at once."""
    settled = datetime.now(UTC) - LATE
    storage.empty(storage.folder(document))
    with connect() as db:
        db.execute("UPDATE deletions SET erased_at = now() WHERE document_id = %s", [document])
        db.execute(
            "DELETE FROM deletions WHERE document_id = %s AND deleted_at < %s", [document, settled]
        )


def came_late(document: UUID) -> None:
    """A task has lost its place. If that is because the file was deleted, the task may have put
    something in storage since, so empty the folder again."""
    try:
        with connect() as db:
            # Null first, so that another worker does it if this one fails.
            deleted = db.execute(
                "UPDATE deletions SET erased_at = NULL WHERE document_id = %s RETURNING 1",
                [document],
            ).fetchone()
        if deleted:
            erase(document)
    except Exception as error:
        log.error("Emptying the folder of %s failed: %s", document, where(error))


def clean_up(lasts: timedelta = CLEANING_LASTS) -> int:
    """Delete what is too old, and empty the folders of what was deleted. Returns how many files are
    gone. One that fails doesn't stop the others, and is tried again by the next worker."""
    ends = monotonic() + lasts.total_seconds()
    tried: dict[Callable[[UUID], None], list[UUID]] = {erase: [], _forget_old: []}
    failed = 0
    while monotonic() < ends:
        # What people asked for comes first. Then each old file is finished before the next.
        for work, find in ((erase, _to_erase), (_forget_old, _too_old)):
            if document := find(tried[work]):
                break
        else:
            break
        tried[work].append(document)
        try:
            work(document)
        except Exception as error:
            failed += 1
            log.error("Deleting %s failed: %s", document, where(error))
    if any(tried.values()):
        log.info("Deleted files: %d, failed: %d", len(tried[erase]), failed)
    return len(tried[erase])


def _forget_old(document: UUID) -> None:
    with connect() as db:
        forget(db, document)


def _to_erase(but: list[UUID]) -> UUID | None:
    return _first(
        "SELECT document_id AS id FROM deletions "
        "WHERE (erased_at IS NULL OR deleted_at < now() - %(late)s) "
        "AND document_id <> ALL(%(but)s) "
        "ORDER BY erased_at IS NOT NULL, deleted_at LIMIT 1",
        but,
    )


def _too_old(but: list[UUID]) -> UUID | None:
    return _first(
        "SELECT id FROM documents WHERE (created_at < now() - %(kept)s "
        "OR (status = 'uploading' AND created_at < now() - %(unfinished)s)) "
        "AND id <> ALL(%(but)s) ORDER BY created_at LIMIT 1",
        but,
    )


def _first(query: str, but: list[UUID]) -> UUID | None:
    with connect() as db:
        row = db.execute(
            query,
            {
                "but": but,
                "late": LATE,
                "kept": timedelta(days=get_settings().files_kept_days),
                "unfinished": UNFINISHED_LASTS,
            },
        ).fetchone()
    return row["id"] if row else None
