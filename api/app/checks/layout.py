"""What the layout of a till receipt proves about lines that have no column headings.

When the amounts add up to a printed sum, those rows are the lines. When nothing is left over in
them, the words are the description, and what wasn't read isn't printed. A number before the words
could still be an item's number, so it takes more to prove that it is the quantity.
"""

import re
from collections.abc import Collection, Sequence
from decimal import Decimal
from typing import Any

from app.checks import labels, sums
from app.checks.evidence import WORD_GAP, Evidence, gap, is_sign
from app.checks.sums import Sum
from app.extraction import values
from app.extraction.places import Places, around
from app.files.page import Word
from app.schema.result import (
    HEADER,
    LINE,
    Box,
    Check,
    EmptyValue,
    Invoice,
    LineItem,
    PagePlace,
    PrintedValue,
)

NAME = "layout"
WITH_CENTS = re.compile(r"\D*\d[\d.,' ]*[.,]\d\d\D*")
# Larger numbers beside the same item are rather the size of its pack, such as 250 and 500 g.
COUNT = re.compile(r"\d{1,2}")
SUMS = frozenset(labels.SUMS)


class _Unproven(Exception):
    """The layout proves nothing here. The message says why, for the person who is asked."""


def check(
    places: Places, invoices: Sequence[Invoice], extras: Sequence[Sequence[Sum]]
) -> list[Invoice]:
    """The invoices of one page, with a `layout` check on every line value without a heading."""
    page = Evidence(places)
    checked: list[Invoice] = []
    every_line_proven = bool(invoices)
    for invoice, more in zip(invoices, extras, strict=True):
        lines = invoice.line_items
        if not isinstance(lines, tuple) or any(_has_headings(page, line) for line in lines):
            checked.append(invoice)
            every_line_proven = False
            continue
        why = None
        try:
            _prove_rows(page, sums.check(invoice, more), lines)
        except _Unproven as reason:
            why, every_line_proven = str(reason), False
        counted = not why and _counts(lines)
        lines = tuple(_line(line, why, counted) for line in lines)
        checked.append(invoice.model_copy(update={"line_items": lines}))
    return _nothing_else(page, checked) if every_line_proven else checked


def asked_together(value: Any) -> bool:
    """Whether only a missing column heading leaves this value open. Such values of one invoice
    are one question. The same rule is in `progress.to_review` and the website's questions.ts."""
    if value.status == "confirmed" or not _is_understood(value):
        return False
    return any(one.name == NAME and one.result == "not_checked" for one in value.checks) and all(
        one.result != "fail" for one in value.checks
    )


def after_change(invoice: Invoice, line: int | None, field: str) -> Invoice:
    """Take back what rested on a value that a person changed. The page isn't read again here, so
    nothing can prove the others anew, and they go to a person."""
    if line is None and field == "currency":
        # The sign itself was read, and only what it stands for was missing.
        return invoice
    changed: dict[str, Any] = {
        name: _taken_back(getattr(invoice, name)) for name in ("invoice_number", "customer")
    }
    if isinstance(invoice.line_items, tuple) and (line is not None or field in SUMS):
        changed["line_items"] = tuple(
            one.model_copy(update={name: _taken_back(getattr(one, name)) for name in LINE})
            for one in invoice.line_items
        )
    return invoice.model_copy(update=changed)


def _taken_back(value: Any) -> Any:
    checks = getattr(value, "checks", ())
    if not any(one.name == NAME and one.result == "pass" for one in checks):
        return value
    note = _not_checked("You changed a value that this was worked out from")
    return value.model_copy(
        update={"checks": tuple(note if one.name == NAME else one for one in checks)}
    )


# --- The rows ----------------------------------------------------------------------------------


def _has_headings(page: Evidence, line: LineItem) -> bool:
    boxes = _boxes(line)
    return not boxes or page.has_headings(boxes[0])


def _prove_rows(page: Evidence, summed: Invoice, lines: Sequence[LineItem]) -> None:
    """Whether these rows are the lines, all of them, with nothing in them that wasn't read."""
    if any(word.confidence is not None for word in page.places.words):
        raise _Unproven("On a scan, something in the line could have been overlooked")
    goal = summed.subtotal if isinstance(summed.subtotal, PrintedValue) else summed.total
    if not any(
        one.name == "lines_add_up" and one.result == "pass" and one.confirms
        for one in getattr(goal, "checks", ())
    ):
        raise _Unproven("The lines don't add up to a printed sum, so nothing proves them")
    currency = getattr(summed.currency, "value", None)
    rows = [_prove_row(page, line, currency) for line in lines]
    rows.sort(key=lambda row: row.top)
    _prove_block(page, rows)


