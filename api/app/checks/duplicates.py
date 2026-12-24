"""Finds an invoice that was already uploaded, perhaps as another file.

It is worked out when a result is shown, not saved with it. So the flag goes away when the first
one is deleted, and it doesn't matter which of two files was read faster.
"""

import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.db import Connection
from app.schema.result import Check, Invoice

type Key = tuple[str, str | None, Any, Any]


def flag(db: Connection, document: UUID, invoices: Mapping[UUID, Invoice]) -> dict[UUID, Invoice]:
    """Add a failed check to each of these invoices of a file that an earlier one is equal to."""
    known = _known(db, document)
    return {
        one: _flagged(invoice, known[one]) if one in known else invoice
        for one, invoice in invoices.items()
    }


def _known(db: Connection, document: UUID) -> dict[UUID, str]:
    """Where the earlier one is, for every invoice of the file that has one. It only looks at the
    few values that it compares, because a file can have 1,000 invoices."""
    # Only files of the same person, uploaded before this one.
    earlier: dict[Key, str] = {}
    for row in db.execute(
        "SELECT other.filename, invoices.supplier, invoices.invoice_number, "
        "invoices.invoice_date, invoices.total FROM documents this "
        "JOIN documents other ON other.owner_id = this.owner_id "
        "AND (other.created_at, other.id) < (this.created_at, this.id) "
        "JOIN invoices ON invoices.document_id = other.id "
        "WHERE this.id = %s AND (invoices.invoice_date, invoices.total) IN "
        "(SELECT invoice_date, total FROM invoices WHERE document_id = this.id) "
        "ORDER BY other.created_at DESC",
        [document],
    ):
        number = _plain(row["invoice_number"]) or None
        earlier[_plain(row["supplier"]), number, row["invoice_date"], row["total"]] = (
            f"in {row['filename']}"
        )
    found = {}
    for position, row in enumerate(
        db.execute(
            "SELECT id, supplier, invoice_number, invoice_date, "
            # One that we worked out ourselves is no evidence.
            "(SELECT total FROM evidence WHERE invoice_id = invoices.id AND field = 'total' "
            "AND line_item_id IS NULL AND kind = 'printed') AS total, "
            "(SELECT reason FROM evidence WHERE invoice_id = invoices.id "
            "AND field = 'invoice_number' AND line_item_id IS NULL) AS no_number "
            "FROM invoices WHERE document_id = %s ORDER BY position",
            [document],
        ),
        start=1,
    ):
        key = _key(row)
        if key is None:
            continue
        if key in earlier:
            found[row["id"]] = earlier[key]
        else:
            earlier[key] = f"in this file, as invoice {position}"
    return found


def _key(row: dict[str, Any]) -> Key | None:
    """Supplier, number, date and total. A number alone proves nothing: suppliers share them.
    A receipt may have no number, but anything else that is missing leaves nothing to compare."""
    supplier, day, total = row["supplier"], row["invoice_date"], row["total"]
    if supplier is None or day is None or total is None:
        return None
    if row["no_number"]:
        return (_plain(supplier), None, day, total) if row["no_number"] == "not_printed" else None
    return _plain(supplier), _plain(row["invoice_number"]), day, total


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
