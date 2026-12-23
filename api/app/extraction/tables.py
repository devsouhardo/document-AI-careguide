"""Turns the grids of a spreadsheet into invoices, using the headings. See docs/files.md."""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.checks import evidence, labels, required, sums
from app.checks.sums import Sum
from app.extraction import values
from app.files.sheets import Cell, Sheet
from app.schema.result import (
    HEADER,
    CellPlace,
    Check,
    DocumentResult,
    EmptyValue,
    Invoice,
    LineItem,
    PrintedValue,
)

type Field = PrintedValue[Any] | EmptyValue
AMOUNTS = (*labels.SUMS, "quantity", "unit_price", "amount")
TOTALS = re.compile(r"(?:grand |sub ?|sheet |overall )?totals?|sum")
# A heading row is near the top, below a title or an address at most.
HEADINGS_WITHIN = 60
EMPTY = "This sheet is empty"
REPEATED = "The headings are repeated"
TOTALS_ROW = "The row holds totals, not an item"
NO_HEADING = "Nothing is under a known heading"
NO_AMOUNT = "The row has no amount or number"
# Leaving these out loses no invoice and no line. Any other reason may.
HARMLESS = frozenset({EMPTY, REPEATED, TOTALS_ROW, NO_HEADING, NO_AMOUNT})


class Skipped(BaseModel):
    """A row that was not used, and why."""

    model_config = ConfigDict(frozen=True)

    row: int
    why: str


class SheetReport(BaseModel):
    """What became of one sheet, so that nothing is left out silently."""

    model_config = ConfigDict(frozen=True)

    name: str | None
    state: Literal["used", "hidden", "skipped"]
    why: str | None = None
    rows_used: int = 0
    rows_skipped: tuple[Skipped, ...] = ()


@dataclass
class Table:
    sheet: Sheet
    heading: int
    # The column of each field, and every column with a heading nobody recognised.
    columns: dict[str, int]
    unknown: dict[int, str]
    # Two columns that claim the same field. Nobody can say which one counts.
    doubtful: set[str]
    headings: dict[int, str]

    @property
    def has_lines(self) -> bool:
        return any(name in self.columns for name in ("description", "quantity", "unit_price"))

    @property
    def needs_help(self) -> bool:
        """Whether an important column is missing while a heading is unclear."""
        wanted = ("description", "amount") if self.has_lines else ("invoice_number", "total")
        return bool(self.unknown) and any(name not in self.columns for name in wanted)


@dataclass
class _Draft:
    header: dict[str, Field] = field(default_factory=dict)
    lines: list[dict[str, Field]] = field(default_factory=list)
    # A heading nobody recognised, so a value that seems to be missing may be there.
    unknown: str | None = None
    extras: list[Sum] = field(default_factory=list)


def find_table(sheet: Sheet, helped: Mapping[int, str] | None = None) -> Table | None:
    """The row whose cells look most like headings. `helped` names columns the AI recognised."""
    best: tuple[int, int, dict[int, str]] | None = None
    for row in [row for row in sheet.rows if row not in sheet.hidden_rows][:HEADINGS_WITHIN]:
        texts = _headings(sheet, row)
        own = [cell for cell in sheet.row(row) if cell.text]
        if len(texts) < 2 or any(cell.value is not None for cell in own):
            continue
        known = sum(bool(labels.meanings(text)) for text in texts.values())
        # A label beside its value also has a known half. Real headings are nearly all known.
        score = 2 * known - sum(not labels.is_known(text) for text in texts.values())
        if known >= 2 and (best is None or score > best[0]):
            best = (score, row, texts)
    if best is None:
        # Nothing is recognised. Rows of words above rows with numbers may still be headings.
        row_ = _guess(sheet)
        if row_ is None:
            return None
        best = (0, row_, _headings(sheet, row_))
    _, row, texts = best
    columns, doubtful = _assign({column: labels.meanings(text) for column, text in texts.items()})
    unknown = {column: text for column, text in texts.items() if not labels.is_known(text)}
    for column, name in (helped or {}).items():
        if column in unknown and name not in columns:
            columns[name] = column
    return Table(sheet, row, columns, unknown, doubtful, texts)


def _headings(sheet: Sheet, row: int) -> dict[int, str]:
    """The heading of each column. A merged cell above or beside counts for all it covers."""
    found = {}
    across = {column for number, column in sheet.merged if number == row}
    for column in sorted({cell.column for cell in sheet.row(row)} | across):
        cell = sheet.at(row, column)
        # A title merged over several columns isn't the heading of each of them.
        if cell and cell.text and (cell.column == column):
            found[column] = " ".join(cell.text.split())
    return found


