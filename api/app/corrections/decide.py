"""Puts a person's decision into an invoice, and checks the invoice again. Nothing here is saved."""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from app.checks import layout, sums, thousandths
from app.checks.sums import NAMES
from app.extraction import values
from app.schema.result import (
    DECIMAL,
    HEADER,
    LINE,
    Decision,
    EmptyValue,
    Invoice,
    PrintedValue,
)

AMOUNTS = ("subtotal", "tax", "total", "quantity", "unit_price", "amount")
# The doubts about an invoice as a whole. A person can only accept them.
WHOLE = "checks"
# "There are no lines". Also only to accept.
NO_LINES = "line_items"
LONGEST = 1000


def understand(field: str, text: str) -> str:
    """What a person typed, in the one form it is saved in. Raises ValueError in plain words."""
    text = values.words(text.replace("\0", ""))
    if not text:
        raise ValueError("Write a value, or say that nothing is printed")
    if len(text) > LONGEST:
        raise ValueError("This value is too long")
    if field in AMOUNTS:
        return _amount(text)
    if field == "invoice_date":
        try:
            return values.day(text).isoformat()
        except values.Unclear:
            raise ValueError("Write the date as year-month-day, such as 2026-03-14") from None
    if field == "currency":
        if not re.fullmatch(r"[A-Za-z]{3}", text):
            raise ValueError("Write the currency as three letters, such as USD")
        return text.upper()
    return text


def _amount(text: str) -> str:
    if re.fullmatch(DECIMAL, text) and len(text) <= 40:
        return text
    try:
        return f"{values.amount(text):f}"
    except values.Unclear:
        raise ValueError("Write the amount with a point for the cents, such as 1234.50") from None


def shown(value: Any) -> str | None:
    """The value as text, the same way it is saved. None when it is empty."""
    found = getattr(value, "value", None)
    if found is None:
        return None
    return f"{found:f}" if isinstance(found, Decimal) else str(found)


def doubts(invoice: Invoice) -> list[str]:
    """What is wrong with the invoice as a whole."""
    return [check.detail or check.name for check in invoice.checks if check.result == "fail"]


def with_value(
    invoice: Invoice, line: int | None, field: str, text: str | None, decision: Decision
) -> Invoice:
    """The invoice with this value decided. `text` is in its saved form, None when it is empty."""
    if field == WHOLE:
        return invoice.model_copy(update={"decision": decision})
    if line is None:
        old = getattr(invoice, field)
        changed = _decided(old, field, text, decision)
        if shown(old) != text:
            invoice = layout.after_change(invoice, line, field)
        return check_again(invoice.model_copy(update={field: changed}))
    lines = invoice.line_items
    assert isinstance(lines, tuple)  # noqa: S101 - the caller has found this line
    if shown(getattr(lines[line], field)) != text:
        invoice = layout.after_change(invoice, line, field)
        lines = invoice.line_items
        assert isinstance(lines, tuple)  # noqa: S101 - still the same lines
    old = lines[line]
    new = old.model_copy(update={field: _decided(getattr(old, field), field, text, decision)})
    return check_again(
        invoice.model_copy(update={"line_items": (*lines[:line], new, *lines[line + 1 :])})
    )


def _decided(value: Any, field: str, text: str | None, decision: Decision) -> Any:
    if shown(value) == text and not value.kind == "calculated":
        return value.model_copy(update={"decision": decision})
    if text is None:
        return EmptyValue(
            reason="not_printed", printed=None, label=None, place=None, checks=(), decision=decision
        )
    convert: Callable[[str], Any] = str
    if field in AMOUNTS:
        convert = Decimal
    elif field == "invoice_date":
        convert = values.day
    return PrintedValue[Any](
        printed=text,
        value=convert(text),
        label=getattr(value, "label", None),
        # Still the spot to look at. The checks were about the text that was read there.
        place=getattr(value, "place", None),
        checks=(),
        decision=decision,
    )


def check_again(invoice: Invoice) -> Invoice:
    checked = thousandths.check(sums.check_again(invoice))
    if any(check.name in NAMES and check.result == "fail" for check in _checks(checked)):
        return checked
    # It adds up now, so the document's own numbers aren't wrong after all.
    left = tuple(check for check in checked.checks if check.name != "inconsistent")
    return checked.model_copy(update={"checks": left})


def _checks(invoice: Invoice) -> list[Any]:
    found = [getattr(invoice, name) for name in HEADER]
    if isinstance(invoice.line_items, tuple):
        found += [getattr(line, name) for line in invoice.line_items for name in LINE]
    return [check for value in found for check in getattr(value, "checks", ())]
