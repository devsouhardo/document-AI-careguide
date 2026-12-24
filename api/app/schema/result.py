"""The result format every part of the system reads and writes. See docs/result-format.md."""

import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
    computed_field,
    model_validator,
)

DECIMAL = r"^-?[0-9]+(\.[0-9]+)?$"
ISO_DATE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


def _exact_decimal(value: object) -> Decimal:
    """Take a Decimal or a plain decimal string. A float has already lost the exact amount."""
    if isinstance(value, Decimal):
        if value.is_finite():
            return value
    elif isinstance(value, str) and re.fullmatch(DECIMAL, value):
        return Decimal(value)
    raise ValueError('must be an exact decimal, written as a string such as "1250.00"')


def _calendar_date(value: object) -> date:
    """Take a date or YYYY-MM-DD. Pydantic alone would also read a number as a timestamp."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(ISO_DATE, value):
        return date.fromisoformat(value)
    raise ValueError("must be a date written as YYYY-MM-DD")


Text = Annotated[str, StringConstraints(pattern=r"\S")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]
ExactDecimal = Annotated[
    Decimal,
    BeforeValidator(_exact_decimal),
    PlainSerializer(lambda value: format(value, "f"), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": DECIMAL}),
]

CheckResult = Literal["pass", "fail", "not_checked"]
Status = Literal["confirmed", "needs_review"]
EmptyReason = Literal["not_printed", "unreadable", "unclear", "not_read"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Box(Model):
    """Fractions of the page as displayed, measured from its top left corner."""

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _has_area(self) -> Self:
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError("left must be before right, and top above bottom")
        return self


class PagePlace(Model):
    kind: Literal["page"] = "page"
    page: int = Field(ge=1)
    box: Box | None = Field(description="Null when the value was read but not found on the page")


class CellPlace(Model):
    kind: Literal["cell"] = "cell"
    sheet: Text | None = Field(description="Null for a CSV file, which has no sheets")
    cell: str = Field(pattern=r"^[A-Z]{1,3}[1-9][0-9]*$")


Place = Annotated[PagePlace | CellPlace, Field(discriminator="kind")]


class Check(Model):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    result: CheckResult
    confirms: bool = Field(
        description="Whether a pass is evidence for the value. False for a check that can only "
        "find faults, such as a valid format"
    )
    detail: Text | None = Field(description="Plain words for the reviewer")

    @model_validator(mode="after")
    def _explains_itself(self) -> Self:
        if self.result != "pass" and self.detail is None:
            raise ValueError(f"a check that is {self.result} needs a detail")
        return self


# strict=False lets a list stand in for the tuple. The checks inside stay strict.
Checks = Annotated[tuple[Check, ...], Field(strict=False)]


def _status(checks: Iterable[Check]) -> Status:
    """One confirming pass and no failure. Anything less, including no checks, needs a person."""
    checks = tuple(checks)
    if any(check.result == "fail" for check in checks):
        return "needs_review"
    if any(check.result == "pass" and check.confirms for check in checks):
        return "confirmed"
    return "needs_review"


class Decision(Model):
    """What a person decided. It outranks every reading and every check."""

    id: UUID
    before: str | None = Field(description="What had been read. Null when nothing was")
    by: str
    at: AwareDatetime
    suggested_by: str | None = Field(
        default=None,
        exclude_if=lambda name: name is None,
        description="The name of the access key whose agent had suggested the value. Left out when "
        "the person found it themselves",
    )
    because_of: UUID | None = Field(
        default=None,
        exclude_if=lambda answer: answer is None,
        description="The decision about another invoice that settled this one as well. Left out "
        "when a person decided about this value itself",
    )


# Left out of the saved result when there is none.
Decided = Annotated[
    Decision | None,
    Field(
        exclude_if=lambda decision: decision is None,
        description="Set once a person accepted or changed it. It is then confirmed",
    ),
]


class _Value(Model):
    """Status is always worked out, so no one can set it and it can't go stale."""

    decision: Decided = None

    def _work_out_status(self) -> Status:
        return "needs_review"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> Status:
        return "confirmed" if self.decision else self._work_out_status()

    @model_validator(mode="wrap")
    @classmethod
    def _status_matches(cls, data: Any, handler: ModelWrapValidatorHandler[Self]) -> Self:
        """Saved results include the status, so accept it back only when it is still true."""
        if not isinstance(data, dict) or "status" not in data:
            return handler(data)
        value = handler({key: item for key, item in data.items() if key != "status"})
        if data["status"] != value.status:
            raise ValueError(f"status must be {value.status}, which is what the checks support")
        return value


