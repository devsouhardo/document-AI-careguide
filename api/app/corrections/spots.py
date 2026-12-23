"""Finds a corrected value again after the file was read or put together anew.

A decision hangs on a spot of the file: the box or cell of its value. A value that has no spot,
because nothing was printed, is found through another one in the same line or invoice.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from app.schema.result import (
    HEADER,
    LINE,
    Box,
    CellPlace,
    DocumentResult,
    Invoice,
    PagePlace,
)

SIDES = ("left", "top", "right", "bottom")
# A second reading may draw the box of the same words a little larger or smaller.
SAME_BOX = 0.5


@dataclass(frozen=True)
class Target:
    """One value: its invoice and line, both counted from 0."""

    invoice: int
    line: int | None
    field: str


@dataclass(frozen=True)
class Spot:
    """Where a decision hangs. `field` is the one whose place this is."""

    field: str | None
    place: PagePlace | CellPlace | None


def value_at(invoice: Invoice, line: int | None, field: str) -> Any:
    """The value, or None when the invoice has no such line."""
    if line is None:
        return getattr(invoice, field)
    lines = invoice.line_items
    if not isinstance(lines, tuple) or not 0 <= line < len(lines):
        return None
    return getattr(lines[line], field)


def spot_of(invoice: Invoice, line: int | None, field: str) -> Spot:
    own = [] if field == "checks" else [(field, value_at(invoice, line, field))]
    for name, value in (*own, *_neighbours(invoice, line)):
        place = getattr(value, "place", None)
        if isinstance(place, CellPlace) or (isinstance(place, PagePlace) and place.box):
            return Spot(name, place)
    # Nothing in it has a place. Its page may still be enough.
    page = PagePlace(page=invoice.pages[0], box=None) if invoice.pages else None
    return Spot(None, page)


def _neighbours(invoice: Invoice, line: int | None) -> Iterator[tuple[str, Any]]:
    lines = invoice.line_items if isinstance(invoice.line_items, tuple) else ()
    if line is None:
        yield from ((name, getattr(invoice, name)) for name in HEADER)
        yield from ((name, getattr(one, name)) for one in lines for name in LINE)
    else:
        yield from ((name, getattr(lines[line], name)) for name in LINE)


def find(result: DocumentResult, spot: Spot, field: str, in_line: bool) -> Target | None:
    """The value that a decision about `field` belongs to now, or None when that isn't certain."""
    if spot.field is None or spot.place is None:
        return _only_one_on_page(result, spot, field, in_line)
    best: tuple[float, Target] | None = None
    for position, invoice in enumerate(result.invoices):
        for line, name, value in _values(invoice):
            if name != spot.field or (in_line and line is None):
                continue
            share = _same(spot.place, getattr(value, "place", None))
            if share > SAME_BOX and (best is None or share > best[0]):
                best = (share, Target(position, line if in_line else None, field))
    return best[1] if best else None


def _only_one_on_page(
    result: DocumentResult, spot: Spot, field: str, in_line: bool
) -> Target | None:
    if in_line or not isinstance(spot.place, PagePlace):
        return None
    page = spot.place.page
    found = [at for at, invoice in enumerate(result.invoices) if page in invoice.pages]
    return Target(found[0], None, field) if len(found) == 1 else None


def _values(invoice: Invoice) -> Iterator[tuple[int | None, str, Any]]:
    for name in HEADER:
        yield None, name, getattr(invoice, name)
    if isinstance(invoice.line_items, tuple):
        for number, line in enumerate(invoice.line_items):
            for name in LINE:
                yield number, name, getattr(line, name)


def _same(one: PagePlace | CellPlace, other: Any) -> float:
    """How far two places are the same spot, from 0 to 1."""
    if isinstance(one, CellPlace):
        return float(one == other)
    if not isinstance(other, PagePlace) or one.page != other.page or not one.box or not other.box:
        return 0.0
    first, second = one.box, other.box
    across = min(first.right, second.right) - max(first.left, second.left)
    down = min(first.bottom, second.bottom) - max(first.top, second.top)
    if across <= 0 or down <= 0:
        return 0.0
    return across * down / (_area(first) + _area(second) - across * down)


def _area(box: Box) -> float:
    return (box.right - box.left) * (box.bottom - box.top)