def _guess(sheet: Sheet) -> int | None:
    rows = [row for row in sheet.rows if row not in sheet.hidden_rows][:HEADINGS_WITHIN]
    for row, below in pairwise(rows):
        words = [cell for cell in sheet.row(row) if cell.text and not _looks_like_number(cell)]
        numbers = [cell for cell in sheet.row(below) if _looks_like_number(cell)]
        if len(words) >= 3 and len(words) == len(sheet.row(row)) and numbers:
            return row
    return None


def _looks_like_number(cell: Cell) -> bool:
    return isinstance(cell.value, Decimal) or bool(re.fullmatch(r"[\W\d]*\d[\W\d]*", cell.text))


def _assign(meant: Mapping[int, set[str]]) -> tuple[dict[str, int], set[str]]:
    """Give each field its column. `Total` beside a quantity is the line's."""
    everything = set().union(*meant.values()) if meant else set()
    has_lines = bool(everything & {"description", "quantity", "unit_price"})
    columns: dict[str, int] = {}
    doubtful: set[str] = set()

    def take(name: str, column: int) -> None:
        if name in columns:
            doubtful.add(name)
        columns.setdefault(name, column)

    amounts = [column for column, names in meant.items() if names & {"amount", *labels.SUMS}]
    if has_lines and amounts:
        only = [column for column in amounts if meant[column] == {"amount"}]
        line = next(iter(only), None) or next((c for c in amounts if "amount" in meant[c]), None)
        if line:
            columns["amount"] = line
            amounts.remove(line)
    for column in amounts:
        names = meant[column] & set(labels.SUMS) or ({"amount"} if has_lines else {"total"})
        take(next(iter(sorted(names))), column)
    for column, names in meant.items():
        for name in names - {"amount", *labels.SUMS}:
            take(name, column)
    return columns, doubtful


def read(
    sheets: Sequence[Sheet], helped: Mapping[str | None, Mapping[int, str]]
) -> tuple[DocumentResult, list[SheetReport]]:
    """Every invoice in the workbook, and what became of each sheet."""
    drafts: list[_Draft] = []
    reports: dict[int, SheetReport] = {}
    tables: list[tuple[int, Table]] = []
    for position, sheet in enumerate(sheets):
        if sheet.hidden:
            reports[position] = SheetReport(
                name=sheet.name, state="hidden", why="This sheet is hidden, so it was not read"
            )
        elif not sheet.cells:
            reports[position] = _skip(sheet, EMPTY)
        elif table := find_table(sheet, helped.get(sheet.name)):
            tables.append((position, table))
        else:
            reports[position] = _Reader(sheet, None, drafts).form_only()
    # Lines may name an invoice on a later sheet, so read the invoices first.
    for position, table in sorted(tables, key=lambda one: one[1].has_lines):
        reports[position] = _Reader(table.sheet, table, drafts).read()
    result = DocumentResult(schema_version=1, invoices=tuple(map(_invoice, drafts)))
    return result, [reports[position] for position in sorted(reports)]


def _skip(sheet: Sheet, why: str) -> SheetReport:
    return SheetReport(name=sheet.name, state="skipped", why=why)


