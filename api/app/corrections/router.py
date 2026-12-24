"""Accepting and changing values."""

from collections.abc import Collection
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from app import results
from app.auth import Owner, load
from app.checks import duplicates, layout, suppliers
from app.corrections import decide, store, suggestions
from app.corrections.spots import value_at
from app.corrections.suggestions import Suggestion
from app.db import Connection, connect
from app.schema.result import HEADER, LINE, Invoice
from app.search import index

router = APIRouter(tags=["corrections"])

CHANGED = "This invoice was changed in the meantime. Look at it again"


class InvoiceFound(Invoice):
    id: UUID = Field(description="Changes when the file is read or put together again")
    revision: int = Field(description="Send it with a change, to say which version you saw")
    suggestions: tuple[Suggestion, ...] = Field(
        description="What agents would put in place of its open values. A person decides"
    )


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
    suggestion: UUID | None = Field(
        default=None,
        description="The agent's suggestion that the person accepts with this `change`. Its value "
        "must be the same one",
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
        if self.suggestion and self.action != "change":
            raise ValueError("a suggestion changes the value")
        return self


class LineValue(BaseModel):
    line: int = Field(ge=1, description="Which line, counted from 1")
    field: Literal["description", "quantity", "unit_price", "amount"]


class Accepted(BaseModel):
    """The line values that a person saw together and found right."""

    revision: int
    values: Annotated[list[LineValue], Field(min_length=1)]


class SeenInvoice(BaseModel):
    id: UUID
    revision: int


class SameSupplier(BaseModel):
    """The invoices of a file on which a person saw the same supplier and found it right."""

    invoices: Annotated[list[SeenInvoice], Field(min_length=1)] = Field(
        description="The one that the person looked at comes first. The others are settled "
        "because of that answer"
    )

    @model_validator(mode="after")
    def _names_each_once(self) -> SameSupplier:
        if len({one.id for one in self.invoices}) < len(self.invoices):
            raise ValueError("an invoice is named twice")
        return self


@router.patch("/invoices/{invoice_id}")
def decide_value(invoice_id: UUID, change: Change, owner: Owner) -> InvoiceFound:
    """Accept or change one value. Every check runs again, and the answer is the new invoice.

    Changing a supplier whose acceptance also settled other invoices opens those again."""
    with connect() as db:
        row, invoice = locked(db, invoice_id, change.revision, owner)
        document = row["document_id"]
        line = None if change.line is None else change.line - 1
        old = None if change.field == decide.WHOLE else value_at(invoice, line, change.field)
        if change.field != decide.WHOLE and not hasattr(old, "status"):
            raise HTTPException(422, "This invoice has no such value")
        text = decide.shown(old)
        if change.action == "change":
            text = _understood(change)
        by = None
        if change.suggestion:
            about = (change.line, change.field, text)
            by = suggestions.key_of(db, document, (invoice_id, invoice), change.suggestion, about)
            if by is None:
                raise HTTPException(409, "This suggestion is no longer there. Look again")
        known = getattr(old, "decision", None)
        if known and known.because_of is None and text == decide.shown(old):
            # They said so before, and what rests on that answer still does.
            return found(db, document, [invoice_id])[0]
        new = store.add(db, row, invoice, line, change.field, text, owner, suggested_by=by)
        results.replace(db, owner, invoice_id, new)
        if known and change.field == "supplier":
            store.take_back(db, owner, document, known.id)
        reworded = change.action == "change" and change.field in index.MEANING
        work = reworded and index.renew(db, owner, document, invoice_id)
        answer = found(db, document, [invoice_id])[0]
    if work:
        index.wake()
    return answer


@router.post("/invoices/{invoice_id}/accept")
def accept_lines(invoice_id: UUID, accepted: Accepted, owner: Owner) -> InvoiceFound:
    """Accept several line values with one answer. Only those that are open for no other reason
    than a missing column heading, and only those that are named. Each gets its own decision."""
    with connect() as db:
        row, invoice = locked(db, invoice_id, accepted.revision, owner)
        for one in accepted.values:
            value = value_at(invoice, one.line - 1, one.field)
            if value is None or not layout.asked_together(value):
                raise HTTPException(422, "One of these values needs an answer of its own")
            text = decide.shown(value)
            invoice = store.add(db, row, invoice, one.line - 1, one.field, text, owner)
        results.replace(db, owner, invoice_id, invoice)
        return found(db, row["document_id"], [invoice_id])[0]


@router.post("/documents/{document_id}/accept-supplier")
def accept_supplier(document_id: UUID, same: SameSupplier, owner: Owner) -> list[InvoiceFound]:
    """Accept one supplier on every invoice named, when each page shows exactly the same name and
    nothing is wrong with it. Each gets a decision of its own, which says whose answer it rests on.
    Nothing is saved unless all of them are still as the person saw them."""
    with connect() as db:
        load(db, "documents", document_id, owner)
        db.execute("SELECT 1 FROM documents WHERE id = %s FOR NO KEY UPDATE", [document_id])
        # It may have been deleted while this waited.
        load(db, "documents", document_id, owner)
        now = dict(results.revisions(db, document_id))
        if any(now.get(one.id) != one.revision for one in same.invoices):
            raise HTTPException(409, "One of these invoices was changed. Look at them again")
        whole = loaded(db, document_id, [one.id for one in same.invoices])
        named = [whole[one.id].supplier for one in same.invoices]
        names = {decide.shown(one) for one in named}
        if len(names) > 1 or not all(suppliers.asked_once(one) for one in named):
            raise HTTPException(422, "One of these suppliers needs an answer of its own")
        (name,) = names
        answer: UUID | None = None
        for one in same.invoices:
            row = {"id": one.id, "owner_id": owner, "document_id": document_id}
            invoice = store.add(db, row, whole[one.id], None, "supplier", name, owner, answer)
            results.replace(db, owner, one.id, invoice)
            if answer is None and invoice.supplier.decision:
                answer = invoice.supplier.decision.id
        after = {one.id: one for one in found(db, document_id, [one.id for one in same.invoices])}
        return [after[one.id] for one in same.invoices]


def locked(
    db: Connection, invoice_id: UUID, revision: int, owner: str
) -> tuple[dict[str, Any], Invoice]:
    """The invoice's row and the invoice, if it is still the one that the person saw."""
    document = load(db, "invoices", invoice_id, owner)["document_id"]
    # A worker that is saving a new reading holds the same lock.
    db.execute("SELECT 1 FROM documents WHERE id = %s FOR NO KEY UPDATE", [document])
    row = load(db, "invoices", invoice_id, owner)
    if row["revision"] != revision:
        raise HTTPException(409, CHANGED)
    (invoice,) = results.load(db, document, [invoice_id]).invoices
    return row, invoice


def _understood(change: Change) -> str | None:
    if change.value is None:
        return None
    try:
        return decide.understand(change.field, change.value)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


def loaded(
    db: Connection, document: UUID, only: Collection[UUID] | None = None
) -> dict[UUID, Invoice]:
    """The invoices of a file by their ID, or only these of them."""
    ids = [one for one, _ in results.revisions(db, document) if only is None or one in only]
    return dict(zip(ids, results.load(db, document, only).invoices, strict=True))


def found(
    db: Connection, document: UUID, only: Collection[UUID] | None = None
) -> list[InvoiceFound]:
    """The invoices of a file as the API shows them, with possible duplicates flagged. Name the
    ones that are needed: a file can have 1,000, and all of them take seconds."""
    known = duplicates.flag(db, document, loaded(db, document, only))
    revisions = dict(results.revisions(db, document))
    waiting = suggestions.waiting(db, document, known)
    return [
        InvoiceFound.model_validate(
            {
                "id": one,
                "revision": revisions[one],
                "suggestions": tuple(waiting[one]),
                **dict(invoice),
            }
        )
        for one, invoice in known.items()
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


@router.delete("/suggestions/{suggestion_id}", status_code=204)
def dismiss_suggestion(suggestion_id: UUID, owner: Owner) -> Response:
    """Stop showing what an agent suggested. The value stays as it is, and the same suggestion
    isn't taken again. Doing this twice changes nothing."""
    with connect() as db:
        load(db, "suggestions", suggestion_id, owner)
        gone = db.execute(
            "UPDATE suggestions SET dismissed_at = coalesce(dismissed_at, now()) "
            "WHERE id = %s RETURNING id",
            [suggestion_id],
        ).fetchone()
        if gone is None:
            # Its file was deleted or read again just now.
            raise HTTPException(404, "Not found")
    return Response(status_code=204)