class PrintedValue[T](_Value):
    """Read from the document, with the place it was read from."""

    kind: Literal["printed"] = "printed"
    printed: Text = Field(description="The text exactly as printed")
    value: T
    label: Text | None = Field(description="The label or column heading, null when there is none")
    place: Place | None = Field(description="Null only when a person added the value")
    checks: Checks

    @model_validator(mode="after")
    def _comes_from_somewhere(self) -> Self:
        if self.place is None and self.decision is None:
            raise ValueError("a value that was read needs its place")
        return self

    def _work_out_status(self) -> Status:
        if isinstance(self.place, PagePlace) and self.place.box is None:
            return "needs_review"
        return _status(self.checks)


class EmptyValue(_Value):
    """No value, and why. Never the same as zero."""

    kind: Literal["empty"] = "empty"
    reason: EmptyReason
    printed: Text | None = Field(description="The text that couldn't be turned into a value")
    label: Text | None
    place: Place | None
    checks: Checks

    @model_validator(mode="after")
    def _reason_fits(self) -> Self:
        if self.reason == "unclear" and (self.printed is None or self.place is None):
            raise ValueError("an unclear value needs its printed text and place")
        if self.reason in ("not_printed", "not_read") and self.printed is not None:
            raise ValueError(f"a value that is {self.reason} can't have printed text")
        return self

    def _work_out_status(self) -> Status:
        # Only an absence can be confirmed. Any other reason means there may be a value to find.
        return _status(self.checks) if self.reason == "not_printed" else "needs_review"


class CalculatedValue(_Value):
    """Worked out by us. It has no place or checks, so it can't be confirmed or be evidence."""

    kind: Literal["calculated"] = "calculated"
    value: ExactDecimal
    reason: EmptyReason = Field(description="Why there is no printed value to use")


type Read[T] = Annotated[PrintedValue[T] | EmptyValue, Field(discriminator="kind")]
type Amount = Annotated[
    PrintedValue[ExactDecimal] | CalculatedValue | EmptyValue, Field(discriminator="kind")
]


class LineItem(Model):
    description: Read[Text]
    quantity: Amount
    unit_price: Amount
    amount: Amount


class Extra(Model):
    """An amount that may be part of the total, but has no field of its own."""

    kind: Literal["discount", "charge", "rounding"]
    value: ExactDecimal


class Invoice(Model):
    invoice_number: Read[Text]
    invoice_date: Read[CalendarDate]
    supplier: Read[Text]
    customer: Read[Text]
    currency: Read[Currency]
    subtotal: Amount
    tax: Amount
    total: Amount
    line_items: Annotated[tuple[LineItem, ...], Field(min_length=1, strict=False)] | EmptyValue = (
        Field(description="The lines, or an empty value saying why there are none")
    )
    pages: Annotated[tuple[Annotated[int, Field(ge=1)], ...], Field(strict=False)] = Field(
        default=(), description="The pages it was read from, in order. None for a spreadsheet"
    )
    checks: Checks = Field(
        default=(), description="Checks of the invoice as a whole, such as how pages were joined"
    )
    extras: Annotated[tuple[Extra, ...], Field(strict=False)] = Field(
        default=(),
        exclude_if=lambda extras: not extras,
        description="Discounts, shipping and such that the document prints. Left out when empty",
    )
    decision: Decided = None


# The single values of an invoice and of a line, in order.
HEADER = tuple(
    name
    for name in Invoice.model_fields
    if name not in ("line_items", "pages", "checks", "extras", "decision")
)
LINE = tuple(LineItem.model_fields)


class DocumentResult(Model):
    """Everything read from one file. No invoices is a valid result."""

    schema_version: Literal[1]
    invoices: Annotated[tuple[Invoice, ...], Field(strict=False)]
