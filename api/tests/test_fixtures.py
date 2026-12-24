"""The test files are what their answers say, and the script always makes the same ones."""

import hashlib
import io
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from PIL import Image
from pydantic import BaseModel
from scripts import make_fixtures

from app.files import pdf
from app.files.page import UnreadableFile
from app.schema.result import (
    HEADER,
    CellPlace,
    DocumentResult,
    EmptyValue,
    Invoice,
    PagePlace,
    PrintedValue,
)
from app.settings import ROOT

FIXTURES = ROOT / "fixtures"
LONG = make_fixtures.LONG
ANSWERS = sorted(
    path.name.removesuffix(".answers.json")
    for path in FIXTURES.glob("*.answers.json")
    if not path.name.startswith(LONG)
)


def answers(name: str, folder: Path = FIXTURES) -> DocumentResult:
    return DocumentResult.model_validate_json((folder / f"{name}.answers.json").read_text())


def values(item: Any) -> Iterator[PrintedValue[Any] | EmptyValue]:
    if isinstance(item, PrintedValue | EmptyValue):
        yield item
    elif isinstance(item, tuple):
        for part in item:
            yield from values(part)
    elif isinstance(item, BaseModel):
        for name in type(item).model_fields:
            yield from values(getattr(item, name))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_script_makes_the_same_files_again(tmp_path: Path) -> None:
    make_fixtures.make(tmp_path)
    kept = {path.name: digest(path) for path in FIXTURES.iterdir() if path.name != "README.md"}
    made = {path.name: digest(path) for path in tmp_path.iterdir()}
    long_files = {name: made.pop(name) for name in (LONG, f"{LONG}.answers.json")}

    assert made == {name: kept[name] for name in kept if name not in long_files}
    assert len(answers(LONG, tmp_path).invoices) == pdf.count_pages(tmp_path / LONG) == 1000
    again = tmp_path / "again"
    again.mkdir()
    make_fixtures.draw(again / LONG, make_fixtures.long)
    assert {name: digest(again / name) for name in long_files} == long_files


@pytest.mark.parametrize("name", ANSWERS)
def test_every_answer_is_valid(name: str) -> None:
    found = answers(name)

    assert found.invoices
    assert {value.status for value in values(found.invoices)} == {"needs_review"}


@pytest.mark.parametrize("name", [name for name in ANSWERS if name.endswith(".pdf")])
def test_every_answer_points_at_its_own_text(name: str) -> None:
    path = FIXTURES / name
    pages = {n: pdf.read_page(path, n) for n in range(1, pdf.count_pages(path) + 1)}
    checked = 0
    for value in values(answers(name).invoices):
        if value.place is None:
            continue
        assert isinstance(value.place, PagePlace)
        place, page = value.place.box, pages[value.place.page]
        assert place
        if not page.words:
            continue  # A scan, which is looked at below
        inside = [
            word.text
            for word in page.words
            if place.left < (word.box.left + word.box.right) / 2 < place.right
            and place.top < (word.box.top + word.box.bottom) / 2 < place.bottom
        ]
        assert " ".join(inside) == value.printed
        checked += 1
    assert checked > 10


@pytest.mark.parametrize("name", ["sample.pdf", "mixed-10.pdf", "mixed-15.pdf"])
def test_scans_have_ink_where_the_answers_point_and_no_text(name: str) -> None:
    path = FIXTURES / name
    scans = {
        n: Image.open(io.BytesIO(page.image)).convert("L")
        for n in range(1, pdf.count_pages(path) + 1)
        if not (page := pdf.read_page(path, n)).words
    }
    assert scans
    for value in values(answers(name).invoices):
        if isinstance(value.place, PagePlace) and value.place.page in scans:
            box, scan = value.place.box, scans[value.place.page]
            assert box
            size = scan.width, scan.height, scan.width, scan.height
            edges = zip((box.left, box.top, box.right, box.bottom), size, strict=True)
            left, top, right, bottom = (round(part * whole) for part, whole in edges)
            darkest = scan.crop((left, top, right, bottom)).getextrema()[0]
            assert isinstance(darkest, int | float)
            assert darkest < 110, value.printed


def adds_up(invoice: Invoice) -> bool:
    assert isinstance(invoice.line_items, tuple)
    lines = Decimal(0)
    for line in invoice.line_items:
        assert isinstance(line.amount, PrintedValue)
        lines += line.amount.value
    assert isinstance(invoice.total, PrintedValue)
    tax = invoice.tax.value if isinstance(invoice.tax, PrintedValue) else Decimal(0)
    return bool(lines + tax == invoice.total.value)


def test_only_the_planted_mistakes_do_not_add_up() -> None:
    wrong = {
        (name, position)
        for name in ANSWERS
        for position, invoice in enumerate(answers(name).invoices, start=1)
        if not adds_up(invoice)
    }

    assert wrong == {
        ("invoices-with-mistakes.pdf", 1),
        ("sample.pdf", 4),
        ("sample.xlsx", 3),
    }


def plain(invoice: Invoice) -> dict[str, Any]:
    def value(item: Any) -> Any:
        return getattr(item, "value", None)

    assert isinstance(invoice.line_items, tuple)
    return {name: value(getattr(invoice, name)) for name in HEADER} | {
        "lines": [
            [value(getattr(line, name)) for name in type(line).model_fields]
            for line in invoice.line_items
        ]
    }


def test_the_spreadsheet_differs_from_the_pdf_in_one_total() -> None:
    from_pdf = [plain(invoice) for invoice in answers("sample.pdf").invoices[:3]]
    from_sheet = [plain(invoice) for invoice in answers("sample.xlsx").invoices]

    assert from_pdf[:2] == from_sheet[:2]
    different = {name for name in from_pdf[2] if from_pdf[2][name] != from_sheet[2][name]}
    assert different == {"total"}


def test_the_sample_with_mistakes_differs_in_a_total_and_a_date() -> None:
    right = [plain(invoice) for invoice in answers("correct-invoices.pdf").invoices]
    wrong = [plain(invoice) for invoice in answers("invoices-with-mistakes.pdf").invoices]

    different = [
        {name for name in one if one[name] != other[name]}
        for one, other in zip(right, wrong, strict=True)
    ]
    assert different == [{"total"}, {"invoice_date"}, set()]


def test_spreadsheet_answers_point_at_their_cells() -> None:
    book = load_workbook(FIXTURES / "sample.xlsx")
    for value in values(answers("sample.xlsx").invoices):
        assert isinstance(value, PrintedValue)
        assert isinstance(value.place, CellPlace) and value.place.sheet
        cell = book[value.place.sheet][value.place.cell].value
        if isinstance(value.value, Decimal):
            assert Decimal(str(cell)) == value.value
        else:
            assert str(cell).removesuffix(" 00:00:00") == str(value.value)


def test_a_missing_tax_line_is_empty_not_zero() -> None:
    tax = answers("trap-missing-tax.pdf").invoices[0].tax

    assert isinstance(tax, EmptyValue)
    assert tax.reason == "not_printed"


def test_bad_files_are_bad_in_the_way_they_say() -> None:
    for name, reason in (
        ("bad-corrupted.pdf", "damaged"),
        ("bad-empty.pdf", "damaged"),
        ("bad-locked.pdf", "locked with a password"),
    ):
        with pytest.raises(UnreadableFile, match=reason):
            pdf.count_pages(FIXTURES / name)
