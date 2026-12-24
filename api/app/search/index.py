"""Gives every invoice its vector, in the background. A file is complete without it.

An invoice whose vector is empty still needs one. The search by words needs none of this: its
indexes are part of the tables, so a changed value is found by its new text at once.
"""

import logging
from time import monotonic
from typing import Any
from uuid import UUID

from app.db import Connection, connect
from app.extraction import gemini
from app.jobs import Job, JobError, Save, add, limits, start_worker
from app.jobs.queue import EMBED
from app.logs import where
from app.search import embeddings
from app.settings import get_settings

log = logging.getLogger("search")

# The values that an invoice's vector is made from.
MEANING = ("supplier", "customer", "description")
# Seconds of work in one go. The rest is another go, because a task is only held for 3 minutes.
A_GO = 60
# A key that doesn't work would otherwise fail once for every invoice.
MOST_FAILURES = 3


def queue(db: Connection, owner: str, document: UUID) -> bool:
    """Ask for the vectors that this file lacks. True when a worker has something to do.

    Runs while the document is locked. A task that is running may have read the old text, so it is
    taken from its worker and done again. What it already asked the AI is saved."""
    if not get_settings().gemini_api_key:
        return False
    add(db, owner, document, EMBED)
    db.execute(
        "UPDATE jobs SET status = 'waiting', attempts = 0, run_after = now(), claim_id = NULL, "
        "claimed_until = NULL, finished_at = NULL, error = NULL "
        "WHERE document_id = %s AND kind = %s AND status <> 'waiting'",
        [document, EMBED],
    )
    return True


def renew(db: Connection, owner: str, document: UUID, invoice: UUID) -> bool:
    """Forget the vector of a text that a person has changed, and ask for a new one."""
    db.execute("UPDATE invoices SET embedding = NULL WHERE id = %s", [invoice])
    return queue(db, owner, document)


def wake() -> None:
    """Start a worker for the new vectors. Without one, they wait for the next worker."""
    try:
        start_worker()
    except Exception as error:
        log.error("The worker could not be started: %s", where(error))


def queue_missing() -> int:
    """Files that were read before there was a search or a key, and those that failed yesterday."""
    if not get_settings().gemini_api_key:
        return 0
    with connect() as db:
        rows = db.execute(
            "SELECT id, owner_id FROM documents WHERE status IN ('done', 'failed') "
            "AND id IN (SELECT document_id FROM invoices WHERE embedding IS NULL) "
            "AND NOT EXISTS (SELECT 1 FROM jobs WHERE document_id = documents.id AND kind = %s "
            "AND NOT (status = 'failed' AND finished_at < now() - interval '1 day')) "
            "ORDER BY id FOR NO KEY UPDATE SKIP LOCKED",
            [EMBED],
        ).fetchall()
        for row in rows:
            queue(db, row["owner_id"], row["id"])
    return len(rows)


def embed_invoices(job: Job) -> Save:
    """One request for each invoice without a vector. Each is saved at once, so that a limit in
    the middle doesn't hold back those that are ready."""
    ends = monotonic() + A_GO
    failed: list[UUID] = []
    problem = ""
    saved = False
    while len(failed) < MOST_FAILURES and (row := _next(job.document_id, failed)):
        # A task whose worker died has the next one for itself. One invoice at a time, so that new
        # uploads don't wait for the whole file.
        if monotonic() > ends or (job.died and saved):
            raise limits.Paused("More invoices of this file are left", limits.now())
        request = embeddings.for_invoice(row["supplier"], row["customer"], row["lines"])
        assert request  # noqa: S101 - `_next` only returns invoices with some text
        try:
            vector = _vector(job, request)
        except JobError as error:
            if error.retry:
                raise
            failed.append(row["id"])
            problem = str(error)
            continue
        with connect() as db:
            # Not if a person changed the invoice in the meantime. Then it comes up again.
            db.execute(
                "UPDATE invoices SET embedding = %s::vector WHERE id = %s AND revision = %s",
                [vector, row["id"], row["revision"]],
            )
        saved = True
    if failed:
        raise JobError(problem, retry=False)
    return lambda db: None


def _next(document: UUID, but: list[UUID]) -> dict[str, Any] | None:
    with connect() as db:
        return db.execute(
            "SELECT * FROM (SELECT id, revision, position, supplier, customer, "
            "ARRAY(SELECT description FROM line_items WHERE invoice_id = invoices.id "
            "AND description IS NOT NULL ORDER BY position) AS lines "
            "FROM invoices WHERE document_id = %s AND embedding IS NULL AND id <> ALL(%s)) AS one "
            "WHERE supplier IS NOT NULL OR customer IS NOT NULL OR lines <> '{}' "
            "ORDER BY position LIMIT 1",
            [document, but],
        ).fetchone()


def _vector(job: Job, request: dict[str, Any]) -> str:
    """The saved vector of exactly this text, or a new one."""
    fingerprint = gemini.fingerprint(request, embeddings.MODEL)
    with connect() as db:
        known = db.execute(
            "SELECT reply FROM ai_calls WHERE document_id = %s AND request_hash = %s "
            "AND outcome = 'ok' LIMIT 1",
            [job.document_id, fingerprint],
        ).fetchone()
    if known:
        return str(known["reply"])
    limits.take_call(embeddings.MODEL)
    answer = embeddings.ask(request)
    with connect() as db:
        # From `documents`, because the file may have been deleted in the meantime.
        db.execute(
            "INSERT INTO ai_calls (owner_id, document_id, model, prompt_version, request_hash, "
            "outcome, reply, input_tokens, duration_ms) SELECT owner_id, id, %s, %s, %s, %s, %s, "
            "%s, %s FROM documents WHERE id = %s FOR KEY SHARE ON CONFLICT DO NOTHING",
            [
                embeddings.MODEL,
                embeddings.VERSION,
                fingerprint,
                answer.outcome,
                answer.text,
                answer.input_tokens,
                answer.milliseconds,
                job.document_id,
            ],
        )
    if answer.limit:
        raise limits.refused(embeddings.MODEL, for_today=answer.limit == "day", wait=answer.wait)
    limits.answered(embeddings.MODEL)
    if answer.problem or not answer.text:
        raise JobError(answer.problem or "The AI didn't answer", retry=answer.retry)
    return answer.text