def _prove_row(page: Evidence, line: LineItem, currency: str | None) -> Box:
    # `Large Coffee` read as the quantity `Large` and the item `Coffee` isn't the whole name.
    if not all(_is_understood(getattr(line, one)) for one in LINE):
        raise _Unproven("Part of the line couldn't be understood")
    name, amount = _box(line.description), _box(line.amount)
    if not name or not amount or not isinstance(line.description, PrintedValue):
        raise _Unproven("A line has no description or no amount")
    text = line.description.printed
    if any(letter.isdigit() for letter in text):
        raise _Unproven(f"The number in {_quote(text)} may be a value of its own")
    if labels.is_known(text):
        raise _Unproven(f"{_quote(text)} may not be something that was sold")
    boxes = _boxes(line)
    read = [id(word) for box in boxes for word in page.places.within(box)]
    if len(read) != len(set(read)):
        raise _Unproven("Two values were read from the same spot")
    if page.is_apart(page.places.within(name)):
        raise _Unproven(f"{_quote(text)} may be two values")
    row = page.row(name)
    amounts = _amounts(line)
    if left := [
        word for word in row if id(word) not in read and not _is_mark(word, currency, amounts)
    ]:
        raise _Unproven(f"The line also shows {_quote(' '.join(word.text for word in left))}")
    return around([word.box for word in row])


def _prove_block(page: Evidence, rows: Sequence[Box]) -> None:
    """Nothing may stand between the lines, or between them and what is known to come before and
    after. At any distance, words there could go on with a line."""
    drop = page.places.drop
    first, last = rows[0], rows[-1]
    others = [
        word
        for word in page.places.words
        if not any(page.places.same_row(row, word.box) for row in rows)
    ]
    above = [word for word in others if drop(first, word.box) < 0]
    below = [word for word in others if drop(last, word.box) > 0]
    unknown = [word for word in others if drop(first, word.box) >= 0 >= drop(last, word.box)]
    if above:
        nearest = max(above, key=lambda word: drop(first, word.box)).box
        row = [word for word in above if page.places.same_row(nearest, word.box)]
        unknown += [word for word in row if not _is_labelled(page, word, {*labels.HEADER, *SUMS})]
    sums_below = [drop(last, word.box) for word in below if _is_labelled(page, word, SUMS)]
    end = min(sums_below, default=float("inf"))
    unknown += [
        word for word in below if drop(last, word.box) < end and not _is_labelled(page, word, SUMS)
    ]
    if unknown:
        shown = " ".join(word.text for word in unknown)
        raise _Unproven(f"{_quote(shown)} may belong to a line")


def _is_labelled(page: Evidence, word: Word, fields: Collection[str]) -> bool:
    """Whether this row is a sum or a value of the whole receipt, such as `Tax 1.20`."""
    row = page.row(word.box)
    return any(letter.isdigit() for one in row for letter in one.text) and any(
        labels.meanings(label.text) & set(fields) and page.places.same_row(word.box, label.box)
        for label in page.known
    )


def _amounts(line: LineItem) -> list[Box]:
    return [box for one in (line.unit_price, line.amount) if (box := _box(one))]


# --- Each value --------------------------------------------------------------------------------


def _line(line: LineItem, why: str | None, counted: bool) -> LineItem:
    changed = {}
    for name in LINE:
        value = getattr(line, name)
        if _is_understood(value):
            note = _value(name, line, why, counted)
            changed[name] = value.model_copy(update={"checks": (*value.checks, note)})
    return line.model_copy(update=changed)


def _value(name: str, line: LineItem, why: str | None, counted: bool) -> Check:
    if why:
        return _not_checked(why)
    if name == "description":
        return _pass("These are the only words in the line")
    value = getattr(line, name)
    others = [getattr(line, one) for one in ("quantity", "unit_price") if one != name]
    if isinstance(value, EmptyValue):
        if all(isinstance(one, EmptyValue) for one in others):
            return _pass("The line shows no number but its amount")
        if name == "unit_price" and (counted or _is_count(line)):
            return _pass("The line shows no other number that could be a price")
        return _not_checked("The other number in the line could be this one")
    if name == "quantity" and counted:
        return _pass("The same item costs as much more as this number is larger")
    if name == "amount":
        return _not_checked("Only the sum of the lines can prove an amount")
    return _not_checked("Nothing printed says what this number means")


def _is_count(line: LineItem) -> bool:
    """`3` beside `13.50`. A price would show its cents too."""
    quantity, amount = line.quantity, line.amount
    return (
        isinstance(quantity, PrintedValue)
        and isinstance(amount, PrintedValue)
        and re.fullmatch(r"\d+", quantity.printed) is not None
        and WITH_CENTS.fullmatch(amount.printed) is not None
    )


