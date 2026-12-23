"""The steps after a page has been read: ask the AI about it, then put the file together."""

from uuid import UUID

from app import results
from app.db import Connection, connect
from app.extraction import gemini
from app.extraction.interpret import interpret
from app.extraction.reply import PageReply
from app.files.page import WORDS, Word
from app.files.steps import image_key, words_key
from app.jobs import Job, JobError, Save
from app.schema.result import DocumentResult
from app.storage import bucket


def extract_page(job: Job) -> Save:
    """Make sure a usable reply for this page is saved. An earlier one is used again."""
    assert job.page_number  # noqa: S101 - this step is only queued for pages
    with connect() as db:
        page = db.execute(
            "SELECT text FROM pages WHERE document_id = %s AND page_number = %s",
            [job.document_id, job.page_number],
        ).fetchone()
    if page is None:
        raise JobError("This page was not read", retry=False)
    if not page["text"].strip():
        # A blank page. There is nothing to ask about.
        return lambda db: None
    image = bucket().blob(image_key(job.document_id, job.page_number)).download_as_bytes(timeout=30)
    request = gemini.build(page["text"], image)
    fingerprint = gemini.fingerprint(request)
    with connect() as db:
        known = db.execute(
            "SELECT 1 FROM ai_calls WHERE document_id = %s AND page_number = %s "
            "AND request_hash = %s AND outcome = 'ok'",
            [job.document_id, job.page_number, fingerprint],
        ).fetchone()
    if not known:
        answer = gemini.ask(request)
        # Saved at once, whatever happens next, so that no paid-for reply is lost or repeated.
        with connect() as db:
            db.execute(
                "INSERT INTO ai_calls (owner_id, document_id, page_number, model, prompt_version, "
                "request_hash, outcome, reply, input_tokens, output_tokens, duration_ms) "
                "SELECT owner_id, id, %s, %s, %s, %s, %s, %s, %s, %s, %s "
                "FROM documents WHERE id = %s ON CONFLICT DO NOTHING",
                [
                    job.page_number,
                    gemini.MODEL,
                    gemini.PROMPT,
                    fingerprint,
                    answer.outcome,
                    answer.text.replace("\0", "") if answer.text else None,
                    answer.input_tokens,
                    answer.output_tokens,
                    answer.milliseconds,
                    job.document_id,
                ],
            )
        if answer.problem:
            raise JobError(answer.problem, retry=answer.retry)
    return lambda db: None


def build_result(job: Job) -> Save:
    """Turn every page's reply into one result. Joining pages into invoices arrives with #26."""
    with connect() as db:
        replies = db.execute(
            "SELECT DISTINCT ON (page_number) page_number, reply FROM ai_calls "
            "WHERE document_id = %s AND outcome = 'ok' AND model = %s AND prompt_version = %s "
            "ORDER BY page_number, created_at DESC",
            [job.document_id, gemini.MODEL, gemini.PROMPT],
        ).fetchall()
    invoices = [
        invoice
        for row in replies
        for invoice in interpret(
            PageReply.model_validate_json(row["reply"]),
            _words(job.document_id, row["page_number"]),
            row["page_number"],
        )
    ]
    result = DocumentResult(schema_version=1, invoices=tuple(invoices))

    def save(db: Connection) -> None:
        results.save(db, job.owner_id, job.document_id, result)

    return save


def _words(document: UUID, page: int) -> tuple[Word, ...]:
    data = bucket().blob(words_key(document, page)).download_as_bytes(timeout=30)
    return WORDS.validate_json(data)
