"""What agents suggest about values. It changes nothing until a person accepts it, and then it is a
correction like any other. See docs/corrections.md.

Nothing removes one that no longer fits. It is left out wherever they are read, by `_fitting`.
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app import results
from app.corrections import decide
from app.corrections.spots import value_at
from app.db import Connection
from app.jobs import limits
from app.schema.result import Invoice

# Different ones for the same value, also those that a person dismissed.
EACH_VALUE = 3
# Those that wait for a person in one file.
EACH_FILE = 50


class Suggestion(BaseModel):
    """What an agent would put in place of an open value. Its words are plain text from outside."""

    id: UUID
    field: str
    line: int | None
    value: str | None = Field(description="Null says that nothing is printed")
    reason: str
    key_name: str = Field(description="What the person calls the key that the agent used")


class NotTaken(Exception):
    """Why this can't be suggested, in our own words."""


def waiting(
    db: Connection, document: UUID, invoices: Mapping[UUID, Invoice]
) -> dict[UUID, list[Suggestion]]:
    """The suggestions that a person can still accept, for each of these invoices."""
    found: dict[UUID, list[Suggestion]] = {one: [] for one in invoices}
    for row in _fitting(db, document, invoices):
        if not row["dismissed_at"]:
            found[row["invoice_id"]].append(
                Suggestion.model_validate(row | {"line": row["line_position"]})
            )
    return found


def add(
    db: Connection,
    invoice: dict[str, Any],
    key: UUID,
    line: int | None,
    field: str,
    value: str | None,
    reason: str,
) -> bool:
    """Keep a suggestion. False when the same one is waiting already. `invoice` is the invoice's
    own row, and its document is locked, so that two at once can't both take the last place."""
    document = invoice["document_id"]
    ids = [one for one, _ in results.revisions(db, document)]
    whole = dict(zip(ids, results.load(db, document).invoices, strict=True))
    now = value_at(whole[invoice["id"]], None if line is None else line - 1, field)
    if now is None:
        raise NotTaken("This invoice has no such line")
    if now.status == "confirmed":
        raise NotTaken(
            "This value is confirmed, so nothing can be suggested for it. If you think it is "
            "wrong, tell the person. They can change it on the website"
        )
    try:
        text = None if value is None else decide.understand(field, value)
    except ValueError as error:
        raise NotTaken(str(error)) from error
    if _same(field, decide.shown(now), text):
        raise NotTaken("That is what was read already. Only a person can confirm it")

    known = _fitting(db, document, whole)
    here = [
        one
        for one in known
        if (one["invoice_id"], one["line_position"], one["field"]) == (invoice["id"], line, field)
    ]
    for one in here:
        if _same(field, one["value"], text):
            if one["dismissed_at"]:
                raise NotTaken("The person saw this suggestion and dismissed it")
            return False
    if len(here) >= EACH_VALUE:
        raise NotTaken(f"This value has had {EACH_VALUE} suggestions, and it can't have more")
    if sum(not one["dismissed_at"] for one in known) >= EACH_FILE:
        raise NotTaken(
            f"{EACH_FILE} suggestions wait in this file, and it can't have more until the person "
            "has looked at some"
        )
    if used_up := limits.take_suggestion(db, invoice["owner_id"]):
        raise NotTaken(used_up)
    db.execute(
        "INSERT INTO suggestions (owner_id, invoice_id, line_position, field, seen_value, value, "
        "reason, key_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        [
            invoice["owner_id"],
            invoice["id"],
            line,
            field,
            decide.shown(now),
            text,
            reason,
            key,
        ],
    )
    return True


def key_of(
    db: Connection,
    document: UUID,
    invoice: tuple[UUID, Invoice],
    suggestion: UUID,
    about: tuple[int | None, str, str | None],
) -> UUID | None:
    """Whose suggestion this is, if it still waits and says exactly this: line, field and value."""
    for row in _fitting(db, document, dict([invoice])):
        if row["id"] == suggestion and not row["dismissed_at"]:
            says = (row["line_position"], row["field"], row["value"])
            return row["key_id"] if says == about else None
    return None


def _fitting(
    db: Connection, document: UUID, invoices: Mapping[UUID, Invoice]
) -> list[dict[str, Any]]:
    """The suggestions about values that are still open and the same as when they were made. Those
    of a cancelled key are left out, so that cancelling it ends whatever its agent was doing."""
    rows = db.execute(
        "SELECT suggestions.*, access_keys.name AS key_name FROM suggestions "
        "JOIN invoices ON invoices.id = invoice_id JOIN access_keys ON access_keys.id = key_id "
        "WHERE document_id = %s AND cancelled_at IS NULL "
        "ORDER BY suggestions.created_at, suggestions.id",
        [document],
    ).fetchall()
    return [
        row
        for row in rows
        if row["invoice_id"] in invoices and _still_fits(row, invoices[row["invoice_id"]])
    ]


def _still_fits(row: dict[str, Any], invoice: Invoice) -> bool:
    line = row["line_position"]
    value = value_at(invoice, None if line is None else line - 1, row["field"])
    return (
        value is not None
        and value.status == "needs_review"
        and decide.shown(value) == row["seen_value"]
    )


def _same(field: str, one: str | None, other: str | None) -> bool:
    """24.0 is the same amount as 24.00."""
    if one is None or other is None or field not in decide.AMOUNTS:
        return one == other
    return Decimal(one) == Decimal(other)