def _counts(lines: Sequence[LineItem]) -> bool:
    """Whether the first column can only be the quantity: an item stands there twice with other
    numbers, and its amounts differ in just that proportion. An item's number would be the same."""
    if not all(
        _is_count(line) and COUNT.fullmatch(str(getattr(line.quantity, "printed", "")))
        for line in lines
    ):
        return False
    boxes = [box for line in lines if (box := _box(line.quantity))]
    height = min(box.bottom - box.top for box in boxes)
    if not any(
        max(edges) - min(edges) < height / 2
        for edges in ([box.left for box in boxes], [box.right for box in boxes])
    ):
        return False
    seen: dict[str, tuple[Decimal, Decimal]] = {}
    proven = False
    for line in lines:
        name = " ".join(str(getattr(line.description, "value", "")).casefold().split())
        count, amount = (_number(one) for one in (line.quantity, line.amount))
        if not count or not amount:
            return False
        other = seen.setdefault(name, (count, amount))
        if other[0] * amount != count * other[1]:
            return False
        proven = proven or other[0] != count
    return proven


# --- What the receipt doesn't print ------------------------------------------------------------


def _nothing_else(page: Evidence, invoices: Sequence[Invoice]) -> list[Invoice]:
    """When every word of the page is explained, what wasn't read isn't printed either."""
    if len(invoices) > 1 and any(
        isinstance(one, PrintedValue)
        for invoice in invoices
        for one in (invoice.invoice_number, invoice.customer)
    ):
        # It could belong to another one of them.
        return list(invoices)
    read: set[int] = set()
    amounts: list[Box] = []
    currencies = {getattr(invoice.currency, "value", None) for invoice in invoices}
    for invoice in invoices:
        assert isinstance(invoice.line_items, tuple)  # noqa: S101 - its lines were proven
        for line in invoice.line_items:
            amounts += _amounts(line)
            read |= {id(word) for box in _boxes(line) for word in page.places.within(box)}
        for name in HEADER:
            value = getattr(invoice, name)
            if not (box := _box(value)):
                continue
            if any(one.result == "fail" for one in value.checks) or (
                name in ("supplier", "customer") and any(map(str.isdigit, value.printed or ""))
            ):
                return list(invoices)
            words = page.places.within(box)
            # A name copied from two places may have taken the customer's with it.
            if name in ("supplier", "customer") and page.is_apart(words):
                return list(invoices)
            read |= {id(word) for word in words}
            if name in SUMS:
                amounts.append(box)
            for label in page.known:
                beside = page.places.same_row(box, label.box) and label.box.left < box.left
                if beside and labels.fit(name, label.text) == "yes":
                    read |= {id(word) for word in page.places.within(label.box)}
    if any(
        id(word) not in read and not any(_is_mark(word, one, amounts) for one in currencies)
        for word in page.places.words
    ):
        return list(invoices)
    return [_without_the_rest(invoice) for invoice in invoices]


def _without_the_rest(invoice: Invoice) -> Invoice:
    changed = {}
    for name in ("invoice_number", "customer"):
        value = getattr(invoice, name)
        if not isinstance(value, EmptyValue) or value.reason != "not_printed":
            continue
        # The only name on the receipt is its shop's when it stands at the top.
        if name == "customer" and not _is_on_top(invoice):
            continue
        note = _pass("Everything the page prints is something else")
        changed[name] = value.model_copy(update={"checks": (*value.checks, note)})
    return invoice.model_copy(update=changed)


def _is_on_top(invoice: Invoice) -> bool:
    supplier = _box(invoice.supplier)
    values = [getattr(invoice, name) for name in HEADER if name != "supplier"]
    others = [box for value in values if (box := _box(value))]
    return supplier is not None and all(supplier.bottom <= box.top for box in others)


# --- Small parts -------------------------------------------------------------------------------


def _is_mark(word: Word, currency: str | None, amounts: Sequence[Box]) -> bool:
    """A sign that needs no reading. `CAD` is also a word, so letters must be the currency and
    stand beside an amount."""
    if not is_sign(word.text):
        return False
    if not any(map(str.isalpha, word.text)):
        return True
    near = WORD_GAP * (word.box.bottom - word.box.top)
    if not any(gap(word.box, box) <= near for box in amounts if _is_level(word.box, box)):
        return False
    try:
        return values.currency(word.text) == currency
    except values.Unclear:
        return False


def _is_level(one: Box, other: Box) -> bool:
    return one.top < other.bottom and other.top < one.bottom


def _is_understood(value: Any) -> bool:
    return isinstance(value, PrintedValue) or (
        isinstance(value, EmptyValue) and value.reason == "not_printed"
    )


def _boxes(line: LineItem) -> list[Box]:
    return [box for name in LINE if (box := _box(getattr(line, name)))]


def _box(value: Any) -> Box | None:
    place = getattr(value, "place", None)
    return place.box if isinstance(place, PagePlace) else None


def _number(value: Any) -> Decimal | None:
    return value.value if isinstance(value, PrintedValue) else None


def _quote(text: str) -> str:
    text = " ".join(text.split())
    return f'"{text if len(text) <= 60 else f"{text[:59]}…"}"'


def _pass(detail: str) -> Check:
    return Check(name=NAME, result="pass", confirms=True, detail=detail)


def _not_checked(detail: str) -> Check:
    return Check(name=NAME, result="not_checked", confirms=True, detail=detail)
