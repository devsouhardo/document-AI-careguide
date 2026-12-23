"""Opens XLSX, XLS and CSV files as plain grids of cells. It doesn't decide what they mean."""

import codecs
import csv
import io
import re
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import xlrd
from openpyxl.utils import get_column_letter, range_boundaries

from app.files.page import UnreadableFile

MOST_ROWS = 20_000
MOST_CELLS = 400_000
# A small zip can hold gigabytes. An ordinary workbook is far below this.
MOST_UNPACKED = 80 * 1024 * 1024
TOO_LARGE = f"This spreadsheet is too large. The most is {MOST_ROWS:,} rows"
DAMAGED = "This spreadsheet is damaged"
NOT_EXCEL = "This file isn't really an Excel file"
# How every older Office file begins, and where a newer one lists its parts.
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CONTENTS = "[Content_Types].xml"


@dataclass(frozen=True, slots=True)
class Cell:
    row: int
    column: int
    # As the program shows it. `value` keeps a number or date exactly, and None means text.
    text: str
    value: Decimal | date | None = None
    # Why there is nothing to read, in words for the person.
    problem: str | None = None
    # A currency sign or code that is part of the number's format.
    sign: str | None = None

    @property
    def name(self) -> str:
        return f"{get_column_letter(self.column)}{self.row}"


@dataclass(frozen=True)
class Sheet:
    # None for a CSV file, which has no sheets.
    name: str | None
    cells: Mapping[tuple[int, int], Cell]
    hidden: bool = False
    hidden_rows: frozenset[int] = frozenset()
    # Every place a merged cell covers, and the place that holds its text.
    merged: Mapping[tuple[int, int], tuple[int, int]] = field(default_factory=dict)

    @property
    def rows(self) -> list[int]:
        return sorted({row for row, _ in self.cells})

    def row(self, number: int) -> list[Cell]:
        return self._by_row().get(number, [])

    def at(self, row: int, column: int) -> Cell | None:
        """The cell here, or the merged one that covers this place."""
        return self.cells.get((row, column)) or self.cells.get(
            self.merged.get((row, column), (0, 0))
        )

    def _by_row(self) -> dict[int, list[Cell]]:
        known: dict[int, list[Cell]] | None = self.__dict__.get("_rows")
        if known is None:
            known = {}
            for _, cell in sorted(self.cells.items()):
                known.setdefault(cell.row, []).append(cell)
            self.__dict__["_rows"] = known
        return known


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XLS = "application/vnd.ms-excel"
CSV = "text/csv"


def read(path: Path, content_type: str) -> list[Sheet]:
    check(path, content_type)
    sheets = READERS[content_type](path)
    if not any(sheet.cells for sheet in sheets):
        raise UnreadableFile("This file is empty. It has no filled cells")
    return sheets


def check(path: Path, content_type: str) -> None:
    """Refuse a locked file, or one that only looks like a spreadsheet, without reading it."""
    if content_type == CSV:
        return
    data = path.read_bytes()
    old = data.startswith(OLE)
    # Office locks a workbook by wrapping it in the older kind of file.
    if old and "EncryptedPackage".encode("utf-16-le") in data:
        raise UnreadableFile("This file is locked with a password")
    if old != (content_type == XLS):
        raise UnreadableFile(NOT_EXCEL)
    if old:
        # Word and PowerPoint files are this kind of file too.
        if any(name.encode("utf-16-le") in data for name in ("WordDocument", "PowerPoint")):
            raise UnreadableFile(NOT_EXCEL)
        return
    try:
        with zipfile.ZipFile(path) as packed:
            parts = {part.filename: part.file_size for part in packed.infolist()}
            # What the file says about itself is checked again by Python while unpacking.
            if sum(parts.values()) > MOST_UNPACKED:
                raise UnreadableFile(TOO_LARGE)
            kinds = packed.read(CONTENTS) if CONTENTS in parts else b""
    except UnreadableFile:
        raise
    except Exception as error:
        raise UnreadableFile(DAMAGED) from error
    # Word files, Android apps and many others are zip files too.
    if b"spreadsheetml" not in kinds:
        raise UnreadableFile(NOT_EXCEL)


# --- XLSX --------------------------------------------------------------------------------------


def _xlsx(path: Path) -> list[Sheet]:
    try:
        # Opened here, because the library refuses a path without `.xlsx` at its end.
        with path.open("rb") as file:
            formulas = _formulas(openpyxl.load_workbook(file, read_only=True))
        with path.open("rb") as file:
            shown = openpyxl.load_workbook(file, data_only=True)
    except MemoryError:
        raise
    except Exception as error:
        # The library raises many kinds of error for a damaged file.
        raise UnreadableFile(DAMAGED) from error
    budget = _Budget()
    sheets = []
    for sheet in shown.worksheets:
        cells = {}
        # `_cells` holds only what exists. The sheet's own size may claim a million empty rows.
        for (row, column), found in sorted(sheet._cells.items()):
            cell = _xlsx_cell(row, column, found, (sheet.title, row, column) in formulas)
            if cell:
                budget.spend(row, sheet.title)
                cells[row, column] = cell
        hidden_rows = {
            number
            for number, look in sheet.row_dimensions.items()
            if look.hidden or not _tall(look)
        }
        sheets.append(
            Sheet(
                name=sheet.title,
                cells=cells,
                hidden=sheet.sheet_state != "visible",
                hidden_rows=frozenset(hidden_rows),
                merged=_covered(range_boundaries(str(area)) for area in sheet.merged_cells.ranges),
            )
        )
    return sheets


