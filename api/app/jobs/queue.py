"""The queue: add, claim, save, fail. Every function here is one short transaction."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from app.db import Connection, connect
from app.jobs.limits import SHORT, Paused

# Longer than any step may take. A claim older than this belonged to a worker that died.
CLAIM = timedelta(minutes=3)
# How long to wait after each failed try. When they run out, the task has failed.
WAITS = (timedelta(seconds=2), timedelta(seconds=15), timedelta(seconds=60))
TRIES = len(WAITS) + 1

# The task that puts a file together. It waits until the file has no other task left.
LAST = "build_result"
# Tasks for the whole file that each wait until no earlier task is left, in this order.
IN_TURN = ("check_result", "check_again", LAST)
# These can only improve a result. Without them the file is still complete.
OPTIONAL = ["check_result", "check_again", "reread_page", "reread_hard_page"]
# This one isn't part of reading a file. Nothing waits for it, and the file's status ignores it.
EMBED = "embed_invoices"
_order = "ARRAY[" + ", ".join(f"'{kind}'" for kind in IN_TURN) + "]"
# Any other kind has no position, so it counts as earlier than all of these.
READY = f"""
    (array_position({_order}, kind) IS NULL OR NOT EXISTS (
        SELECT 1 FROM jobs other WHERE other.document_id = jobs.document_id
            AND other.kind <> '{EMBED}'
            AND other.status IN ('waiting', 'running')
            AND coalesce(array_position({_order}, other.kind), 0)
                < array_position({_order}, jobs.kind)))
"""  # noqa: S608 - the kinds are the fixed texts above

# Saved replies and scans older than this aren't used again. Takes the document's ID.
FRESH_SINCE = "coalesce((SELECT fresh_since FROM documents WHERE id = %s), '-infinity')"


@dataclass(frozen=True)
class Job:
    id: UUID
    claim_id: UUID
    owner_id: str
    document_id: UUID
    page_number: int | None
    kind: str
    attempts: int
    # Whether a worker died while it had this task. It may have been this task that ended it.
    died: bool = False


class JobError(Exception):
    """A failure to show the person, in plain words and without any text from the file."""

    def __init__(self, message: str, *, retry: bool) -> None:
        super().__init__(message)
        self.retry = retry


type Save = Callable[[Connection], None]
"""Writes a step's result. It runs in the same transaction that marks the task as done."""
type Step = Callable[[Job], Save]
"""Does the slow part, with no transaction open, and returns how to save it."""


def add(
    db: Connection,
    owner_id: str,
    document_id: UUID,
    kind: str,
    pages: Iterable[int] | None = None,
) -> None:
    """Queue one task for the whole file, or one for each page. Adding a task twice does nothing."""
    numbers: list[int | None] = [None] if pages is None else [*pages]
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO jobs (owner_id, document_id, kind, page_number) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (document_id, kind, page_number) DO NOTHING",
            [(owner_id, document_id, kind, page) for page in numbers],
        )


def redo(db: Connection, owner_id: str, document_id: UUID, kind: str, page: int | None) -> None:
    """Queue a task again after it was done, because what it worked from has changed."""
    add(db, owner_id, document_id, kind, None if page is None else [page])
    db.execute(
        "UPDATE jobs SET status = 'waiting', attempts = 0, run_after = now(), finished_at = NULL, "
        "error = NULL WHERE document_id = %s AND kind = %s "
        "AND page_number IS NOT DISTINCT FROM %s AND status IN ('done', 'failed')",
        [document_id, kind, page],
    )


