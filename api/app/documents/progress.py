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
    """How many values, and invoices as a whole, wait for a person in each file.

    While a file is being read, something that is missing from one page may still be on another.
    So only what was read counts until then.
    """
    rows = db.execute(
        """
        WITH found AS (
            SELECT invoices.id, document_id, status = 'processing' AS being_read, correction_id
            FROM invoices JOIN documents ON documents.id = document_id
            WHERE document_id = ANY(%(documents)s)
        ), questions AS (
            SELECT document_id FROM found JOIN evidence ON invoice_id = found.id
            WHERE status = 'needs_review' AND NOT (being_read AND kind = 'empty')
            UNION ALL
            SELECT document_id FROM found
            WHERE NOT being_read AND correction_id IS NULL AND EXISTS (
                SELECT 1 FROM invoice_checks WHERE invoice_id = found.id AND result = 'fail')
            UNION ALL
            SELECT document_id FROM corrections WHERE document_id = ANY(%(documents)s)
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
        )
        SELECT page,
            CASE WHEN running OR (waiting AND begun) THEN 'reading'
                WHEN waiting THEN 'waiting'
                WHEN failed OR outcome = 'failed' THEN 'failed'
                WHEN tasks.page_number IS NULL AND status = 'processing' THEN 'waiting'
                ELSE 'done' END AS state,
            outcome, coalesce(detail, tasks.error) AS detail
        FROM documents CROSS JOIN generate_series(1, page_count) AS page
        LEFT JOIN tasks ON tasks.page_number = page
        LEFT JOIN page_outcomes ON page_outcomes.document_id = documents.id
            AND page_outcomes.page_number = page
        WHERE documents.id = %(document)s ORDER BY page
        """,
        {"document": document, "optional": OPTIONAL},
    ).fetchall()
