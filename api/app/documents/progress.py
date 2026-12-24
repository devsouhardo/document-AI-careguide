"""How far a file has got: its pages, and how much is left for a person to check."""

from collections.abc import Collection
from typing import Any, LiteralString
from uuid import UUID

from app.db import Connection
from app.jobs.queue import OPTIONAL
from app.schema.result import HEADER, LINE


def newest(db: Connection, owner: str, limit: int, before: UUID | None) -> list[dict[str, Any]]:
    """This person's files, newest first. `before` is the last one they already have."""
    return db.execute(
        """
        SELECT * FROM documents WHERE owner_id = %(owner)s AND status <> 'uploading'
            AND (%(before)s::uuid IS NULL OR (created_at, id)
                < (SELECT created_at, id FROM documents WHERE id = %(before)s))
        ORDER BY created_at DESC, id DESC LIMIT %(limit)s
        """,
        {"owner": owner, "before": before, "limit": limit},
    ).fetchall()


# One row for each open value, for each invoice with a doubt about the whole, and for each
# correction that no longer fits. Rows with the same `question` are asked about together.
_OPEN: LiteralString = """
    WITH found AS (
        SELECT invoices.id, document_id, correction_id, supplier
        FROM invoices JOIN documents ON documents.id = document_id
        WHERE document_id = ANY(%(documents)s) AND status <> 'processing'
    ), questions AS (
        SELECT document_id, found.id AS invoice_id, NULL::uuid AS correction_id, field,
            line_items.position AS line,
            CASE WHEN line_item_id IS NOT NULL
                AND (kind = 'printed' OR reason = 'not_printed')
                AND EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                    AND name = 'layout' AND result = 'not_checked')
                AND NOT EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                    AND result = 'fail')
            THEN 'lines ' || found.id
            WHEN field = 'supplier' AND kind = 'printed' AND box_left IS NOT NULL
                AND EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                    AND name = 'as_printed' AND result = 'pass')
                AND NOT EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                    AND result = 'fail')
            THEN 'supplier ' || supplier ELSE 'value ' || evidence.id END AS question
        FROM found JOIN evidence ON evidence.invoice_id = found.id
        LEFT JOIN line_items ON line_items.id = line_item_id
        WHERE status = 'needs_review'
        UNION ALL
        SELECT document_id, id, NULL, 'checks', NULL, 'whole ' || id FROM found
        WHERE correction_id IS NULL AND EXISTS (
            SELECT 1 FROM invoice_checks WHERE invoice_id = found.id AND result = 'fail')
        UNION ALL
        SELECT document_id, NULL, id, field, NULL, 'correction ' || id FROM corrections
        WHERE document_id = ANY(%(documents)s) AND NOT placed AND dismissed_at IS NULL
    )
"""


def to_review(db: Connection, documents: Collection[UUID]) -> dict[UUID, int]:
    """How many questions wait for a person in each file: one for each value and for each invoice
    as a whole. Line values that are only open because the lines have no column headings are asked
    about together, once for each invoice. `layout.asked_together` is the same rule. A supplier
    that is only open because nothing confirms it is asked about once for each name, as
    `suppliers.asked_once` says.

    No value is asked about while its file is being read. Any page can still be joined with others,
    which settles some values and opens others, and the pages with doubts are read a second time
    only after the last page. The website's `isBeingRead` is the same rule. A correction that no
    longer fits is a person's own, so it always counts.
    """
    rows = db.execute(
        f"{_OPEN} SELECT document_id, count(DISTINCT question) AS questions "  # noqa: S608
        "FROM questions GROUP BY document_id",
        {"documents": list(documents)},
    ).fetchall()
    return dict.fromkeys(documents, 0) | {row["document_id"]: row["questions"] for row in rows}


def invoices(db: Connection, documents: Collection[UUID]) -> dict[UUID, int]:
    """How many invoices each file has. One that is still being read is left out, because its pages
    can still be joined."""
    rows = db.execute(
        """
        SELECT documents.id, count(invoices.id) AS invoices
        FROM documents LEFT JOIN invoices ON document_id = documents.id
        WHERE documents.id = ANY(%s) AND status = 'done' GROUP BY documents.id
        """,
        [list(documents)],
    ).fetchall()
    return {row["id"]: row["invoices"] for row in rows}


def questions(
    db: Connection, documents: Collection[UUID], limit: int, skip: int
) -> list[dict[str, Any]]:
    """The same questions that `to_review` counts, in the order in which the website asks them,
    the newest file first. `values` has the invoice, line and field of each value that one is
    about. Only a supplier can be about several invoices."""
    return db.execute(
        f"""
        {_OPEN}
        SELECT split_part(question, ' ', 1) AS kind, questions.document_id,
            questions.correction_id,
            json_agg(json_build_object('invoice', invoice_id, 'line', line, 'field', field)
                ORDER BY position, line, array_position(%(fields)s, field)) AS values
        FROM questions JOIN documents ON documents.id = questions.document_id
        LEFT JOIN invoices ON invoices.id = invoice_id
        GROUP BY question, questions.document_id, questions.correction_id, documents.created_at
        ORDER BY documents.created_at DESC, questions.document_id DESC,
            min(position) NULLS FIRST, min(line) NULLS FIRST,
            min(array_position(%(fields)s, field)), question
        LIMIT %(limit)s OFFSET %(skip)s
        """,  # noqa: S608 - only fixed texts are put in
        {
            "documents": list(documents),
            "fields": ["checks", *HEADER, "line_items", *LINE],
            "limit": limit,
            "skip": skip,
        },
    ).fetchall()


