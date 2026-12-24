"""Saves a result in the invoice tables, and loads it back exactly as it was."""

from collections.abc import Collection, Sequence
from decimal import Decimal
from typing import Any, LiteralString
from uuid import UUID, uuid4

from psycopg import sql
from psycopg.types.json import Json

from app.db import Connection
from app.schema.result import HEADER, LINE, Check, DocumentResult, EmptyValue, Invoice

BOX = ("left", "top", "right", "bottom")


# Leaves room for every invoice on one page, so that pages can be saved in any order.
ON_A_PAGE = 1000


def save(db: Connection, owner: str, document: UUID, result: DocumentResult) -> None:
    """Replace whatever was read before. Corrections are kept, because they hang on the file."""
    db.execute("DELETE FROM invoices WHERE document_id = %s", [document])
    _add(db, owner, document, result, 1)


def save_page(
    db: Connection, owner: str, document: UUID, page: int, result: DocumentResult
) -> None:
    """Show what one page says before the others are read. Does nothing once the whole file has
    been put together, because then this page alone says less than what is there."""
    built = "SELECT 1 FROM page_outcomes WHERE document_id = %s LIMIT 1"
    if db.execute(built, [document]).fetchone():
        return
    first = page * ON_A_PAGE
    db.execute(
        "DELETE FROM invoices WHERE document_id = %s AND position >= %s AND position < %s",
        [document, first, first + ON_A_PAGE],
    )
    _add(db, owner, document, result, first)


def _add(db: Connection, owner: str, document: UUID, result: DocumentResult, first: int) -> None:
    invoices = [
        {
            "id": uuid4(),
            "owner_id": owner,
            "document_id": document,
            "position": position,
            "schema_version": result.schema_version,
            **_columns(invoice),
        }
        for position, invoice in enumerate(result.invoices, start=first)
    ]
    _insert(db, "invoices", invoices)
    _add_values(
        db,
        owner,
        [(row["id"], one) for row, one in zip(invoices, result.invoices, strict=True)],
    )


def replace(db: Connection, owner: str, invoice_id: UUID, invoice: Invoice) -> None:
    """Save one invoice again, with the same ID, after a person changed it."""
    db.execute("DELETE FROM evidence WHERE invoice_id = %s", [invoice_id])
    db.execute("DELETE FROM line_items WHERE invoice_id = %s", [invoice_id])
    db.execute("DELETE FROM invoice_checks WHERE invoice_id = %s", [invoice_id])
    columns = _columns(invoice)
    db.execute(
        sql.SQL("UPDATE invoices SET revision = revision + 1, {} WHERE id = %(id)s").format(
            sql.SQL(", ").join(
                sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name))
                for name in columns
            )
        ),
        columns | {"id": invoice_id},
    )
    _add_values(db, owner, [(invoice_id, invoice)])


def _columns(invoice: Invoice) -> dict[str, Any]:
    """What is kept in the invoice's own row."""
    return {
        "pages": list(invoice.pages),
        "extras": Json([extra.model_dump(mode="json") for extra in invoice.extras]),
        "correction_id": invoice.decision.id if invoice.decision else None,
        **{name: getattr(getattr(invoice, name), "value", None) for name in HEADER},
    }


def _add_values(db: Connection, owner: str, invoices: Sequence[tuple[UUID, Invoice]]) -> None:
    """The lines, evidence and checks that belong to these invoices."""
    evidence: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    whole: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []

    def explain(invoice: UUID, line: UUID | None, field: str, value: Any) -> None:
        place = getattr(value, "place", None)
        box = getattr(place, "box", None)
        row = uuid4()
        evidence.append(
            {
                "id": row,
                "owner_id": owner,
                "invoice_id": invoice,
                "line_item_id": line,
                "field": field,
                "kind": value.kind,
                "status": value.status,
                "reason": getattr(value, "reason", None),
                "printed": getattr(value, "printed", None),
                "label": getattr(value, "label", None),
                "page_number": getattr(place, "page", None),
                **{f"box_{side}": getattr(box, side, None) for side in BOX},
                "sheet": getattr(place, "sheet", None),
                "cell": getattr(place, "cell", None),
                "correction_id": value.decision.id if value.decision else None,
            }
        )
        for position, check in enumerate(getattr(value, "checks", ()), start=1):
            checks.append(
                {"owner_id": owner, "evidence_id": row, "position": position, **check.model_dump()}
            )

    for invoice_id, invoice in invoices:
        whole += [
            {"owner_id": owner, "invoice_id": invoice_id, "position": at, **check.model_dump()}
            for at, check in enumerate(invoice.checks, start=1)
        ]
        for name in HEADER:
            explain(invoice_id, None, name, getattr(invoice, name))
        if isinstance(invoice.line_items, EmptyValue):
            explain(invoice_id, None, "line_items", invoice.line_items)
            continue
        for number, line in enumerate(invoice.line_items, start=1):
            line_id = uuid4()
            lines.append(
                {
                    "id": line_id,
                    "owner_id": owner,
                    "invoice_id": invoice_id,
                    "position": number,
                    **{name: getattr(getattr(line, name), "value", None) for name in LINE},
                }
            )
            for name in LINE:
                explain(invoice_id, line_id, name, getattr(line, name))

    _insert(db, "line_items", lines)
    _insert(db, "evidence", evidence)
    _insert(db, "check_results", checks)
    _insert(db, "invoice_checks", whole)


