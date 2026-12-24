"""The steps after a page has been read: ask the AI about it, then put the file together."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any
from uuid import UUID

from psycopg.types.json import Json
from pydantic import BaseModel

from app import corrections
from app.checks import coverage
from app.db import Connection, connect
from app.extraction import gemini, headings, reread, tables
from app.extraction.assemble import ReadPage, assemble
from app.extraction.places import Places
from app.extraction.reply import PageReply
from app.files import apart, sheets
from app.files.page import WORDS, UnreadableFile, Word
from app.files.steps import EXTRACT, SCAN, download, image_key, kind_of, words_key
from app.jobs import Job, JobError, Save, add, limits
from app.jobs.queue import FRESH_SINCE, TRIES, record
from app.schema.result import Box, DocumentResult
from app.search import index
from app.storage import bucket

AMOUNTS = ("quantity", "unit_price", "amount")
REREAD, CHECK_AGAIN, REREAD_HARD = "reread_page", "check_again", "reread_hard_page"


def extract_page(job: Job) -> Save:
    """Make sure a usable reply for this page is saved. An earlier one is used again."""
    page = _page(job)
    if not page["text"].strip():
        # A blank page. There is nothing to ask about.
        return lambda db: None
    request, prompt = _request(job, page)
    reply = _reply(job, request, prompt, PageReply)
    doubtful = page["text_source"] == "digital" and sees_other_amounts(reply, page["text"])
    number = job.page_number or 0
    alone = assemble([ReadPage(number, page["text"], _words(job.document_id, number), reply)])

    def save(db: Connection) -> None:
        # Another reading of the page belongs to what it said before.
        db.execute(
            "UPDATE pages SET request_hash = %s, reread_hashes = '{}' "
            "WHERE document_id = %s AND page_number = %s",
            [gemini.fingerprint(request), job.document_id, number],
        )
        corrections.save_page(db, job.owner_id, job.document_id, number, alone)
        if doubtful:
            add(db, job.owner_id, job.document_id, SCAN, [number])

    return save


def _page(job: Job) -> dict[str, Any]:
    with connect() as db:
        page = db.execute(
            "SELECT text, text_source FROM pages WHERE document_id = %s AND page_number = %s",
            [job.document_id, job.page_number],
        ).fetchone()
    if page is None:
        raise JobError("This page was not read", retry=False)
    return page


def _request(job: Job, page: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """What any model is asked about a page. It is made from the page alone, so a second reading
    can't learn what the first one said."""
    assert job.page_number  # noqa: S101 - only called for pages
    image = bucket().blob(image_key(job.document_id, job.page_number)).download_as_bytes(timeout=30)
    if page["text_source"] == "digital":
        return gemini.build(page["text"], image), gemini.PROMPT
    return gemini.build(None, image), gemini.SCAN_PROMPT


def reread_page(job: Job) -> Save:
    return _reread(job, reread.SECOND)


def reread_hard_page(job: Job) -> Save:
    return _reread(job, reread.HARDEST)


def _reread(job: Job, model: str) -> Save:
    """Have another model read the page. Without an answer the page simply goes to a person."""
    request, prompt = _request(job, _page(job))
    request = gemini.for_model(request, model)
    try:
        _reply(job, request, prompt, PageReply, model)
    except limits.Paused as pause:
        # The file is complete without this reading, so it doesn't wait until tomorrow for it.
        if pause.wait <= limits.SHORT:
            raise
        why = str(pause)
        return lambda db: record(db, job, "reread_given_up", why)
    except JobError as error:
        if error.retry and job.attempts < TRIES:
            raise
        why = str(error)
        return lambda db: record(db, job, "reread_given_up", why)

    def save(db: Connection) -> None:
        db.execute(
            "UPDATE pages SET reread_hashes = reread_hashes || %s "
            "WHERE document_id = %s AND page_number = %s AND NOT reread_hashes @> %s",
            [
                hashes := [gemini.fingerprint(request, model)],
                job.document_id,
                job.page_number,
                hashes,
            ],
        )

    return save


def check_result(job: Job) -> Save:
    """Choose the pages that another model should read, before the result is shown."""
    result = _assembled(job.document_id)[1]
    new = _just_read(job.document_id)
    doubtful = [page for page in reread.doubtful_pages(result) if page in new]
    pages = doubtful[: reread.MOST_PAGES[reread.SECOND]]

    def save(db: Connection) -> None:
        if pages:
            add(db, job.owner_id, job.document_id, REREAD, pages)
            add(db, job.owner_id, job.document_id, CHECK_AGAIN)

    return save


