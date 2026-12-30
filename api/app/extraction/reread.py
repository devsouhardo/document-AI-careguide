"""A second reading of a page whose checks failed, by another model. docs/extraction.md explains it.

The other model gets exactly what the first one got, and never hears what was read or what failed.
Its reading replaces a value only where the page itself confirms it, not because the maths would
then come out.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.checks import coverage, readings
from app.checks.sums import NAMES as SUMS
from app.extraction.interpret import OnPage, read_page
from app.extraction.reply import Cell, Line, PageInvoice, PageReply
from app.files.page import Word
from app.schema.result import HEADER, LINE, Check, DocumentResult, Invoice, PagePlace

SECOND, HARDEST = "gemini-3.5-flash-lite", "gemini-3.8-flash"
# So that one bad file can't use up a day's allowance.
MOST_PAGES = {SECOND: 10, HARDEST: 3}

# What a wrong reading can cause. Others, such as a duplicate, stay true however often it is read.
FIXABLE = SUMS | {
    readings.NAME,
    coverage.NAME,
    "on_page",
    "position",
    "label",
    "label_absent",
    "required",
}
AT_THE_END = ("subtotal", "tax", "total")
NUMBERS = ("quantity", "unit_price", "amount")


# --- Which pages --------------------------------------------------------------------------------


def doubtful_pages(result: DocumentResult) -> list[int]:
    """The pages where something failed that another reading could settle."""
    pages: set[int] = set()
    for invoice in result.invoices:
        if not invoice.pages:
            continue
        for field, value in _values(invoice):
            unread = getattr(value, "reason", None) == "unreadable"
            if unread or _failed(value, FIXABLE):
                place = getattr(value, "place", None)
                usual = invoice.pages[-1 if field in AT_THE_END else 0]
                pages.add(place.page if isinstance(place, PagePlace) else usual)
        for check in invoice.checks:
            if check.name == coverage.NAME and check.result == "fail":
                named = re.match(r"Page (\d+)", check.detail or "")
                pages.add(int(named[1]) if named else invoice.pages[0])
    return sorted(pages)


def _values(invoice: Invoice) -> Iterator[tuple[str, Any]]:
    for name in HEADER:
        yield name, getattr(invoice, name)
    if isinstance(invoice.line_items, tuple):
        for line in invoice.line_items:
            for name in LINE:
                yield name, getattr(line, name)


def _failed(value: Any, names: frozenset[str] | None = None) -> bool:
    return any(
        check.result == "fail" and (names is None or check.name in names)
        for check in getattr(value, "checks", ())
    )


# --- Putting two readings together --------------------------------------------------------------


@dataclass(frozen=True)
class Settled:
    """The reading to go on with, and for each invoice whether the last two agree on its numbers.
    None when the page was read only once."""

    reply: PageReply
    agreed: tuple[bool | None, ...]


def settle(
    first: PageReply, others: Sequence[PageReply], words: Sequence[Word], page: int
) -> Settled:
    reply = first
    for other in others:
        reply = _better(reply, other, words, page)
    if not others:
        return Settled(reply, (None,) * len(reply.invoices))
    last = others[-1].invoices
    if len(last) != len(reply.invoices):
        return Settled(reply, (False,) * len(reply.invoices))
    return Settled(
        reply,
        tuple(
            _numbers(one) == _numbers(two) for one, two in zip(reply.invoices, last, strict=True)
        ),
    )


def _better(first: PageReply, second: PageReply, words: Sequence[Word], page: int) -> PageReply:
    if first == second:
        return first
    ours, theirs = read_page(first, words, page), read_page(second, words, page)
    if len(ours) != len(theirs):
        # An invoice was overlooked or split. Take the other reading whole, or not at all.
        left_out = any(one.rows.result == "fail" for one in ours) or not ours
        sound = bool(theirs) and all(_is_sound(one) for one in theirs)
        return second if left_out and sound else first
    return PageReply(
        invoices=tuple(
            _merged(*both)
            for both in zip(first.invoices, second.invoices, ours, theirs, strict=True)
        )
    )


def _merged(first: PageInvoice, second: PageInvoice, ours: OnPage, theirs: OnPage) -> PageInvoice:
    """The first reading, with each doubtful value replaced where the second is confirmed."""
    changed: dict[str, Any] = {
        name: getattr(second, name)
        for name in HEADER
        if _is_settled(getattr(ours.invoice, name), getattr(theirs.invoice, name))
    }
    mine, other = ours.invoice.line_items, theirs.invoice.line_items
    if not isinstance(other, tuple):
        return first.model_copy(update=changed)
    if isinstance(mine, tuple) and len(mine) == len(other):
        lines = []
        for index, line in enumerate(first.lines):
            cells: dict[str, Cell] = {
                name: getattr(second.lines[index], name)
                for name in LINE
                if _is_settled(getattr(mine[index], name), getattr(other[index], name))
            }
            lines.append(line.model_copy(update=cells))
        changed["lines"] = tuple(lines)
    elif ours.rows.result == "fail" and theirs.rows.result == "pass" and _is_sound(theirs):
        # A line was missing, and with this reading every row on the page is accounted for.
        changed |= {"lines": second.lines, "columns": second.columns}
    return first.model_copy(update=changed)


def _is_settled(first: Any, second: Any) -> bool:
    """Whether the second reading replaces the first: only one with a fault, and only when the
    page confirms the second."""
    if getattr(first, "printed", None) == getattr(second, "printed", None):
        return False
    if getattr(second, "printed", None) is None:
        # One saw something and the other didn't. That is a doubt, however empty the page looks.
        return False
    faulty = _failed(first) or getattr(first, "reason", None) == "unreadable"
    if not faulty or _failed(second):
        return False
    # Where the AI and OCR read different digits, a second AI that agrees with OCR settles it.
    misread = _failed(first, frozenset({readings.NAME})) and any(
        check.name == readings.NAME and check.result == "pass" for check in second.checks
    )
    return bool(second.status == "confirmed" or misread)


def _is_sound(found: OnPage) -> bool:
    """Nothing in it failed, and its amounts are on the page."""
    lines = found.invoice.line_items
    amounts = [line.amount for line in lines] if isinstance(lines, tuple) else []
    return found.rows.result == "pass" and not any(
        _failed(value) for value in [*amounts, found.invoice.total]
    )


def _numbers(invoice: PageInvoice) -> list[str | None]:
    def text(cell: Cell) -> str | None:
        return re.sub(r"\s", "", cell.printed) if cell.printed else None

    def row(line: Line) -> list[str | None]:
        return [text(getattr(line, name)) for name in NUMBERS]

    sums = [text(getattr(invoice, name)) for name in AT_THE_END]
    return sums + [one for line in invoice.lines for one in row(line)]


# --- When reading again doesn't help ------------------------------------------------------------


def inconsistent(invoice: Invoice, agreed: Mapping[int, bool | None]) -> Check | None:
    """Two readings agree on every number, and the maths still fails: then the document itself
    is wrong, and no reading will change that."""
    wrong = [value for _, value in _values(invoice) if _failed(value, SUMS)]
    pages = {value.place.page for value in wrong if isinstance(value.place, PagePlace)}
    if not pages or not all(agreed.get(page) for page in pages):
        return None
    return Check(
        name="inconsistent",
        result="fail",
        confirms=False,
        detail="Two readings agree, so the document's own numbers don't add up",
    )