class _Reader:
    """Reads one sheet into the drafts it shares with the others."""

    def __init__(self, sheet: Sheet, table: Table | None, drafts: list[_Draft]) -> None:
        self.sheet, self.table, self.drafts = sheet, table, drafts
        self.used = 0
        self.skipped: list[Skipped] = []
        texts = [cell.text for cell in sheet.cells.values() if cell.value is None]
        self.mark = values.decimal_mark(texts)
        self.order = values.date_order(texts)

    def _report(self) -> SheetReport:
        return SheetReport(
            name=self.sheet.name,
            state="used" if self.used else "skipped",
            why=None if self.used else "No invoice was found on this sheet",
            rows_used=self.used,
            rows_skipped=tuple(sorted(self.skipped, key=lambda one: one.row)),
        )

    def form_only(self) -> SheetReport:
        """A sheet without a table can still be an invoice, written as labels and values."""
        header = self._form(self.sheet.rows)
        if "total" in header and len(header) > 1:
            self.drafts.append(_Draft(header, extras=self._form_extras(self.sheet.rows)))
            self.used = len({_row(value) for value in header.values()})
        return self._report()

    def read(self) -> SheetReport:
        table = self.table
        assert table  # noqa: S101 - only called with one
        body, totals = self._rows(table)
        if not table.has_lines:
            if not {"total", "invoice_number"} & table.columns.keys():
                return _skip(self.sheet, "This sheet has no invoice number or total")
            mine = [self._draft(row) for row in body]
            self.drafts += mine
            self.used += len(mine)
            for name in labels.SUMS:
                self._check_totals(totals, name, [draft.header for draft in mine])
        elif "invoice_number" in table.columns:
            self._lines_by_number(body)
            # `lines` holds what this sheet added, wherever it was put.
            self._check_totals(totals, "amount", self.lines)
        else:
            header = self._form([row for row in self.sheet.rows if row not in body])
            lines = [self._line(row) for row in body]
            if not lines and "total" not in header:
                return self._report()
            draft = _Draft(
                self._draft(body[0]).header | header if body else header,
                lines,
                self._unknown(),
                self._form_extras([row for row in self.sheet.rows if row not in body]),
            )
            self.drafts.append(draft)
            self.used += len(lines)
        return self._report()

    def _rows(self, table: Table) -> tuple[list[int], list[int]]:
        """The rows below the headings that hold data, and those that add the others up."""
        body, totals = [], []
        headings = {text.casefold() for text in table.headings.values()}
        for row in self.sheet.rows:
            if row <= table.heading:
                continue
            cells = [cell for cell in self.sheet.row(row) if cell.text or cell.problem]
            if row in self.sheet.hidden_rows:
                self.skipped.append(Skipped(row=row, why="The row is hidden"))
            elif cells and {cell.text.casefold() for cell in cells} <= headings:
                self.skipped.append(Skipped(row=row, why=REPEATED))
            elif self._adds_up(table, cells):
                totals.append(row)
                self.skipped.append(Skipped(row=row, why=TOTALS_ROW))
            elif not any(cell.column in table.columns.values() for cell in cells):
                self.skipped.append(Skipped(row=row, why=NO_HEADING))
            elif not self._has_amount(table, row):
                self.skipped.append(Skipped(row=row, why=NO_AMOUNT))
            else:
                body.append(row)
        return body, totals

    def _adds_up(self, table: Table, cells: Sequence[Cell]) -> bool:
        """A row for totals has such a label, and no other words."""
        words = [cell for cell in cells if cell.value is None and not _looks_like_number(cell)]
        number = table.columns.get("invoice_number")
        if not words or any(cell.column == number and _has_digit(cell) for cell in cells):
            return False
        return all(
            TOTALS.fullmatch(labels.tidy(cell.text))
            or labels.meanings(cell.text) & set(labels.SUMS)
            or (table.has_lines and labels.fit("total", cell.text) == "no")
            for cell in words
        )

    def _has_amount(self, table: Table, row: int) -> bool:
        wanted = [table.columns.get(name) for name in (*AMOUNTS, "invoice_number")]
        found = [self.sheet.at(row, column) for column in wanted if column]
        return any(cell and (cell.problem or cell.text) for cell in found)

    # --- One row -------------------------------------------------------------------------------

    def _draft(self, row: int) -> _Draft:
        assert self.table  # noqa: S101 - rows come from a table
        names = (*labels.HEADER, *labels.SUMS)
        header = {name: self._cell(name, row) for name in names if name in self.table.columns}
        if "currency" not in header and (currency := self._currency(row)):
            header["currency"] = currency
        return _Draft(header, unknown=self._unknown(), extras=self._extras(row))

    def _line(self, row: int) -> dict[str, Field]:
        assert self.table  # noqa: S101 - rows come from a table
        return {
            name: self._cell(name, row)
            if name in self.table.columns
            else _absent(_no_column(self._unknown()))
            for name in labels.LINE
        }

    def _unknown(self) -> str | None:
        assert self.table  # noqa: S101 - rows come from a table
        used = self.table.columns.values()
        return next((text for at, text in self.table.unknown.items() if at not in used), None)

    def _cell(self, name: str, row: int) -> Field:
        assert self.table  # noqa: S101 - rows come from a table
        column = self.table.columns[name]
        heading = self.table.headings.get(column)
        cell = self.sheet.at(row, column)
        if cell is None:
            place = self._place(Cell(row, column, ""))
            return EmptyValue(
                reason="not_printed",
                printed=None,
                label=heading,
                place=place,
                checks=(_absence("pass", "The cell is empty"),),
            )
        found = self._value(name, cell, heading)
        if name in self.table.doubtful and isinstance(found, PrintedValue):
            return EmptyValue(
                reason="unclear",
                printed=found.printed,
                label=heading,
                place=found.place,
                checks=(_fault("heading", "Two columns have a heading for this value"),),
            )
        return found

    def _value(self, name: str, cell: Cell, label: str | None) -> Field:
        place = self._place(cell)
        if cell.problem:
            fault = _fault("cell", cell.problem)
            return EmptyValue(
                reason="unreadable", printed=None, label=label, place=place, checks=(fault,)
            )
        try:
            value = self._convert(name, cell)
        except values.Unclear:
            return EmptyValue(
                reason="unclear", printed=cell.text, label=label, place=place, checks=()
            )
        return PrintedValue[Any](
            printed=cell.text,
            value=value,
            label=label,
            place=place,
            checks=(evidence.heading(name, label),),
        )

    def _convert(self, name: str, cell: Cell) -> Any:
        if name in AMOUNTS:
            if isinstance(cell.value, date):
                raise values.Unclear
            return cell.value if cell.value is not None else values.amount(cell.text, self.mark)
        if name == "invoice_date":
            if isinstance(cell.value, Decimal):
                raise values.Unclear
            return cell.value if cell.value is not None else values.day(cell.text, self.order)
        return values.currency(cell.text) if name == "currency" else values.words(cell.text)

    def _currency(self, row: int) -> Field | None:
        """Without a column of its own, the currency may be in a heading or a number's format."""
        assert self.table  # noqa: S101 - rows come from a table
        for name in ("total", "subtotal", "amount"):
            column = self.table.columns.get(name)
            if column is None:
                continue
            heading, cell = self.sheet.at(self.table.heading, column), self.sheet.at(row, column)
            in_heading = heading and re.search(r"\b[A-Z]{3}\b|[$€£¥₹]", heading.text)
            for shown, where in (
                (in_heading and in_heading[0], heading),
                (cell and cell.sign, cell),
            ):
                if shown and where and (shown in values.CODES or len(shown) < 3):
                    return self._value(
                        "currency", Cell(where.row, where.column, shown), "Currency"
                    ).model_copy(update={"label": None})
        return None

    def _place(self, cell: Cell) -> CellPlace:
        return CellPlace(sheet=self.sheet.name, cell=cell.name)

    # --- Lines that name their invoice ---------------------------------------------------------

    def _lines_by_number(self, body: Sequence[int]) -> None:
        earlier = list(self.drafts)
        here: dict[str, _Draft] = {}
        self.lines: list[dict[str, Field]] = []
        last: str | None = None
        for row in body:
            draft = self._draft(row)
            number = _key(draft.header.get("invoice_number"))
            # The number is often written only on an invoice's first line.
            number = number or last
            if number is None:
                self.skipped.append(Skipped(row=row, why="The row names no invoice"))
                continue
            last = number
            known = [one for one in earlier if _key(one.header.get("invoice_number")) == number]
            if len(known) > 1:
                self.skipped.append(
                    Skipped(row=row, why="Several invoices have this number, so it fits none")
                )
                continue
            if known:
                target = known[0]
            else:
                target = here.get(number) or draft
                if number not in here:
                    here[number] = target
                    self.drafts.append(target)
                _compare(target.header, draft.header)
            line = self._line(row)
            target.lines.append(line)
            self.lines.append(line)
            self.used += 1

    # --- Labels beside values ------------------------------------------------------------------

    def _form(self, rows: Iterable[int]) -> dict[str, Field]:
        """Values that stand to the right of their label, or right below it."""
        found: dict[str, Field] = {}
        for row in rows:
            if row in self.sheet.hidden_rows or (self.table and row == self.table.heading):
                continue
            for cell in self.sheet.row(row):
                names = labels.meanings(cell.text) & {*labels.HEADER, *labels.SUMS}
                if not names or cell.value is not None:
                    continue
                beside = self._beside(cell)
                for name in sorted(names):
                    if beside is None:
                        continue
                    value = self._value(name, beside, cell.text)
                    before = found.get(name)
                    if before is None:
                        found[name] = value
                    elif getattr(before, "value", None) != getattr(value, "value", None):
                        found[name] = _with(
                            before, _fault("one_value", f"The sheet also shows {beside.text}")
                        )
        return found

    def _extras(self, row: int) -> list[Sum]:
        """Charges and discounts in columns of their own."""
        assert self.table  # noqa: S101 - rows come from a table
        cells = {at: self.sheet.at(row, at) for at in self.table.headings}
        return [
            Sum(kind, value)
            for at, cell in cells.items()
            if cell
            and (kind := labels.extra_kind(self.table.headings[at]))
            and (value := self._number(cell)) is not None
        ]

    def _form_extras(self, rows: Iterable[int]) -> list[Sum]:
        """Charges and discounts beside their label."""
        return [
            Sum(kind, value)
            for row in rows
            if row not in self.sheet.hidden_rows and not (self.table and row == self.table.heading)
            for cell in self.sheet.row(row)
            if (kind := labels.extra_kind(cell.text))
            and (beside := self._beside(cell))
            and (value := self._number(beside)) is not None
        ]

    def _number(self, cell: Cell) -> Decimal | None:
        try:
            number: Decimal = self._convert("total", cell)
        except values.Unclear:
            return None
        return number

    def _beside(self, label: Cell) -> Cell | None:
        right = [cell for cell in self.sheet.row(label.row) if cell.column > label.column]
        if right:
            # Another label next to it means that the value is below.
            return right[0] if not labels.is_known(right[0].text) else None
        below = self.sheet.at(label.row + 1, label.column)
        return below if below and not labels.is_known(below.text) else None

    # --- Rows of totals ------------------------------------------------------------------------

    def _check_totals(
        self, totals: Sequence[int], name: str, holders: Sequence[dict[str, Field]]
    ) -> None:
        """Compare the sheet's own totals with what was read. It says nothing when a value is
        missing, because then the rows can't be added up."""
        column = self.table.columns.get(name) if self.table else None
        if column is None or not holders:
            return
        # The last row with a number, because subtotals of a part come before the total of all.
        shown = [self.sheet.at(row, column) for row in totals]
        cell = next((cell for cell in reversed(shown) if cell and cell.text), None)
        stated = self._value(name, cell, None) if cell else None
        if not isinstance(stated, PrintedValue):
            return
        numbers: list[Decimal] = [
            value.value for one in holders if isinstance(value := one.get(name), PrintedValue)
        ]
        if len(numbers) < len(holders):
            check = Check(
                name="totals_row",
                result="not_checked",
                confirms=True,
                detail="A row has no amount, so the rows can't be added up",
            )
        elif (added := sum(numbers, Decimal(0))) == stated.value:
            check = Check(name="totals_row", result="pass", confirms=True, detail=None)
        else:
            check = _fault(
                "totals_row",
                f"The rows add up to {added}, but the last row says {stated.printed}",
            )
        for holder in holders:
            if name in holder:
                holder[name] = _with(holder[name], check)


