"""Saves a result in the invoice tables, and loads it back exactly as it was."""

from typing import Any
from uuid import UUID, uuid4

from psycopg import sql

from app.db import Connection
from app.schema.result import HEADER, LINE, Check, DocumentResult, EmptyValue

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
    evidence: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    whole: list[dict[str, Any]] = []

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
            }
        )
        for position, check in enumerate(getattr(value, "checks", ()), start=1):
            checks.append(
                {"owner_id": owner, "evidence_id": row, "position": position, **check.model_dump()}
            )

    invoices, lines = [], []
    for position, invoice in enumerate(result.invoices, start=first):
        invoice_id = uuid4()
        invoices.append(
            {
                "id": invoice_id,
                "owner_id": owner,
                "document_id": document,
                "position": position,
                "schema_version": result.schema_version,
                "pages": list(invoice.pages),
                **{name: getattr(getattr(invoice, name), "value", None) for name in HEADER},
            }
        )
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

    _insert(db, "invoices", invoices)
    _insert(db, "line_items", lines)
    _insert(db, "evidence", evidence)
    _insert(db, "check_results", checks)
    _insert(db, "invoice_checks", whole)


def ids(db: Connection, document: UUID) -> list[UUID]:
    """The ID of each invoice, in the same order as in the result."""
    query = "SELECT id FROM invoices WHERE document_id = %s ORDER BY position"
    return [row["id"] for row in _rows(db, query, document)]


def load(db: Connection, document: UUID) -> DocumentResult:
    """Rebuild the result. The format rejects anything that no longer fits together."""
    invoices = _rows(
        db, "SELECT * FROM invoices WHERE document_id = %s ORDER BY position", document
    )
    lines = _rows(
        db,
        "SELECT line_items.* FROM line_items JOIN invoices ON invoices.id = invoice_id "
        "WHERE document_id = %s ORDER BY line_items.position",
        document,
    )
    checks: dict[UUID, list[dict[str, Any]]] = {}
    for row in _rows(
        db,
        "SELECT check_results.* FROM check_results JOIN evidence ON evidence.id = evidence_id "
        "JOIN invoices ON invoices.id = invoice_id WHERE document_id = %s "
        "ORDER BY check_results.position",
        document,
    ):
        checks.setdefault(row["evidence_id"], []).append(_check(row))
    whole: dict[UUID, list[dict[str, Any]]] = {}
    for row in _rows(
        db,
        "SELECT invoice_checks.* FROM invoice_checks JOIN invoices ON invoices.id = invoice_id "
        "WHERE document_id = %s ORDER BY invoice_checks.position",
        document,
    ):
        whole.setdefault(row["invoice_id"], []).append(_check(row))
    evidence = {
        (row["invoice_id"], row["line_item_id"], row["field"]): row
        for row in _rows(
            db,
            "SELECT evidence.* FROM evidence JOIN invoices ON invoices.id = invoice_id "
            "WHERE document_id = %s",
            document,
        )
    }

    def value(row: dict[str, Any], line: UUID | None, field: str) -> dict[str, Any]:
        invoice = row["invoice_id"] if line else row["id"]
        return _value(evidence[invoice, line, field], row.get(field), checks)

    def items(invoice: dict[str, Any]) -> Any:
        if (invoice["id"], None, "line_items") in evidence:
            return value(invoice, None, "line_items")
        mine = [line for line in lines if line["invoice_id"] == invoice["id"]]
        return [{name: value(line, line["id"], name) for name in LINE} for line in mine]

    return DocumentResult.model_validate(
        {
            "schema_version": invoices[0]["schema_version"] if invoices else 1,
            "invoices": [
                {name: value(invoice, None, name) for name in HEADER}
                | {
                    "line_items": items(invoice),
                    "pages": invoice["pages"],
                    "checks": whole.get(invoice["id"], []),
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
    place: dict[str, Any] | None = None
    if row["cell"]:
        place = {"kind": "cell", "sheet": row["sheet"], "cell": row["cell"]}
    elif row["page_number"]:
        box = {side: row[f"box_{side}"] for side in BOX}
        placed = box["left"] is not None
        place = {"kind": "page", "page": row["page_number"], "box": box if placed else None}
    found |= {"printed": row["printed"], "label": row["label"], "place": place}
    found |= {"checks": checks.get(row["id"], [])}
    return found | ({"value": value} if row["kind"] == "printed" else {"reason": row["reason"]})


def _rows(db: Connection, query: Any, document: UUID) -> list[dict[str, Any]]:
    return db.execute(query, [document]).fetchall()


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