def revisions(db: Connection, document: UUID) -> list[tuple[UUID, int]]:
    """The ID and revision of each invoice, in the same order as in the result."""
    query = "SELECT id, revision FROM invoices WHERE document_id = %s ORDER BY position"
    return [(row["id"], row["revision"]) for row in db.execute(query, [document])]


def load(db: Connection, document: UUID, only: Collection[UUID] | None = None) -> DocumentResult:
    """Rebuild the result, or only these invoices of it. The format rejects anything that no longer
    fits together."""

    chosen = sql.SQL(
        "document_id = %(document)s AND (%(only)s::uuid[] IS NULL OR invoices.id = ANY(%(only)s))"
    )

    def rows(query: LiteralString) -> list[dict[str, Any]]:
        return db.execute(
            sql.SQL(query).format(chosen=chosen),
            {"document": document, "only": None if only is None else [*only]},
        ).fetchall()

    decisions = {
        row.pop("id"): row
        for row in db.execute(
            "SELECT id, old_value AS before, created_by AS by, created_at AS at, "
            "because_of, "
            "(SELECT name FROM access_keys WHERE id = suggested_by) AS suggested_by "
            "FROM corrections WHERE document_id = %s",
            [document],
        ).fetchall()
    }
    invoices = rows("SELECT * FROM invoices WHERE {chosen} ORDER BY position")
    lines = rows(
        "SELECT line_items.* FROM line_items JOIN invoices ON invoices.id = invoice_id "
        "WHERE {chosen} ORDER BY line_items.position"
    )
    lines_of: dict[UUID, list[dict[str, Any]]] = {}
    for line in lines:
        lines_of.setdefault(line["invoice_id"], []).append(line)
    checks: dict[UUID, list[dict[str, Any]]] = {}
    for row in rows(
        "SELECT check_results.* FROM check_results JOIN evidence ON evidence.id = evidence_id "
        "JOIN invoices ON invoices.id = invoice_id WHERE {chosen} ORDER BY check_results.position"
    ):
        checks.setdefault(row["evidence_id"], []).append(_check(row))
    whole: dict[UUID, list[dict[str, Any]]] = {}
    for row in rows(
        "SELECT invoice_checks.* FROM invoice_checks JOIN invoices ON invoices.id = invoice_id "
        "WHERE {chosen} ORDER BY invoice_checks.position"
    ):
        whole.setdefault(row["invoice_id"], []).append(_check(row))
    evidence = {
        (row["invoice_id"], row["line_item_id"], row["field"]): row
        for row in rows(
            "SELECT evidence.* FROM evidence JOIN invoices ON invoices.id = invoice_id "
            "WHERE {chosen}"
        )
    }

    def decision(row: dict[str, Any]) -> dict[str, Any] | None:
        known = row["correction_id"]
        return {"id": known, **decisions[known]} if known else None

    def value(row: dict[str, Any], line: UUID | None, field: str) -> dict[str, Any]:
        invoice = row["invoice_id"] if line else row["id"]
        seen = evidence[invoice, line, field]
        return _value(seen, row.get(field), checks) | {"decision": decision(seen)}

    def items(invoice: dict[str, Any]) -> Any:
        if (invoice["id"], None, "line_items") in evidence:
            return value(invoice, None, "line_items")
        return [
            {name: value(line, line["id"], name) for name in LINE}
            for line in lines_of.get(invoice["id"], [])
        ]

    return DocumentResult.model_validate(
        {
            "schema_version": invoices[0]["schema_version"] if invoices else 1,
            "invoices": [
                {name: value(invoice, None, name) for name in HEADER}
                | {
                    "line_items": items(invoice),
                    "pages": invoice["pages"],
                    "checks": whole.get(invoice["id"], []),
                    "extras": [
                        {"kind": extra["kind"], "value": Decimal(extra["value"])}
                        for extra in invoice["extras"]
                    ],
                    "decision": decision(invoice),
                }
                for invoice in invoices
            ],
        }
    )


def _check(row: dict[str, Any]) -> dict[str, Any]:
    return {name: row[name] for name in Check.model_fields}


def _value(row: dict[str, Any], value: Any, checks: dict[UUID, Any]) -> dict[str, Any]:
    found = {"kind": row["kind"], "status": row["status"]}
    if row["kind"] == "calculated":
        return found | {"value": value, "reason": row["reason"]}
    found |= {"printed": row["printed"], "label": row["label"], "place": place_of(row)}
    found |= {"checks": checks.get(row["id"], [])}
    return found | ({"value": value} if row["kind"] == "printed" else {"reason": row["reason"]})


def place_of(row: dict[str, Any]) -> dict[str, Any] | None:
    """Where a value was found, from its row in `evidence`."""
    if row["cell"]:
        return {"kind": "cell", "sheet": row["sheet"], "cell": row["cell"]}
    if not row["page_number"]:
        return None
    box = {side: row[f"box_{side}"] for side in BOX}
    placed = box["left"] is not None
    return {"kind": "page", "page": row["page_number"], "box": box if placed else None}


def _insert(db: Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    names = list(rows[0])
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, names)),
        sql.SQL(", ").join(map(sql.Placeholder, names)),
    )
    with db.cursor() as cursor:
        cursor.executemany(query, rows)