def claim(skip: Iterable[str] = (), *, beside: bool = False) -> Job | None:
    """Take the next task that is due, of any kind but these. SKIP LOCKED means two workers never
    take the same one.

    A task whose worker died comes first, also after a pause or another try. To run `beside` others
    it is refused, and so is every task after it, or its turn alone would never come.

    The search can wait, so its tasks come after all others, also those whose worker died."""
    with connect() as db:
        row = db.execute(
            f"""
            WITH next AS (
                SELECT id AS next_id, alone OR status = 'running' AS died FROM jobs
                WHERE ((status = 'waiting' AND run_after <= now())
                    OR (status = 'running' AND claimed_until < now()))
                    AND kind <> ALL(%(skip)s) AND {READY}
                ORDER BY kind = '{EMBED}', alone OR status = 'running' DESC, run_after,
                    page_number NULLS FIRST
                LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE jobs SET status = 'running', attempts = attempts + 1,
                claim_id = %(claim)s, claimed_until = now() + %(lasts)s, alone = died
            FROM next WHERE id = next_id AND NOT (died AND %(beside)s)
            RETURNING id, claim_id, owner_id, document_id, page_number, kind, attempts, died
            """,  # noqa: S608 - READY and EMBED are the fixed texts above
            {"claim": uuid4(), "lasts": CLAIM, "skip": [*skip], "beside": beside},
        ).fetchone()
    return Job(**row) if row else None


def next_due(skip: Iterable[str] = ()) -> timedelta | None:
    """How long until `claim(skip)` can take a task, or None when no such work is left."""
    with connect() as db:
        row = db.execute(
            f"""
            SELECT min(CASE status WHEN 'waiting' THEN run_after ELSE claimed_until END) - now()
                AS wait
            FROM jobs WHERE status IN ('waiting', 'running')
                AND kind <> ALL(%(skip)s) AND {READY}
            """,  # noqa: S608 - READY is the fixed text above
            {"skip": [*skip]},
        ).fetchone()
    assert row  # noqa: S101 - an aggregate always returns a row
    wait: timedelta | None = row["wait"]
    return wait


def finish(job: Job, save: Save) -> bool:
    """Save the result and mark the task done, together. False if the claim was lost."""
    with connect() as db:
        if not _still_ours(db, job):
            return False
        save(db)
        db.execute(
            "UPDATE jobs SET status = 'done', claim_id = NULL, claimed_until = NULL, error = NULL, "
            "alone = false, finished_at = now() WHERE id = %s",
            [job.id],
        )
        record(db, job, f"{job.kind}_done")
        _close_document(db, job)
    return True


def fail(job: Job, message: str, *, retry: bool) -> bool:
    """Put the task back to try later, or give up on it. The other pages carry on either way."""
    again = retry and job.attempts < TRIES
    with connect() as db:
        if not _still_ours(db, job):
            return False
        db.execute(
            "UPDATE jobs SET status = %s, claim_id = NULL, claimed_until = NULL, error = %s, "
            "run_after = now() + %s, alone = alone AND %s, "
            "finished_at = CASE WHEN %s THEN NULL ELSE now() END WHERE id = %s",
            [
                "waiting" if again else "failed",
                message,
                WAITS[job.attempts - 1] if again else timedelta(0),
                again,
                again,
                job.id,
            ],
        )
        record(db, job, f"{job.kind}_{'retry' if again else 'failed'}", message)
        _close_document(db, job)
    return True


