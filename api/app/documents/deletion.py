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
# When a file goes without anyone asking: it is too old, or its upload was never finished.
OLD = """(created_at < now() - %(kept)s
    OR (status = 'uploading' AND created_at < now() - %(unfinished)s))"""
# The most time one worker spends on this. The next one goes on.
CLEANING_LASTS = timedelta(minutes=8)


def forget(db: Connection, document: UUID, *, only_if_old: bool = False) -> None:
    """Delete everything the database has about a file, and remember to empty its folder."""
    db.execute(
        "WITH gone AS (DELETE FROM documents WHERE id = %(id)s "  # noqa: S608 - the fixed text above
        f"AND (NOT %(only_if_old)s OR {OLD}) RETURNING id) "
        "INSERT INTO deletions (document_id) SELECT id FROM gone",
        {"id": document, "only_if_old": only_if_old} | _ages(),
    )


def _ages() -> dict[str, timedelta]:
    return {"kept": timedelta(days=get_settings().files_kept_days), "unfinished": UNFINISHED_LASTS}


def erase(document: UUID) -> bool:
    """Empty the folder of a deleted file. Safe to repeat, and to do twice at once. False when that
    had been done before."""
    settled = datetime.now(UTC) - LATE
    storage.empty(storage.folder(document))
    with connect() as db:
        first = db.execute(
            "UPDATE deletions SET erased_at = now() "
            "WHERE document_id = %s AND erased_at IS NULL RETURNING 1",
            [document],
        ).fetchone()
        db.execute(
            "DELETE FROM deletions WHERE document_id = %s AND deleted_at < %s", [document, settled]
        )
    return first is not None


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
    """Delete what is too old, and empty the folders of what was deleted. Returns how many files
    are gone now. One that fails doesn't stop the others, and is tried again by the next worker."""
    ends = monotonic() + lasts.total_seconds()
    tried: dict[Callable[[UUID], bool], list[UUID]] = {erase: [], _forget_old: []}
    gone = failed = 0
    while monotonic() < ends:
        # What people asked for comes first. Then each old file is finished before the next.
        for work, find in ((erase, _to_erase), (_forget_old, _too_old)):
            if document := find(tried[work]):
                break
        else:
            break
        tried[work].append(document)
        try:
            gone += work(document)
        except Exception as error:
            failed += 1
            log.error("Deleting %s failed: %s", document, where(error))
    if gone or failed:
        log.info("Deleted files: %d, failed: %d", gone, failed)
    return gone


def _forget_old(document: UUID) -> bool:
    """Looks again while deleting, because an upload may have been finished since it was found.
    Always False: the file is only gone once its folder is empty."""
    with connect() as db:
        forget(db, document, only_if_old=True)
    return False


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
        f"SELECT id FROM documents WHERE {OLD} "  # noqa: S608 - the fixed text above
        "AND id <> ALL(%(but)s) ORDER BY created_at LIMIT 1",
        but,
    )


def _first(query: str, but: list[UUID]) -> UUID | None:
    with connect() as db:
        row = db.execute(query, {"but": but, "late": LATE} | _ages()).fetchone()
    return row["id"] if row else None
