"""Turns what the AI copied from one page into the agreed format.

The AI's word is not enough: a number that isn't in the page's own text is not accepted.
"""

from collections.abc import Callable, Sequence
from typing import Any

from app.extraction import values
from app.extraction.places import Places, around, nearest, overlap, same_row, under
from app.extraction.reply import Cell, Line, PageInvoice, PageReply
from app.files.page import Word
from app.schema.result import (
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
    places = Places(words)
    shared = len(reply.invoices) > 1
    return tuple(_Reader(invoice, places, page, shared).invoice() for invoice in reply.invoices)


class _Reader:
    def __init__(self, copied: PageInvoice, places: Places, page: int, shared: bool) -> None:
        self.copied, self.places, self.page = copied, places, page
        numbers: list[Cell] = [copied.subtotal, copied.tax, copied.total]
        for line in copied.lines:
            numbers += [line.quantity, line.unit_price, line.amount]
        self.mark = values.decimal_mark(cell.printed for cell in numbers if cell.printed)
        self.area = self._area() if shared else None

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
            "invoice_date": self._header("invoice_date", values.day),
            "supplier": self._header("supplier", values.words),
            "customer": self._header("customer", values.words),
            "currency": self._header("currency", values.currency),
            "subtotal": self._header("subtotal", self._amount),
            "tax": self._header("tax", self._amount),
            "total": self._header("total", self._amount),
            "line_items": lines or self._empty("not_printed", None),
        }
        return Invoice.model_validate(fields)

    def _amount(self, text: str) -> Any:
        return values.amount(text, self.mark)

    def _header(self, name: str, convert: Callable[[str], Any]) -> Field:
        cell = getattr(self.copied, name)
        options = self._find(cell.printed)
        labels = self._find(cell.label)
        # Without a label, the first place that shows it, which for a name is the heading.
        box = nearest(labels, options) or (options[0] if options else None)
        return self._field(cell, cell.label, convert, box, bool(options))

    def _lines(self) -> tuple[LineItem, ...]:
        columns = self.copied.columns
        headings = {name: self._find(getattr(columns, name)) for name in type(columns).model_fields}
        items = []
        below = 0.0
        for line in self.copied.lines:
            row = self._row(line, below)
            below = row.bottom if row else below
            found: dict[str, Field] = {
                "description": self._field(
                    line.description,
                    columns.description,
                    values.words,
                    row,
                    row is not None,
                )
            }
            for name in ("quantity", "unit_price", "amount"):
                cell = getattr(line, name)
                options = self._find(cell.printed)
                beside = [box for box in options if row and same_row(row, box)]
                box = under(headings[name], beside) or self._by_order(name, beside)
                label = getattr(columns, name)
                found[name] = self._field(cell, label, self._amount, box, bool(options))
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
        cell: Cell,
        label: str | None,
        convert: Callable[[str], Any],
        box: Box | None,
        on_page: bool,
    ) -> Field:
        if cell.printed is None:
            return self._empty(cell.why_empty or "unreadable", label)
        is_number = convert == self._amount
        if is_number and not on_page:
            # The page's own text is exact, so this was calculated or made up. Say so, and drop it.
            shown = values.words(cell.printed)[:40]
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
        place = PagePlace(page=self.page, box=box)
        try:
            value = convert(cell.printed)
        except values.Unclear:
            return EmptyValue(
                reason="unclear", printed=cell.printed, label=label, place=place, checks=()
            )
        return PrintedValue[Any](
            printed=cell.printed, value=value, label=label, place=place, checks=()
        )

    @staticmethod
    def _empty(reason: Any, label: str | None, *checks: Check) -> EmptyValue:
        return EmptyValue(reason=reason, printed=None, label=label, place=None, checks=checks)