def check_again(job: Job) -> Save:
    """The strongest model reads only what is still doubtful and where the two others disagree.
    When they agree, a third reading has nothing to settle."""
    read, result = _assembled(job.document_id)
    new = _just_read(job.document_id)
    split = {
        page.number
        for page in read
        if page.others
        and page.number in new
        and not all(reread.settle(page.reply, page.others, page.words, page.number).agreed)
    }
    doubtful = [page for page in reread.doubtful_pages(result) if page in split]
    pages = doubtful[: reread.MOST_PAGES[reread.HARDEST]]

    def save(db: Connection) -> None:
        if pages:
            add(db, job.owner_id, job.document_id, REREAD_HARD, pages)

    return save


def _just_read(document: UUID) -> set[int]:
    """The pages read since the file was last finished. All of them, the first time."""
    with connect() as db:
        rows = db.execute(
            "SELECT page_number FROM jobs JOIN documents ON documents.id = document_id "
            "WHERE document_id = %s AND kind = %s AND jobs.status = 'done' "
            "AND (documents.finished_at IS NULL OR jobs.finished_at > documents.finished_at)",
            [document, EXTRACT],
        ).fetchall()
    return {row["page_number"] for row in rows}


def sees_other_amounts(reply: PageReply, text: str) -> bool:
    """Whether the AI copied an amount from the picture that the page's own text doesn't have."""
    everywhere = Box(left=0, top=0, right=1, bottom=1)
    places = Places([Word(text=word, box=everywhere) for word in text.split()])
    cells = [
        cell
        for invoice in reply.invoices
        for cell in (
            *(invoice.subtotal, invoice.tax, invoice.total),
            *(getattr(line, name) for line in invoice.lines for name in AMOUNTS),
        )
    ]
    return any(cell.printed and not places.find(cell.printed) for cell in cells)


def _reply[R: BaseModel](
    job: Job, request: dict[str, Any], prompt: str, shape: type[R], model: str = gemini.MODEL
) -> R:
    """The saved reply to exactly this request, or a new one."""
    fingerprint = gemini.fingerprint(request, model)
    with connect() as db:
        known = db.execute(
            "SELECT reply FROM ai_calls WHERE document_id = %s "  # noqa: S608 - only a fixed text is put in
            "AND page_number IS NOT DISTINCT FROM %s "
            "AND request_hash = %s AND outcome = 'ok' AND replaced_at IS NULL "
            f"AND created_at >= {FRESH_SINCE}",
            [job.document_id, job.page_number, fingerprint, job.document_id],
        ).fetchone()
    if known:
        return shape.model_validate_json(known["reply"])
    limits.take_call(model)
    answer = gemini.ask(request, shape, model)
    # Saved at once, whatever happens next, so that no paid-for reply is lost or repeated.
    with connect() as db:
        if answer.outcome == "ok":
            # The earlier reply was in use until now, in case there was no fresh one.
            db.execute(
                "UPDATE ai_calls SET replaced_at = now() WHERE document_id = %s "  # noqa: S608 - only a fixed text is put in
                "AND page_number IS NOT DISTINCT FROM %s AND request_hash = %s "
                "AND outcome = 'ok' AND replaced_at IS NULL "
                f"AND created_at < {FRESH_SINCE}",
                [job.document_id, job.page_number, fingerprint, job.document_id],
            )
        db.execute(
            "INSERT INTO ai_calls (owner_id, document_id, page_number, model, prompt_version, "
            "request_hash, outcome, reply, input_tokens, output_tokens, duration_ms) "
            "SELECT owner_id, id, %s, %s, %s, %s, %s, %s, %s, %s, %s "
            # Locked, so that nothing is written for a file that is being deleted.
            "FROM documents WHERE id = %s FOR KEY SHARE ON CONFLICT DO NOTHING",
            [
                job.page_number,
                model,
                prompt,
                fingerprint,
                answer.outcome,
                answer.text.replace("\0", "") if answer.text else None,
                answer.input_tokens,
                answer.output_tokens,
                answer.milliseconds,
                job.document_id,
            ],
        )
    if answer.limit:
        raise limits.refused(model, for_today=answer.limit == "day", wait=answer.wait)
    limits.answered(model)
    if answer.problem:
        raise JobError(answer.problem, retry=answer.retry)
    return shape.model_validate_json(answer.text or "")