def pause(job: Job, reason: Paused) -> bool:
    """Put the task back until a limit resets. This doesn't count as a try, or as a failure."""
    wait = reason.wait
    with connect() as db:
        if not _still_ours(db, job):
            return False
        db.execute(
            "UPDATE jobs SET status = 'waiting', attempts = attempts - 1, claim_id = NULL, "
            "claimed_until = NULL, error = NULL, run_after = now() + %s WHERE id = %s",
            [wait, job.id],
        )
        if wait > SHORT:
            record(db, job, "paused", str(reason))
        if wait > SHORT and job.kind != EMBED:
            # In the same transaction, or a stop right after it would leave the file waiting
            # without a word.
            db.execute(
                "UPDATE documents SET paused_until = %s, paused_why = %s "
                "WHERE id = %s AND status = 'processing'",
                [reason.until, str(reason), job.document_id],
            )
    # The same task for other pages would only find the same limit. Their files are told first: if
    # the worker stops in between, those tasks are still due and find the limit themselves.
    others = {"kind": job.kind, "owner": job.owner_id if reason.owner_only else None}
    if wait > SHORT and job.kind != EMBED:
        # A file that is just saving a page is waited for, or nobody would be told that it pauses.
        # No task is locked here, and files always in the same order, so this can't deadlock.
        with connect() as db:
            db.execute(
                "UPDATE documents SET paused_until = %(until)s, paused_why = %(why)s "
                "WHERE id IN (SELECT id FROM documents WHERE status = 'processing' "
                "AND paused_until IS DISTINCT FROM %(until)s "
                "AND owner_id = coalesce(%(owner)s, owner_id) AND id IN (SELECT document_id "
                "FROM jobs WHERE status = 'waiting' AND kind = %(kind)s) "
                "ORDER BY id FOR NO KEY UPDATE)",
                others | {"until": reason.until, "why": str(reason)},
            )
    # A task that someone else holds is skipped: it is being taken, and will find the limit itself.
    with connect() as db:
        db.execute(
            "UPDATE jobs SET run_after = now() + %(wait)s WHERE id IN (SELECT id FROM jobs "
            "WHERE status = 'waiting' AND kind = %(kind)s AND run_after < now() + %(wait)s "
            "AND owner_id = coalesce(%(owner)s, owner_id) FOR UPDATE SKIP LOCKED)",
            others | {"wait": wait},
        )
    return True


def record(db: Connection, job: Job, event: str, detail: str | None = None) -> None:
    db.execute(
        "INSERT INTO processing_history (owner_id, document_id, page_number, event, detail) "
        "VALUES (%s, %s, %s, %s, %s)",
        [job.owner_id, job.document_id, job.page_number, event, detail],
    )


def _still_ours(db: Connection, job: Job) -> bool:
    """Lock the document, then the task. A task another worker has taken over is not ours."""
    # The document's lock lets the last two tasks of a file finish one after the other, so the
    # second one sees that nothing is left. This kind of lock doesn't block adding pages.
    db.execute("SELECT 1 FROM documents WHERE id = %s FOR NO KEY UPDATE", [job.document_id])
    return (
        db.execute(
            "SELECT 1 FROM jobs WHERE id = %s AND claim_id = %s FOR UPDATE", [job.id, job.claim_id]
        ).fetchone()
        is not None
    )


def _close_document(db: Connection, job: Job) -> None:
    """When no task is left, say how the file ended. Failed pages are named, never hidden."""
    if job.kind == EMBED:
        return
    db.execute(
        """
        WITH tasks AS (
            SELECT count(*) FILTER (WHERE status IN ('waiting', 'running')) AS left_to_do,
                array_agg(DISTINCT page_number ORDER BY page_number)
                    FILTER (WHERE status = 'failed' AND page_number IS NOT NULL) AS failed_pages,
                count(DISTINCT page_number) AS pages,
                min(error) FILTER (WHERE status = 'failed' AND page_number IS NULL) AS file_error
            FROM jobs WHERE document_id = %(document)s AND kind <> %(embed)s
                AND NOT (status = 'failed' AND kind = ANY(%(optional)s))
        )
        UPDATE documents SET finished_at = now(), paused_until = NULL, paused_why = NULL,
            status = CASE WHEN file_error IS NOT NULL
                OR (pages > 0 AND cardinality(failed_pages) = pages) THEN 'failed' ELSE 'done' END,
            error = CASE WHEN file_error IS NOT NULL THEN file_error
                WHEN cardinality(failed_pages) = pages THEN 'No page could be read'
                WHEN cardinality(failed_pages) = 1
                THEN format('Partly done. Page %%s could not be read', failed_pages[1])
                WHEN cardinality(failed_pages) > 1
                THEN format('Partly done. %%s of %%s pages could not be read: %%s%%s',
                    cardinality(failed_pages), pages, array_to_string(failed_pages[:10], ', '),
                    CASE WHEN cardinality(failed_pages) > 10 THEN ' and more' ELSE '' END) END
        FROM tasks WHERE id = %(document)s AND left_to_do = 0
        """,
        {"document": job.document_id, "optional": OPTIONAL, "embed": EMBED},
    )
