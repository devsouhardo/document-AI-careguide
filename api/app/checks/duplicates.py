"""Finds an invoice that was already uploaded, perhaps as another file.

It is worked out when a result is shown, not saved with it. So the flag goes away when the first
one is deleted, and it doesn't matter which of two files was read faster.
"""

import re
from typing import Any
from uuid import UUID

from app.db import Connection
from app.schema.result import Check, DocumentResult, Invoice, PrintedValue

type Key = tuple[str, str | None, Any, Any]


def flag(db: Connection, document: UUID, result: DocumentResult) -> DocumentResult:
    """Add a failed check to each invoice that an earlier one is equal to."""
    keys = [_key(invoice) for invoice in result.invoices]
    wanted = {(key[2], key[3]) for key in keys if key}
    # Only files of the same person, uploaded before this one.
    earlier: dict[Key, str] = {}
    for day, total in wanted:
        for row in db.execute(
            "SELECT other.filename, invoices.supplier, invoices.invoice_number, "
            "invoices.invoice_date, invoices.total FROM documents this "
            "JOIN documents other ON other.owner_id = this.owner_id "
            "AND (other.created_at, other.id) < (this.created_at, this.id) "
            "JOIN invoices ON invoices.document_id = other.id "
            "WHERE this.id = %s AND invoices.invoice_date = %s AND invoices.total = %s "
            "ORDER BY other.created_at DESC",
            [document, day, total],
        ):
            found = (_plain(row["supplier"]), _plain(row["invoice_number"]) or None, day, total)
            earlier[found] = f"in {row['filename']}"
    flagged = []
    for position, (invoice, key) in enumerate(zip(result.invoices, keys, strict=True), start=1):
        where = earlier.get(key) if key else None
        flagged.append(_flagged(invoice, where) if where else invoice)
        if key:
            earlier.setdefault(key, f"in this file, as invoice {position}")
    return result.model_copy(update={"invoices": tuple(flagged)})


def _key(invoice: Invoice) -> Key | None:
    """Supplier, number, date and total. A number alone proves nothing: suppliers share them.
    A receipt may have no number, but anything else that is missing leaves nothing to compare."""
    supplier, day, total = invoice.supplier, invoice.invoice_date, invoice.total
    number = invoice.invoice_number
    if not (
        isinstance(supplier, PrintedValue)
        and isinstance(day, PrintedValue)
        and isinstance(total, PrintedValue)
    ):
        return None
    if not isinstance(number, PrintedValue):
        return (
            (_plain(supplier.value), None, day.value, total.value)
            if number.reason == "not_printed"
            else None
        )
    return _plain(supplier.value), _plain(number.value), day.value, total.value


def _plain(text: str | None) -> str:
    """Case, spaces and punctuation differ between two scans of the same paper."""
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def _flagged(invoice: Invoice, where: str) -> Invoice:
    check = Check(
        name="duplicate",
        result="fail",
        confirms=False,
        detail=f"The same invoice is already {where}",
    )
    return invoice.model_copy(update={"checks": (*invoice.checks, check)})
