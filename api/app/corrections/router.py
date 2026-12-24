"""Accepting and changing values."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from app import results
from app.auth import Owner, load
from app.checks import duplicates, layout
from app.corrections import decide, store
from app.corrections.spots import value_at
from app.db import Connection, connect
from app.schema.result import HEADER, LINE, Invoice
from app.search import index

router = APIRouter(tags=["corrections"])

CHANGED = "This invoice was changed in the meantime. Look at it again"


class InvoiceFound(Invoice):
    id: UUID = Field(description="Changes when the file is read or put together again")
    revision: int = Field(description="Send it with a change, to say which version you saw")


class Change(BaseModel):
    """One decision about one value."""

    revision: int
    field: str = Field(
        description="A field of the invoice or of a line. `checks` stands for the doubts about "
        "the invoice as a whole, and `line_items` for an invoice without lines"
    )
    line: Annotated[int, Field(ge=1)] | None = Field(
        default=None, description="Which line, counted from 1. Null for the invoice's own values"
    )
    action: Literal["accept", "change"]
    value: str | None = Field(
        default=None, description="The right value for `change`. Null when nothing is printed"
    )

    @model_validator(mode="after")
    def _makes_sense(self) -> Change:
        header = (*HEADER, decide.WHOLE, decide.NO_LINES)
        if self.field not in (header if self.line is None else LINE):
            raise ValueError("there is no such value")
        if self.action == "accept" and self.value is not None:
            raise ValueError("accepting keeps the value that is there")
        if self.action == "change" and self.field in (decide.WHOLE, decide.NO_LINES):
            raise ValueError("this can only be accepted")
        return self


class LineValue(BaseModel):
    line: int = Field(ge=1, description="Which line, counted from 1")
    field: Literal["description", "quantity", "unit_price", "amount"]


class Accepted(BaseModel):
    """The line values that a person saw together and found right."""

    revision: int
    values: Annotated[list[LineValue], Field(min_length=1)]


@router.patch("/invoices/{invoice_id}")
def decide_value(invoice_id: UUID, change: Change, owner: Owner) -> InvoiceFound:
    """Accept or change one value. Every check runs again, and the answer is the new invoice."""
    with connect() as db:
        row, invoice = _locked(db, invoice_id, change.revision, owner)
        document = row["document_id"]
        line = None if change.line is None else change.line - 1
        old = None if change.field == decide.WHOLE else value_at(invoice, line, change.field)
        if change.field != decide.WHOLE and not hasattr(old, "status"):
            raise HTTPException(422, "This invoice has no such value")
        text = decide.shown(old)
        if change.action == "change":
            text = _understood(change)
        new = store.add(db, row, invoice, line, change.field, text, owner)
        results.replace(db, owner, invoice_id, new)
        reworded = change.action == "change" and change.field in index.MEANING
        work = reworded and index.renew(db, owner, document, invoice_id)
        answer = found(db, document, invoice_id)[0]
    if work:
        index.wake()
    return answer


@router.post("/invoices/{invoice_id}/accept")
def accept_lines(invoice_id: UUID, accepted: Accepted, owner: Owner) -> InvoiceFound:
    """Accept several line values with one answer. Only those that are open for no other reason
    than a missing column heading, and only those that are named. Each gets its own decision."""
    with connect() as db:
        row, invoice = _locked(db, invoice_id, accepted.revision, owner)
        for one in accepted.values:
            value = value_at(invoice, one.line - 1, one.field)
            if value is None or not layout.asked_together(value):
                raise HTTPException(422, "One of these values needs an answer of its own")
            text = decide.shown(value)
            invoice = store.add(db, row, invoice, one.line - 1, one.field, text, owner)
        results.replace(db, owner, invoice_id, invoice)
        return found(db, row["document_id"], invoice_id)[0]


def _locked(
    db: Connection, invoice_id: UUID, revision: int, owner: str
) -> tuple[dict[str, Any], Invoice]:
    """The invoice's row and the invoice, if it is still the one that the person saw."""
    document = load(db, "invoices", invoice_id, owner)["document_id"]
    # A worker that is saving a new reading holds the same lock.
    db.execute("SELECT 1 FROM documents WHERE id = %s FOR NO KEY UPDATE", [document])
    row = load(db, "invoices", invoice_id, owner)
    if row["revision"] != revision:
        raise HTTPException(409, CHANGED)
    (invoice,) = results.load(db, document, invoice_id).invoices
    return row, invoice


def _understood(change: Change) -> str | None:
    if change.value is None:
        return None
    try:
        return decide.understand(change.field, change.value)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


def found(db: Connection, document: UUID, only: UUID | None = None) -> list[InvoiceFound]:
    """The invoices of a file as the API shows them, with possible duplicates flagged."""
    whole = duplicates.flag(db, document, results.load(db, document)).invoices
    return [
        InvoiceFound.model_validate({"id": one, "revision": revision, **dict(invoice)})
        for (one, revision), invoice in zip(results.revisions(db, document), whole, strict=True)
        if only in (None, one)
    ]


class LostCorrection(BaseModel):
    """A decision whose value is no longer there, because the file was read again."""

    id: UUID
    field: str
    before: str | None
    value: str | None
    page: int | None
    sheet: str | None
    cell: str | None
    at: datetime


def lost(db: Connection, document: UUID) -> list[LostCorrection]:
    rows = db.execute(
        "SELECT id, field, old_value AS before, new_value AS value, page_number AS page, sheet, "
        "cell, created_at AS at FROM corrections "
        "WHERE document_id = %s AND NOT placed AND dismissed_at IS NULL ORDER BY created_at, id",
        [document],
    ).fetchall()
    return [LostCorrection.model_validate(row) for row in rows]


@router.delete("/corrections/{correction_id}", status_code=204)
def dismiss(correction_id: UUID, owner: Owner) -> Response:
    """Stop asking about a correction that no longer fits. It stays in the history."""
    with connect() as db:
        if load(db, "corrections", correction_id, owner)["placed"]:
            raise HTTPException(409, "This correction is in use. Change the value instead")
        db.execute("UPDATE corrections SET dismissed_at = now() WHERE id = %s", [correction_id])
    return Response(status_code=204)
