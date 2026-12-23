"""Saves decisions, and puts them back whenever a file is read or put together again."""

from typing import Any
from uuid import UUID, uuid4

from app import results
from app.corrections import decide
from app.corrections.spots import SIDES, Spot, Target, find, spot_of, value_at
from app.db import Connection
from app.jobs.limits import now
from app.schema.result import Box, CellPlace, Decision, DocumentResult, Invoice, PagePlace


def save_result(db: Connection, owner: str, document: UUID, result: DocumentResult) -> None:
    """Save a new result with every decision in it. One that fits nowhere now is flagged.

    Runs while the document is locked, so no decision can slip in between."""
    result, lost = _with_decisions(db, document, result)
    results.save(db, owner, document, result)
    db.execute(
        "UPDATE corrections SET placed = NOT id = ANY(%s) WHERE document_id = %s", [lost, document]
    )
    _link(db, document)


def save_page(
    db: Connection, owner: str, document: UUID, page: int, result: DocumentResult
) -> None:
    """The same for one page. What doesn't fit may belong to another page, so nothing is lost."""
    results.save_page(db, owner, document, page, _with_decisions(db, document, result)[0])
    _link(db, document)


def _link(db: Connection, document: UUID) -> None:
    db.execute(
        "UPDATE corrections SET invoice_id = evidence.invoice_id FROM evidence "
        "WHERE evidence.correction_id = corrections.id AND document_id = %s",
        [document],
    )
    db.execute(
        "UPDATE corrections SET invoice_id = invoices.id FROM invoices "
        "WHERE invoices.correction_id = corrections.id AND corrections.document_id = %s",
        [document],
    )


def _with_decisions(
    db: Connection, document: UUID, result: DocumentResult
) -> tuple[DocumentResult, list[UUID]]:
    rows = db.execute(
        "SELECT * FROM corrections WHERE document_id = %s AND dismissed_at IS NULL "
        "ORDER BY created_at, id",
        [document],
    ).fetchall()
    # Only the latest decision about a value counts.
    latest: dict[tuple[str, bool, Spot], dict[str, Any]] = {}
    for row in rows:
        key = (row["field"], row["line_position"] is not None, _spot(row))
        # Taken out first, so that they stay in the order in which they were made.
        latest.pop(key, None)
        latest[key] = row
    invoices, lost = list(result.invoices), []
    for (field, in_line, spot), row in latest.items():
        target = find(result, spot, field, in_line)
        if target is None or not _fits(invoices[target.invoice], target, row["new_value"]):
            # Doubts that changed are simply asked about again.
            lost += [row["id"]] if field != decide.WHOLE else []
            continue
        invoices[target.invoice] = decide.with_value(
            invoices[target.invoice], target.line, field, row["new_value"], _decision(row)
        )
    return result.model_copy(update={"invoices": tuple(invoices)}), lost


def _fits(invoice: Invoice, target: Target, text: str | None) -> bool:
    if target.field == decide.WHOLE:
        return set(decide.doubts(invoice)) <= set((text or "").splitlines())
    if target.field == decide.NO_LINES:
        return not isinstance(invoice.line_items, tuple)
    return True


def _spot(row: dict[str, Any]) -> Spot:
    place: PagePlace | CellPlace | None = None
    if row["cell"]:
        place = CellPlace(sheet=row["sheet"], cell=row["cell"])
    elif row["page_number"]:
        box = None
        if row["box_left"] is not None:
            box = Box(**{side: row[f"box_{side}"] for side in SIDES})
        place = PagePlace(page=row["page_number"], box=box)
    return Spot(row["place_field"], place)


def _decision(row: dict[str, Any]) -> Decision:
    return Decision(
        id=row["id"], before=row["old_value"], by=row["created_by"], at=row["created_at"]
    )


def add(
    db: Connection,
    row: dict[str, Any],
    invoice: Invoice,
    line: int | None,
    field: str,
    text: str | None,
    person: str,
) -> Invoice:
    """Keep the decision and return the invoice with it. `row` is the invoice's own row."""
    whole = field == decide.WHOLE
    value = invoice if whole else value_at(invoice, line, field)
    # What was read stays the original, however often a person changes their mind.
    before = value.decision.before if value.decision else (None if whole else decide.shown(value))
    spot = spot_of(invoice, line, field)
    box = getattr(spot.place, "box", None)
    decision = Decision(id=uuid4(), before=before, by=person, at=now())
    db.execute(
        "INSERT INTO corrections (id, owner_id, document_id, invoice_id, line_position, field, "
        "old_value, new_value, place_field, page_number, box_left, box_top, box_right, "
        "box_bottom, sheet, cell, created_by, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        [
            decision.id,
            row["owner_id"],
            row["document_id"],
            row["id"],
            None if line is None else line + 1,
            field,
            before,
            "\n".join(decide.doubts(invoice)) if whole else text,
            spot.field,
            getattr(spot.place, "page", None),
            *(getattr(box, side, None) for side in SIDES),
            getattr(spot.place, "sheet", None),
            getattr(spot.place, "cell", None),
            person,
            decision.at,
        ],
    )
    return decide.with_value(invoice, line, field, text, decision)
