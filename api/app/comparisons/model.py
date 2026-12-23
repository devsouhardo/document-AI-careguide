"""The answer to a comparison. Positions and line numbers count from 1, in the order of each
file's results, and stand for what is there while the comparison is current."""

from typing import Annotated, Literal

from pydantic import Field

from app.schema.result import EmptyReason, Model, Place, Status

type Side = Literal["left", "right"]
type Many[T] = Annotated[tuple[T, ...], Field(strict=False)]


class Seen(Model):
    """What one file says, and where it says so."""

    kind: Literal["printed", "empty", "calculated"]
    value: str | None = Field(description="As in the results. Null when it is empty, never zero")
    printed: str | None
    reason: EmptyReason | None = Field(description="Why it is empty")
    status: Status
    place: Place | None = Field(description="The page and box, or the sheet and cell")


class Finding(Model):
    """One value on both sides. Null on a side that has nothing to point at."""

    field: str
    left: Seen | None
    right: Seen | None
    why: str | None = Field(
        description="Why a person should look. Null for a difference between two confirmed values"
    )


class LineSeen(Model):
    line: int
    description: Seen
    quantity: Seen
    unit_price: Seen
    amount: Seen


class ComparedLine(Model):
    status: Literal["different", "missing_left", "missing_right", "unsure"]
    left: LineSeen | None
    right: LineSeen | None
    differences: Many[Finding] = ()
    doubts: Many[Finding] = ()
    reasons: Many[str] = ()
    candidates: Many[int] = Field(
        default=(), description="Lines of the other side that it fits equally well"
    )


class InvoiceSeen(Model):
    position: int
    invoice_number: Seen
    invoice_date: Seen
    supplier: Seen
    total: Seen


class ComparedInvoice(Model):
    """Every invoice of both files is in exactly one of these."""

    status: Literal["matched", "different", "missing_left", "missing_right", "unsure"] = Field(
        description="`missing_left` is only in the right file, and `missing_right` only in the left"
    )
    left: InvoiceSeen | None
    right: InvoiceSeen | None
    differences: Many[Finding] = Field(default=(), description="Values that are not the same")
    doubts: Many[Finding] = Field(
        default=(), description="Values that are not known to differ, but aren't confirmed"
    )
    reasons: Many[str] = Field(default=(), description="Doubts about the invoice as a whole")
    notes: Many[str] = Field(
        default=(), description="Worth knowing, but no doubt. A match can have some too"
    )
    not_compared: Many[str] = Field(
        default=(), description="Fields for which one of the files, a spreadsheet, has no column"
    )
    candidates: Many[int] = Field(
        default=(), description="Invoices of the other side that it fits equally well"
    )
    lines_compared: int = Field(default=0, description="How many lines have one on the other side")
    lines: Many[ComparedLine] = Field(
        default=(), description="Only the lines that aren't the same and confirmed on both sides"
    )


class Counts(Model):
    left: int = Field(description="Invoices in the left file")
    right: int
    compared: int = Field(description="Invoices that were found on both sides")
    matched: int
    different: int
    missing_left: int
    missing_right: int
    unsure: int


class Compared(Model):
    counts: Counts
    invoices: Many[ComparedInvoice]