# --- Small parts -------------------------------------------------------------------------------


def _row(value: Field) -> int:
    assert isinstance(value.place, CellPlace)  # noqa: S101 - only cells are read here
    return int(re.sub(r"\D", "", value.place.cell))


def _has_digit(cell: Cell) -> bool:
    return any(letter.isdigit() for letter in cell.text)


def _fault(name: str, detail: str) -> Check:
    return Check(name=name, result="fail", confirms=False, detail=detail)


def _with(value: Field, check: Check) -> Field:
    return value.model_copy(update={"checks": (*value.checks, check)})


def _absent(*checks: Check) -> EmptyValue:
    return EmptyValue(reason="not_printed", printed=None, label=None, place=None, checks=checks)


def _absence(result: Literal["pass", "not_checked"], detail: str) -> Check:
    return Check(name="label_absent", result=result, confirms=True, detail=detail)


def _no_column(unknown: str | None) -> Check:
    if unknown:
        return _absence("not_checked", f'"{unknown[:60]}" isn\'t a heading we know')
    return _absence("pass", "The sheet has no column for it")


def _missing(name: str, unknown: str | None) -> EmptyValue:
    if name in evidence.ALWAYS_LABELLED:
        return _absent(_no_column(unknown))
    return _absent(_absence("not_checked", "It could be written without a heading"))


def _key(number: Field | None) -> str | None:
    value = getattr(number, "value", None)
    return re.sub(r"\s", "", str(value)).casefold() if value else None


def _compare(header: dict[str, Field], again: Mapping[str, Field]) -> None:
    """Every line repeats its invoice's values. One that differs makes the value doubtful."""
    for name, value in header.items():
        other = again.get(name)
        if not isinstance(value, PrintedValue) or not isinstance(other, PrintedValue):
            continue
        if other.value != value.value and not any(c.name == "every_row" for c in value.checks):
            header[name] = _with(
                value, _fault("every_row", f"Another row of this invoice says {other.printed}")
            )


def _invoice(draft: _Draft) -> Invoice:
    names = list(HEADER)
    make: Callable[[str], Field] = lambda name: (  # noqa: E731
        draft.header.get(name) or _missing(name, draft.unknown)
    )
    lines = tuple(LineItem.model_validate(line) for line in draft.lines)
    invoice = Invoice.model_validate(
        {name: make(name) for name in names} | {"line_items": lines or _absent()}
    )
    return sums.check(required.check(invoice, "invoice"), draft.extras)
