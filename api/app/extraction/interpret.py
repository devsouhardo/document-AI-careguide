"""Turns what the AI copied from one page into the agreed format.

The AI's word is not enough. A number that isn't in the page's own text is not accepted, and on a
scan, where that text is only OCR's reading, both readings are compared.
"""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from typing import Any

from app.checks import coverage, layout, readings, suppliers
from app.checks.evidence import Evidence, Found
from app.checks.sums import Sum
from app.extraction import values
from app.extraction.places import Places, around, nearest, overlap, under
from app.extraction.reply import Cell, Line, PageInvoice, PageReply
from app.files.page import Word
from app.schema.result import (
    LINE,
    Box,
    Check,
    EmptyValue,
    Invoice,
    LineItem,
    PagePlace,
    PrintedValue,
)

HEADER = tuple(name for name in PageInvoice.model_fields if name not in ("columns", "lines"))

type Field = PrintedValue[Any] | EmptyValue


def interpret(reply: PageReply, words: Sequence[Word], page: int) -> tuple[Invoice, ...]:
    return tuple(one.invoice for one in read_page(reply, words, page))


@dataclass(frozen=True)
class OnPage:
    """One invoice as this page shows it."""

    invoice: Invoice
    # Charges and discounts that its total may include.
    extras: tuple[Sum, ...]
    # Whether every row with an amount is accounted for.
    rows: Check
    # Whether the page shows the supplier's name exactly as it was read.
    repeats_supplier: bool = False


def read_page(reply: PageReply, words: Sequence[Word], page: int) -> tuple[OnPage, ...]:
    places = Places(words)
    shared = len(reply.invoices) > 1
    named = {
        name
        for invoice in reply.invoices
        for name in HEADER
        if getattr(invoice, name).printed is not None
    }
    readers = [_Reader(invoice, places, page, shared, named) for invoice in reply.invoices]
    invoices = coverage.apart([reader.invoice() for reader in readers])
    extras = [reader.extras() for reader in readers]
    invoices = layout.check(places, invoices, extras)
    invoices = [
        suppliers.by_place(reader.evidence, one)
        for one, reader in zip(invoices, readers, strict=True)
    ]
    checks = coverage.rows(places, invoices, page)
    return tuple(
        OnPage(invoice, more, check, reader.repeats_supplier)
        for invoice, more, check, reader in zip(invoices, extras, checks, readers, strict=True)
    )