def _formulas(book: Any) -> set[tuple[str, int, int]]:
    """Where the formulas are. Read row by row, because the whole workbook twice is too much."""
    return {
        (sheet.title, cell.row, cell.column)
        for sheet in book.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.data_type == "f"
    }


def _tall(look: Any) -> bool:
    return look.height is None or look.height > 0


def _xlsx_cell(row: int, column: int, found: Any, formula: bool) -> Cell | None:
    value, style = found.value, found.number_format or "General"
    if value is None:
        problem = "This formula has no saved result. Open the file in Excel and save it again"
        return Cell(row, column, "", problem=problem) if formula else None
    if found.data_type == "e":
        return Cell(row, column, "", problem=f"This cell shows the error {value}")
    if isinstance(value, bool):
        return Cell(row, column, str(value).upper())
    if isinstance(value, datetime):
        return Cell(row, column, _date_text(value, style), value.date())
    if isinstance(value, date):
        return Cell(row, column, _date_text(value, style), value)
    if isinstance(value, int | float):
        return _number(row, column, value, style)
    text = str(value).strip()
    return Cell(row, column, text) if text else None


# --- XLS ---------------------------------------------------------------------------------------


def _xls(path: Path) -> list[Sheet]:
    try:
        book = xlrd.open_workbook(path, formatting_info=True, logfile=io.StringIO())
    except MemoryError:
        raise
    except Exception as error:
        if "encrypted" in str(error):
            raise UnreadableFile("This file is locked with a password") from error
        raise UnreadableFile(DAMAGED) from error
    budget = _Budget()
    sheets = []
    for sheet in book.sheets():
        cells = {}
        for row in range(sheet.nrows):
            for column in range(sheet.row_len(row)):
                cell = _xls_cell(book, sheet.cell(row, column), row + 1, column + 1)
                if cell:
                    budget.spend(row + 1, sheet.name)
                    cells[row + 1, column + 1] = cell
        sheets.append(
            Sheet(
                name=sheet.name,
                cells=cells,
                hidden=sheet.visibility != 0,
                hidden_rows=frozenset(
                    row + 1 for row, look in sheet.rowinfo_map.items() if look.hidden
                ),
                merged=_covered(
                    (left + 1, top + 1, right, bottom)
                    for top, bottom, left, right in sheet.merged_cells
                ),
            )
        )
    return sheets


def _xls_cell(book: Any, found: Any, row: int, column: int) -> Cell | None:
    style = book.format_map[book.xf_list[found.xf_index].format_key].format_str
    if found.ctype == xlrd.XL_CELL_NUMBER:
        return _number(row, column, found.value, style)
    if found.ctype == xlrd.XL_CELL_DATE:
        try:
            day = xlrd.xldate_as_datetime(found.value, book.datemode)
        except ValueError, OverflowError:
            return Cell(row, column, "", problem="This cell holds a date that doesn't exist")
        return Cell(row, column, _date_text(day, style), day.date())
    if found.ctype == xlrd.XL_CELL_ERROR:
        name = xlrd.error_text_from_code.get(found.value, "#ERROR")
        return Cell(row, column, "", problem=f"This cell shows the error {name}")
    if found.ctype == xlrd.XL_CELL_BOOLEAN:
        return Cell(row, column, "TRUE" if found.value else "FALSE")
    text = str(found.value).strip()
    return Cell(row, column, text) if text else None


# --- CSV ---------------------------------------------------------------------------------------

SEPARATORS = (",", ";", "\t", "|")


def _csv(path: Path) -> list[Sheet]:
    text = _decoded(path.read_bytes())
    # A value can hold line breaks, but no value is a whole file. This stops an unclosed quote.
    csv.field_size_limit(100_000)
    budget = _Budget()
    cells = {}
    try:
        for number, row in enumerate(_rows(text, _separator(text)), start=1):
            for column, shown in enumerate(row, start=1):
                if shown.strip():
                    budget.spend(number, None)
                    cells[number, column] = Cell(number, column, shown.strip())
    except csv.Error as error:
        raise UnreadableFile("This CSV file is damaged") from error
    return [Sheet(name=None, cells=cells)]