def pages(db: Connection, document: UUID) -> list[dict[str, Any]]:
    """Every page, also one that nothing has happened to yet. None before the file is opened."""
    return db.execute(
        """
        WITH tasks AS (
            SELECT page_number,
                bool_or(status = 'failed') AS failed,
                bool_or(status = 'running') AS running,
                bool_or(status = 'waiting') AS waiting,
                bool_or(status = 'done') AS begun,
                min(error) FILTER (WHERE status = 'failed') AS error
            FROM jobs WHERE document_id = %(document)s AND page_number IS NOT NULL
                AND kind <> ALL(%(optional)s)
            GROUP BY page_number
        ), known AS (
            SELECT page,
                CASE WHEN running OR (waiting AND begun) THEN 'reading'
                    WHEN waiting THEN 'waiting'
                    WHEN tasks.page_number IS NULL AND status = 'processing' THEN 'waiting'
                    WHEN failed OR outcome = 'failed' THEN 'failed'
                    ELSE 'done' END AS state,
                outcome, coalesce(tasks.error, detail) AS detail
            FROM documents CROSS JOIN generate_series(1, page_count) AS page
            LEFT JOIN tasks ON tasks.page_number = page
            LEFT JOIN page_outcomes ON page_outcomes.document_id = documents.id
                AND page_outcomes.page_number = page
            WHERE documents.id = %(document)s
        )
        -- What became of a page last time says nothing while it is being read again.
        SELECT page, state,
            CASE WHEN state IN ('done', 'failed') THEN outcome END AS outcome,
            CASE WHEN state IN ('done', 'failed') THEN detail END AS detail,
            (SELECT count(*) FROM processing_history WHERE document_id = %(document)s
                AND page_number = page AND state = 'failed'
                AND processing_history.detail = known.detail) AS attempts
        FROM known ORDER BY page
        """,
        {"document": document, "optional": OPTIONAL},
    ).fetchall()


def under_way(db: Connection, documents: Collection[UUID]) -> dict[UUID, dict[str, int | None]]:
    """For each of these files that is being read, how many pages are finished and about how many
    seconds the others need. A file that hasn't been opened yet, and a spreadsheet, is left out.

    The time comes only from how fast this file's own pages went since the reading began, so there
    is none before the first page is finished, or while the file is paused. A failed page counts as
    finished: nothing more happens to it.
    """
    rows = db.execute(
        """
        WITH pages AS (
            SELECT document_id, page_number,
                bool_or(status IN ('waiting', 'running')) AS is_left,
                max(finished_at) AS finished_at
            FROM jobs WHERE document_id = ANY(%(documents)s) AND page_number IS NOT NULL
                AND kind <> ALL(%(optional)s)
            GROUP BY document_id, page_number
        ), begun AS (
            -- NULLs are ignored. A pause that is over doesn't count as time spent reading.
            SELECT id, page_count, paused_until, greatest(
                (SELECT max(finished_at) FROM jobs WHERE document_id = documents.id
                    AND kind = 'open_file'),
                (SELECT max(created_at) FROM processing_history WHERE document_id = documents.id
                    AND event = 'read_again'),
                CASE WHEN paused_until <= now() THEN paused_until END) AS began
            FROM documents WHERE id = ANY(%(documents)s) AND status = 'processing'
                AND page_count IS NOT NULL
        ), counted AS (
            SELECT id, page_count, paused_until > now() AS is_paused, now() - began AS spent,
                count(*) FILTER (WHERE is_left) AS pages_left,
                count(*) FILTER (WHERE NOT is_left AND finished_at > began) AS just_read
            FROM begun JOIN pages ON document_id = id
            GROUP BY id, page_count, paused_until, began
        )
        SELECT id, page_count - pages_left AS pages_finished,
            CASE WHEN pages_left > 0 AND just_read > 0 AND is_paused IS NOT TRUE
                THEN ceil(extract(epoch FROM spent) / just_read * pages_left)::int
                END AS seconds_left
        FROM counted
        """,
        {"documents": list(documents), "optional": OPTIONAL},
    ).fetchall()
    return {row.pop("id"): row for row in rows}


def attempts(db: Connection, document: UUID, error: str | None) -> int:
    """How often the file as a whole failed for this reason."""
    row = db.execute(
        "SELECT count(*) AS times FROM processing_history "
        "WHERE document_id = %s AND page_number IS NULL AND detail = %s",
        [document, error],
    ).fetchone()
    return int(row["times"]) if row else 0
