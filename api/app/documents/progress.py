"""How far a file has got: its pages, and how much is left for a person to check."""

from collections.abc import Collection
from typing import Any
from uuid import UUID

from app.db import Connection
from app.jobs.queue import OPTIONAL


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
        """
        WITH found AS (
            SELECT invoices.id, document_id, correction_id, supplier
            FROM invoices JOIN documents ON documents.id = document_id
            WHERE document_id = ANY(%(documents)s) AND status <> 'processing'
        ), questions AS (
            SELECT DISTINCT document_id,
                CASE WHEN line_item_id IS NOT NULL
                    AND (kind = 'printed' OR reason = 'not_printed')
                    AND EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                        AND name = 'layout' AND result = 'not_checked')
                    AND NOT EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                        AND result = 'fail')
                THEN found.id::text
                WHEN field = 'supplier' AND kind = 'printed' AND box_left IS NOT NULL
                    AND EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                        AND name = 'as_printed' AND result = 'pass')
                    AND NOT EXISTS (SELECT 1 FROM check_results WHERE evidence_id = evidence.id
                        AND result = 'fail')
                THEN 'supplier ' || supplier ELSE evidence.id::text END AS question
            FROM found JOIN evidence ON invoice_id = found.id
            WHERE status = 'needs_review'
            UNION ALL
            SELECT document_id, NULL FROM found
            WHERE correction_id IS NULL AND EXISTS (
                SELECT 1 FROM invoice_checks WHERE invoice_id = found.id AND result = 'fail')
            UNION ALL
            SELECT document_id, NULL FROM corrections WHERE document_id = ANY(%(documents)s)
                AND NOT placed AND dismissed_at IS NULL
        )
        SELECT document_id, count(*) AS questions FROM questions GROUP BY document_id
        """,
        {"documents": list(documents)},
    ).fetchall()
    return dict.fromkeys(documents, 0) | {row["document_id"]: row["questions"] for row in rows}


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


def attempts(db: Connection, document: UUID, error: str | None) -> int:
    """How often the file as a whole failed for this reason."""
    row = db.execute(
        "SELECT count(*) AS times FROM processing_history "
        "WHERE document_id = %s AND page_number IS NULL AND detail = %s",
        [document, error],
    ).fetchone()
    return int(row["times"]) if row else 0