def _decoded(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # What Excel writes on Windows. The five codes it doesn't define become a mark.
        return data.decode("cp1252", errors="replace")


def _rows(text: str, separator: str) -> Iterator[list[str]]:
    return csv.reader(io.StringIO(text, newline=""), delimiter=separator)


def _separator(text: str) -> str:
    """The one that splits the most rows into the same number of columns."""
    # Excel can write its separator on the first line.
    if named := re.match(r"sep=(.)\r?\n", text):
        return named[1]

    def agreement(separator: str) -> tuple[int, int]:
        sizes: Counter[int] = Counter()
        for number, row in enumerate(_rows(text, separator)):
            if number == 200:
                break
            sizes[len(row)] += len(row) > 1
        size, rows = max(sizes.items(), key=lambda one: (one[1], one[0]), default=(0, 0))
        return rows, size

    try:
        return max(SEPARATORS, key=agreement)
    except csv.Error as error:
        raise UnreadableFile("This CSV file is damaged") from error


READERS: Mapping[str, Callable[[Path], list[Sheet]]] = {XLSX: _xlsx, XLS: _xls, CSV: _csv}


# --- Shared ------------------------------------------------------------------------------------


class _Budget:
    """Stops a file that unpacks into far more than anyone typed."""

    def __init__(self) -> None:
        self.cells = 0
        self.rows: set[tuple[str | None, int]] = set()

    def spend(self, row: int, sheet: str | None) -> None:
        self.cells += 1
        self.rows.add((sheet, row))
        if self.cells > MOST_CELLS or len(self.rows) > MOST_ROWS:
            raise UnreadableFile(TOO_LARGE)


def _covered(areas: Iterable[Any]) -> dict[tuple[int, int], tuple[int, int]]:
    covered = {}
    for left, top, right, bottom in areas:
        # Somebody may merge a whole column. Past the limit there is nothing to read anyway.
        for row in range(top, min(bottom, top + 1000) + 1):
            for column in range(left, min(right, left + 200) + 1):
                covered[row, column] = (top, left)
    return covered


def _number(row: int, column: int, value: float, style: str) -> Cell:
    """The exact number, and how the format shows it. `00123` can be a number shown in 5 digits."""
    # Excel keeps 15 digits. The rest is noise from storing the number in binary.
    exact = Decimal(f"{value:.15g}")
    plain = Decimal(format(exact, "f"))
    first = re.sub(r"\[(?![$])[^\]]*\]", "", style.split(";")[0])
    sign = _sign(first)
    digits = re.sub(r'\[\$[^\]]*\]|"[^"]*"|\\.|_.|\*.', "", first)
    if "%" in digits:
        return Cell(row, column, f"{(plain * 100).normalize():f}%", None)
    if re.fullmatch(r"0{2,}", digits.strip()) and plain == plain.to_integral_value():
        return Cell(row, column, f"{int(plain):0{len(digits.strip())}d}", plain, sign=sign)
    shape = re.search(r"[#0?,]*[#0?](?:\.([0#?]+))?", digits)
    if digits.strip().lower() == "general" or not shape or "e" in digits.lower():
        return Cell(row, column, f"{plain:f}", plain, sign=sign)
    needed = len(re.sub("[^0]", "", shape[1] or ""))
    allowed = len(shape[1] or "")
    shown = round(plain, allowed)
    text = f"{shown:,f}" if "," in shape[0] else f"{shown:f}"
    if allowed > needed and "." in text:
        whole, _, rest = text.partition(".")
        rest = rest[:needed] + rest[needed:].rstrip("0")
        text = f"{whole}.{rest}" if rest else whole
    # A format may hide digits. The hidden ones still count, so say what the cell really holds.
    return Cell(row, column, text if shown == plain else f"{plain:f}", plain, sign=sign)


def _sign(style: str) -> str | None:
    if special := re.search(r"\[\$([^\]\-]+)", style):
        return special[1].strip() or None
    found = re.search(r"[$€£¥₹]|\b[A-Z]{3}\b", style)
    return found[0] if found else None


MONTHS = "January February March April May June July August September October November December"


def _date_text(day: date, style: str) -> str:
    """The date as shown. An unusual format falls back to the one that nobody can misread."""
    first = re.sub(r'\[[^\]]*\]|"[^"]*"|\\(?=[ \-/.,])|@', "", style.split(";")[0]).lower()
    first = re.split(r"[ t]*\bh", first)[0].strip()
    name = MONTHS.split()[day.month - 1]
    parts = {
        "yyyy": f"{day.year:04}", "yy": f"{day.year % 100:02}", "mmmm": name, "mmm": name[:3],
        "mm": f"{day.month:02}", "m": f"{day.month}", "dd": f"{day.day:02}", "d": f"{day.day}",
    }  # fmt: skip
    if not re.fullmatch(r"(?:yyyy|yy|mmmm|mmm|mm|m|dd|d|[ \-/.,])+", first):
        return day.isoformat()[:10]
    if not all(letter in first for letter in "ymd"):
        return day.isoformat()[:10]
    return re.sub(r"yyyy|yy|mmmm|mmm|mm|m|dd|d", lambda part: parts[part[0]], first)