class _Reader:
    def __init__(
        self,
        copied: PageInvoice,
        places: Places,
        page: int,
        shared: bool,
        # What any invoice on the page has.
        named: Collection[str],
    ) -> None:
        self.copied, self.places, self.page, self.named = copied, places, page, named
        self.is_scan = any(word.confidence is not None for word in places.words)
        sums: list[Cell] = [copied.subtotal, copied.tax, copied.total]
        sums += [line.amount for line in copied.lines]
        others = [cell for line in copied.lines for cell in (line.quantity, line.unit_price)]
        # A number that isn't on the page says nothing about how the page writes its numbers.
        shown = [
            [cell.printed for cell in cells if cell.printed and places.find(cell.printed)]
            for cells in (sums, others)
        ]
        texts = [word.text for word in places.words]
        self.mark = values.decimal_mark(chain(*shown))
        self.money_mark = self.mark or values.money_mark(chain(*shown), texts)
        self.date_order = values.date_order(text.strip(",;()") for text in texts)
        self.area = self._area() if shared else None
        self.evidence = Evidence(places, self.area)
        self.repeats_supplier = False

    def _area(self) -> Box | None:
        """The part of the page this invoice takes up, from the texts that appear only once."""
        copied = self.copied
        cells: list[Cell] = [getattr(copied, name) for name in HEADER]
        for line in copied.lines:
            cells += [line.description, line.amount]
        found = [self.places.find(cell.printed) for cell in cells if cell.printed]
        once = [boxes[0] for boxes in found if len(boxes) == 1]
        return around(once) if once else None

    def _find(self, text: str | None) -> list[Box]:
        """Every place that shows this text, only within this invoice when the page has several."""
        options = self.places.find(text) if text else []
        inside = [box for box in options if self.area and overlap(self.area, box)]
        return inside or options

    def invoice(self) -> Invoice:
        lines = self._lines()
        fields: dict[str, Any] = {
            "invoice_number": self._header("invoice_number", values.words),
            "invoice_date": self._header("invoice_date", self._day),
            "supplier": self._header("supplier", values.words),
            "customer": self._header("customer", values.words),
            "currency": self._header("currency", values.currency),
            "subtotal": self._header("subtotal", self._amount),
            "tax": self._header("tax", self._amount),
            "total": self._header("total", self._amount),
            "line_items": lines or self._empty("not_printed", None),
        }
        return Invoice.model_validate(fields)

    def extras(self) -> tuple[Sum, ...]:
        lines = [box for line in self.copied.lines for box in self._find(line.description.printed)]
        return self.evidence.extras(self._amount, self.copied.tax.printed, lines)

    def _amount(self, text: str) -> Any:
        return values.amount(text, self.money_mark)

    def _quantity(self, text: str) -> Any:
        return values.quantity(text, self.mark)

    def _day(self, text: str) -> Any:
        return values.day(text, self.date_order)

    def _header(self, name: str, convert: Callable[[str], Any]) -> Field:
        cell = getattr(self.copied, name)
        options = self._find(cell.printed)
        labels = self._find(cell.label)
        # Without a label, the first place that shows it, which for a name is the heading.
        usual = nearest(labels, options) or (options[0] if options else None)
        if cell.printed is None:
            reason = cell.why_empty or "unreadable"
            if reason != "not_printed":
                return self._empty(reason, cell.label)
            seen = self.evidence.absent(name, convert, name in self.named)
            return self._empty(reason, cell.label, seen)
        found = self.evidence.header(name, cell.printed, options, usual, cell.label, convert)
        if self.is_scan and name in readings.UNPROVEN:
            words = self.places.within(found.box) if found.box else []
            found = replace(found, checks=readings.proven(found.checks, words))
        if name == "supplier" and (box := found.box):
            exact = suppliers.check(self.evidence, cell.printed, box)
            found = replace(found, checks=(*found.checks, exact))
            self.repeats_supplier = suppliers.repeats(self.evidence, cell.printed, box)
        return self._field(cell.printed, found, convert, bool(options), labels)

    def _lines(self) -> tuple[LineItem, ...]:
        columns = self.copied.columns
        headings = {name: self._find(getattr(columns, name)) for name in type(columns).model_fields}
        items = []
        below = 0.0
        for line in self.copied.lines:
            row = self._row(line, below)
            below = row.bottom if row else below
            found: dict[str, Field] = {}
            used = [text for name in LINE if (text := getattr(line, name).printed)]
            for name in LINE:
                cell, label = getattr(line, name), getattr(columns, name)
                if cell.printed is None:
                    reason = cell.why_empty or "unreadable"
                    seen = (
                        (self.evidence.absent_cell(name, row, used),)
                        if reason == "not_printed"
                        else ()
                    )
                    found[name] = self._empty(reason, label, *seen)
                    continue
                if name == "description":
                    options = beside = [row] if row else []
                else:
                    options = self._find(cell.printed)
                    beside = [box for box in options if row and self.places.same_row(row, box)]
                usual = under(headings[name], beside) or self._by_order(name, beside)
                place = self.evidence.cell(name, cell.printed, beside, usual)
                place = replace(place, label=place.label or label)
                convert = {"description": values.words, "quantity": self._quantity}.get(
                    name, self._amount
                )
                near = row if name != "description" else None
                found[name] = self._field(
                    cell.printed, place, convert, bool(options), headings[name], near
                )
            items.append(LineItem.model_validate(found))
        return tuple(items)

    def _row(self, line: Line, below: float) -> Box | None:
        """Lines come in printed order, so a repeated description is the next one down."""
        text = line.description.printed
        options = self._find(text)
        further = [box for box in options if box.top >= below]
        return min(further, key=lambda box: box.top) if further else None

    @staticmethod
    def _by_order(name: str, beside: Sequence[Box]) -> Box | None:
        """Without headings, the amount is the last number in a row and the others come before."""
        if not beside:
            return None
        return (max if name == "amount" else min)(beside, key=lambda box: box.left)

    def _field(
        self,
        printed: str,
        found: Found,
        convert: Callable[[str], Any],
        on_page: bool,
        labels: Sequence[Box],
        row: Box | None = None,
    ) -> Field:
        box, label, checks = found.box, found.label, found.checks
        is_number = convert in (self._amount, self._quantity)
        if self.is_scan:
            compared, box = self._compare(printed, box, labels, row)
            checks = (*compared, *checks)
        elif is_number and not on_page:
            # The page's own text is exact, so this was calculated or made up. Say so, and drop it.
            shown = values.words(printed)[:40]
            return self._empty(
                "not_printed",
                None,
                Check(
                    name="on_page",
                    result="fail",
                    confirms=False,
                    detail=f"The AI gave {shown}, which isn't printed on this page",
                ),
            )
        elif box is None:
            checks = (
                Check(
                    name="position",
                    result="fail",
                    confirms=False,
                    detail="This text wasn't found where it should be on the page",
                ),
            )
        place = PagePlace(page=self.page, box=box)
        try:
            value = convert(printed)
        except values.Unclear:
            return EmptyValue(
                reason="unclear", printed=printed, label=label, place=place, checks=checks
            )
        return PrintedValue[Any](
            printed=printed, value=value, label=label, place=place, checks=checks
        )

    def _compare(
        self, printed: str, box: Box | None, labels: Sequence[Box], row: Box | None
    ) -> tuple[tuple[Check, ...], Box | None]:
        """Hold the AI's reading against OCR's at the same spot. The AI's is kept, and flagged when
        they differ, because either may be the wrong one."""
        if box:
            return (readings.agree(printed, self.places.within(box)),), box
        other = self.places.similar(printed, labels, row)
        seen, place = other or (None, None)
        return (readings.differ(printed, seen),), place

    @staticmethod
    def _empty(reason: Any, label: str | None, *checks: Check) -> EmptyValue:
        return EmptyValue(reason=reason, printed=None, label=label, place=None, checks=checks)
