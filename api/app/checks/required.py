"""What an invoice or a receipt must show. A receipt needs less."""

import re
from typing import Literal

from app.schema.result import Check, EmptyValue, Invoice

type Kind = Literal["invoice", "receipt"]

NEEDS: dict[Kind, dict[str, str]] = {
    "invoice": {
        "invoice_number": "An invoice should have a number",
        "invoice_date": "An invoice should have a date",
        "supplier": "An invoice should name its supplier",
        "total": "An invoice should have a total",
    },
    "receipt": {
        "invoice_date": "A receipt should have a date",
        "supplier": "A receipt should name the shop",
        "total": "A receipt should have a total",
    },
}
SAYS_INVOICE = re.compile(r"\b(?:invoice|bill(?:ed)? to|purchase order|due date)\b", re.IGNORECASE)


def kind_of(invoice: Invoice, text: str) -> Kind:
    """A receipt names no customer, and doesn't call itself an invoice."""
    named = not isinstance(invoice.customer, EmptyValue)
    return "invoice" if named or SAYS_INVOICE.search(text) else "receipt"


def check(invoice: Invoice, kind: Kind) -> Invoice:
    changed = {}
    for field, detail in NEEDS[kind].items():
        value = getattr(invoice, field)
        # Any other reason already says what is wrong.
        if isinstance(value, EmptyValue) and value.reason == "not_printed":
            missing = Check(name="required", result="fail", confirms=False, detail=detail)
            changed[field] = value.model_copy(update={"checks": (*value.checks, missing)})
    return invoice.model_copy(update=changed)
