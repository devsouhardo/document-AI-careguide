"""The shape the AI must answer in: printed text only, never a converted value."""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _blank_is_null(value: Any) -> Any:
    return None if isinstance(value, str) and not value.strip() else value


type Copied = Annotated[str | None, BeforeValidator(_blank_is_null)]


class Cell(_Reply):
    printed: Copied
    why_empty: Literal["not_printed", "unreadable"] | None

    @model_validator(mode="after")
    def _says_why(self) -> Self:
        if self.printed is None and self.why_empty is None:
            raise ValueError("an empty value needs a reason")
        return self


class Labelled(Cell):
    label: Copied


class Line(_Reply):
    description: Cell
    quantity: Cell
    unit_price: Cell
    amount: Cell


class Columns(_Reply):
    description: Copied
    quantity: Copied
    unit_price: Copied
    amount: Copied


class PageInvoice(_Reply):
    invoice_number: Labelled
    invoice_date: Labelled
    supplier: Labelled
    customer: Labelled
    currency: Labelled
    subtotal: Labelled
    tax: Labelled
    total: Labelled
    columns: Columns
    lines: tuple[Line, ...]


class PageReply(_Reply):
    """Everything on one page. No invoices is a normal answer."""

    invoices: tuple[PageInvoice, ...]