def read_sheets(job: Job) -> Save:
    """Read a whole spreadsheet. The AI is only asked about headings that nobody knows."""
    try:
        book = apart.run(sheets.read, download(job.document_id), kind_of(job.document_id))
    except UnreadableFile as error:
        raise JobError(str(error), retry=False) from error
    helped: dict[str | None, dict[int, str]] = {}
    for sheet in book:
        table = None if sheet.hidden else tables.find_table(sheet)
        if table and table.needs_help:
            request = headings.build(table)
            reply = _reply(job, request, headings.PROMPT, headings.HeadingReply)
            helped[sheet.name] = headings.matched(reply, table)
    result, reports = tables.read(book, helped)

    def save(db: Connection) -> None:
        corrections.save_result(db, job.owner_id, job.document_id, result)
        index.queue(db, job.owner_id, job.document_id)
        db.execute("DELETE FROM sheets WHERE document_id = %s", [job.document_id])
        for position, report in enumerate(reports, start=1):
            db.execute(
                "INSERT INTO sheets (owner_id, document_id, position, name, state, why, "
                "rows_used, rows_skipped) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    job.owner_id,
                    job.document_id,
                    position,
                    report.name,
                    report.state,
                    report.why,
                    report.rows_used,
                    Json([row.model_dump() for row in report.rows_skipped]),
                ],
            )

    return save


def build_result(job: Job) -> Save:
    """Turn every page's reply into one result, with a person's choices about its pages."""
    pages, result = _assembled(job.document_id)
    with connect() as db:
        count = db.execute(
            "SELECT page_count FROM documents WHERE id = %s", [job.document_id]
        ).fetchone()
        sources = db.execute(
            "SELECT page_number, text_source, text ~ '\\S' AS has_text FROM pages "
            "WHERE document_id = %s",
            [job.document_id],
        ).fetchall()
        failures = db.execute(
            "SELECT page_number, min(error) AS error FROM jobs WHERE document_id = %s "
            "AND status = 'failed' AND page_number IS NOT NULL GROUP BY page_number",
            [job.document_id],
        ).fetchall()
    failed = {row["page_number"]: row["error"] for row in failures}
    result = coverage.beside_failed(result, failed)
    words = {page.number: page.words for page in pages}
    seen = {
        row["page_number"]: coverage.SeenPage(
            words=words.get(row["page_number"], ()),
            is_scan=row["text_source"] == "ocr",
            has_text=row["has_text"],
        )
        for row in sources
    }
    outcomes = coverage.pages((count or {}).get("page_count") or 0, seen, failed, result)

    def save(db: Connection) -> None:
        corrections.save_result(db, job.owner_id, job.document_id, result)
        index.queue(db, job.owner_id, job.document_id)
        db.execute("DELETE FROM page_outcomes WHERE document_id = %s", [job.document_id])
        with db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO page_outcomes (owner_id, document_id, page_number, outcome, detail) "
                "VALUES (%s, %s, %s, %s, %s)",
                [
                    (job.owner_id, job.document_id, one.page, one.state, one.detail)
                    for one in outcomes
                ],
            )

    return save


def _assembled(document: UUID) -> tuple[list[ReadPage], DocumentResult]:
    """Every page that was read, with all its readings, and what they make together."""
    with connect() as db:
        replies = db.execute(
            "SELECT page_number, text, reply, reread_hashes FROM pages JOIN ai_calls "
            "USING (document_id, page_number, request_hash) "
            "WHERE document_id = %s AND outcome = 'ok' AND replaced_at IS NULL "
            "ORDER BY page_number",
            [document],
        ).fetchall()
        others = db.execute(
            "SELECT pages.page_number, reply FROM pages JOIN ai_calls USING (document_id, "
            "page_number) WHERE document_id = %s AND outcome = 'ok' AND replaced_at IS NULL "
            "AND ai_calls.request_hash = ANY(reread_hashes) "
            "ORDER BY array_position(reread_hashes, ai_calls.request_hash)",
            [document],
        ).fetchall()
        choices = db.execute(
            "SELECT page_number, choice FROM page_choices WHERE document_id = %s", [document]
        ).fetchall()
    numbers = [row["page_number"] for row in replies]
    # One after the other, 1,000 pages would wait most of a minute for storage alone.
    with ThreadPoolExecutor(8) as pool:
        words = [*pool.map(partial(_words, document), numbers)]
    pages = [
        ReadPage(
            number=row["page_number"],
            text=row["text"],
            words=found,
            reply=PageReply.model_validate_json(row["reply"]),
            others=tuple(
                PageReply.model_validate_json(other["reply"])
                for other in others
                if other["page_number"] == row["page_number"]
            ),
        )
        for row, found in zip(replies, words, strict=True)
    ]
    return pages, assemble(pages, {row["page_number"]: row["choice"] for row in choices})


def _words(document: UUID, page: int) -> tuple[Word, ...]:
    data = bucket().blob(words_key(document, page)).download_as_bytes(timeout=30)
    return WORDS.validate_json(data)
