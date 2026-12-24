import io
import json
import zipfile
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
import pytest
import xlwt
from fastapi.testclient import TestClient
from openpyxl.utils.datetime import CALENDAR_MAC_1904

from app import results, worker
from app.checks import labels
from app.db import Connection
from app.extraction import gemini, headings, tables
from app.files import sheets
from app.files.page import UnreadableFile
from app.files.sheets import CSV, XLS, XLSX, Sheet
from app.main import app
from app.schema.result import HEADER, CellPlace, DocumentResult, EmptyValue, Invoice, LineItem
from tests.auth import headers
from tests.test_database import add_document
from tests.test_extraction import FIXTURES, said
from tests.test_pdf import upload

HEADS = ("Invoice no.", "Date", "Supplier", "Total")
LINES = ("Description", "Qty", "Unit price", "Amount")
KNOWN = DocumentResult.model_validate_json((FIXTURES / "sample.xlsx.answers.json").read_bytes())


def workbook(*rows: Sequence[Any], **more: Sequence[Sequence[Any]]) -> openpyxl.Workbook:
    """A workbook whose first sheet has these rows. Every other sheet is given by name."""
    book = openpyxl.Workbook()
    book.worksheets[0].title = "First"
    for row in rows:
        book.worksheets[0].append(row)
    for name, content in more.items():
        sheet = book.create_sheet(name)
        for row in content:
            sheet.append(row)
    return book


def data(book: Any) -> bytes:
    file = io.BytesIO()
    book.save(file)
    return file.getvalue()


def opened(folder: Path, content: bytes, kind: str) -> list[Sheet]:
    path = folder / "sheet"
    path.write_bytes(content)
    return sheets.read(path, kind)


def read(
    folder: Path, book: Any, kind: str = XLSX
) -> tuple[tuple[Invoice, ...], list[tables.SheetReport]]:
    result, reports = tables.read(opened(folder, data(book), kind), {})
    return result.invoices, reports


def read_csv(folder: Path, content: str | bytes) -> tuple[Invoice, ...]:
    raw = content.encode() if isinstance(content, str) else content
    return tables.read(opened(folder, raw, CSV), {})[0].invoices


def bare(result: Any) -> Any:
    """A result without its checks, which the answers beside a file don't have."""
    if isinstance(result, tuple):
        return [bare(one) for one in result]
    if isinstance(result, dict):
        return {key: bare(one) for key, one in result.items() if key not in ("checks", "status")}
    return result


def value(field: Any) -> Any:
    return getattr(field, "value", None)


def items(invoice: Invoice) -> tuple[LineItem, ...]:
    assert isinstance(invoice.line_items, tuple)
    return invoice.line_items


# --- Cells -------------------------------------------------------------------------------------


def test_the_sample_gives_its_known_answers() -> None:
    result, reports = tables.read(sheets.read(FIXTURES / "sample.xlsx", XLSX), {})

    assert bare(result.model_dump()) == bare(KNOWN.model_dump())
    # Every cell stands under a heading that fits it.
    for number, one in enumerate(result.invoices, start=1):
        for name in HEADER:
            # The third one's total is wrong on purpose, so its sum doesn't come out.
            wrong = number == 3 and name in ("subtotal", "tax", "total")
            assert getattr(one, name).status == ("needs_review" if wrong else "confirmed"), name
    assert [(one.state, one.rows_used) for one in reports] == [("used", 3), ("used", 20)]


def test_leading_zeros_stay(tmp_path: Path) -> None:
    book = workbook(HEADS, ("00123", None, None, 5), (456, None, None, 6))
    book.worksheets[0]["A3"].number_format = "00000"
    first, second = read(tmp_path, book)[0]

    assert value(first.invoice_number) == "00123"
    assert value(second.invoice_number) == "00456"
    [invoice] = read_csv(tmp_path, "Invoice no.,Date,Total\n00123,2026-03-14,5\n")
    assert value(invoice.invoice_number) == "00123"


@pytest.mark.parametrize("since_1904", [False, True])
def test_dates_are_right_in_both_date_systems(tmp_path: Path, since_1904: bool) -> None:
    day = datetime(2026, 3, 14)
    book = workbook(HEADS, ("A-1", None, "Acme", 5))
    if since_1904:
        book.epoch = CALENDAR_MAC_1904
    book.worksheets[0]["B2"] = day
    book.worksheets[0]["B2"].number_format = "d mmm yyyy"
    old = xlwt.Workbook()
    old.dates_1904 = since_1904
    sheet = old.add_sheet("First")
    for column, text in enumerate(HEADS):
        sheet.write(0, column, text)
    sheet.write(1, 0, "A-1")
    serial = (day - (datetime(1904, 1, 1) if since_1904 else datetime(1899, 12, 30))).days
    sheet.write(1, 1, serial, xlwt.easyxf(num_format_str="D MMM YYYY"))
    sheet.write(1, 3, 5)

    for content, kind in ((book, XLSX), (old, XLS)):
        [invoice] = read(tmp_path, content, kind)[0]
        assert value(invoice.invoice_date) == date(2026, 3, 14)
        assert invoice.invoice_date.printed == "14 Mar 2026"


@pytest.mark.parametrize(
    ("stored", "style", "shown"),
    [
        (1250, "#,##0.00", "1,250.00"),
        (0.1 + 0.2, "0.00", "0.30"),
        (977.4, "General", "977.4"),
        (1234567.891, '"$"#,##0.00', "1234567.891"),
        (-12.5, "#,##0.00;[Red](#,##0.00)", "-12.50"),
        (3, "#,##0.##", "3"),
    ],
)
def test_numbers_are_exact_and_shown_as_excel_shows_them(
    tmp_path: Path, stored: float, style: str, shown: str
) -> None:
    book = workbook(HEADS, ("A-1", None, None, stored))
    book.worksheets[0]["D2"].number_format = style
    [invoice] = read(tmp_path, book)[0]

    assert invoice.total.kind == "printed"
    assert invoice.total.printed == shown
    assert value(invoice.total) == Decimal(f"{stored:.15g}")


def test_a_currency_can_be_in_the_format_or_the_heading(tmp_path: Path) -> None:
    book = workbook(HEADS, ("A-1", None, None, 5))
    book.worksheets[0]["D2"].number_format = "[$€-407]#,##0.00"
    [invoice] = read(tmp_path, book)[0]
    assert value(invoice.currency) == "EUR"

    [invoice] = read(tmp_path, workbook((*HEADS[:3], "Total (GBP)"), ("A-1", None, None, 5)))[0]
    assert value(invoice.currency) == "GBP"
    assert invoice.currency.place == CellPlace(sheet="First", cell="D1")


def test_a_formula_without_a_saved_result_is_reported(tmp_path: Path) -> None:
    [invoice] = read(tmp_path, workbook(HEADS, ("A-1", None, None, "=1+2")))[0]

    assert isinstance(invoice.total, EmptyValue)
    assert (invoice.total.reason, invoice.total.status) == ("unreadable", "needs_review")
    assert invoice.total.place == CellPlace(sheet="First", cell="D2")
    assert "no saved result" in (invoice.total.checks[0].detail or "")


def test_an_error_in_a_cell_is_not_a_value(tmp_path: Path) -> None:
    book = workbook(HEADS, ("A-1", None, None, "#DIV/0!"))
    book.worksheets[0]["D2"].data_type = "e"
    [invoice] = read(tmp_path, book)[0]

    assert invoice.total.kind == "empty"
    assert "#DIV/0!" in (invoice.total.checks[0].detail or "")


# --- Sheets and rows ---------------------------------------------------------------------------


def test_hidden_sheets_and_rows_are_reported_and_not_read(tmp_path: Path) -> None:
    book = workbook(
        HEADS,
        ("A-1", None, None, 5),
        ("A-2", None, None, 6),
        Secret=[HEADS, ("X-1", None, None, 999)],
        Notes=[("Call the supplier",)],
        Empty=[],
    )
    book["Secret"].sheet_state = "hidden"
    book.worksheets[0].row_dimensions[3].hidden = True
    invoices, reports = read(tmp_path, book)

    assert [value(one.invoice_number) for one in invoices] == ["A-1"]
    assert [one.state for one in reports] == ["used", "hidden", "skipped", "skipped"]
    assert reports[0].rows_skipped == (tables.Skipped(row=3, why="The row is hidden"),)
    assert all(one.why for one in reports[1:])


def test_merged_headings_blank_rows_and_a_totals_row(tmp_path: Path) -> None:
    book = workbook(
        ("Invoices, March", None, None, None),
        (None, None, "Amounts", None),
        ("Invoice no.", "Date", "Tax", "Total"),
        (None, None, None, None),
        ("A-1", None, 1, 11),
        (None, None, None, None),
        ("A-2", None, 2, 22),
        ("Total", None, 3, 33),
    )
    sheet = book.worksheets[0]
    sheet.merge_cells("A1:D1")
    sheet.merge_cells("C2:D2")
    # A heading that spans two rows keeps its text in the upper one.
    sheet["A3"], sheet["A2"] = None, "Invoice no."
    sheet.merge_cells("A2:A3")
    invoices, [report] = read(tmp_path, book)

    assert [value(one.invoice_number) for one in invoices] == ["A-1", "A-2"]
    assert [value(one.total) for one in invoices] == [11, 22]
    assert [(one.row, one.why) for one in report.rows_skipped] == [
        (8, "The row holds totals, not an item")
    ]
    assert {one.total.status for one in invoices if one.total.kind == "printed"} == {"confirmed"}


def test_a_totals_row_that_disagrees_flags_every_row(tmp_path: Path) -> None:
    book = workbook(HEADS, ("A-1", None, None, 10), ("A-2", None, None, 20), ("Total", "", "", 31))
    invoices, _ = read(tmp_path, book)

    assert len(invoices) == 2
    for invoice in invoices:
        assert isinstance(invoice.total, EmptyValue) is False
        assert invoice.total.status == "needs_review"


def test_a_totals_row_checks_nothing_when_a_row_has_no_amount(tmp_path: Path) -> None:
    book = workbook(HEADS, ("A-1", None, None, 10), ("A-2",), ("Total", "", "", 10))
    first, second = read(tmp_path, book)[0]

    assert first.total.kind == second.total.kind.replace("empty", "printed")
    assert first.total.kind == "printed"
    (check,) = [check for check in first.total.checks if check.name == "totals_row"]
    assert check.result == "not_checked"


def test_repeated_headings_are_not_lines(tmp_path: Path) -> None:
    book = workbook(HEADS, ("A-1", None, None, 10), HEADS, ("A-2", None, None, 20))
    invoices, [report] = read(tmp_path, book)

    assert len(invoices) == 2
    assert [one.row for one in report.rows_skipped] == [3]


# --- Layouts -----------------------------------------------------------------------------------


def test_lines_that_repeat_their_invoice_are_grouped(tmp_path: Path) -> None:
    rows = (
        ("Invoice no.", "Supplier", *LINES, "Invoice total"),
        ("A-1", "Acme", "Paper", 2, 5, 10, 13),
        ("A-1", "Acme", "Pens", 1, 3, 3, 13),
        ("A-2", "Bolt", "Tape", 1, 4, 4, 4),
        (None, None, "Glue", 1, 2, 2, None),
    )
    first, second = read(tmp_path, workbook(*rows))[0]

    assert (value(first.supplier), value(first.total)) == ("Acme", 13)
    assert [value(line.amount) for line in items(first)] == [10, 3]
    assert [value(line.description) for line in items(second)] == ["Tape", "Glue"]
    assert first.total.kind == "printed"
    names = [check.name for check in first.total.checks]
    assert names == ["label", "lines_add_up", "total_adds_up"]
    assert first.total.status == "confirmed"


def test_a_value_that_changes_within_an_invoice_is_flagged(tmp_path: Path) -> None:
    rows = (
        ("Invoice no.", "Supplier", *LINES),
        ("A-1", "Acme", "Paper", 2, 5, 10),
        ("A-1", "Bolt", "Pens", 1, 3, 3),
    )
    [invoice] = read(tmp_path, workbook(*rows))[0]

    assert isinstance(invoice.supplier, EmptyValue) is False
    assert "Bolt" in (invoice.supplier.checks[-1].detail or "")
    assert invoice.supplier.status == "needs_review"


def test_a_missing_tax_is_confirmed_unless_a_heading_is_unknown(tmp_path: Path) -> None:
    [invoice] = read(tmp_path, workbook(HEADS, ("A-1", None, "Acme", 10)))[0]
    assert (invoice.tax.status, invoice.customer.status) == ("confirmed", "needs_review")
    # The cell really is empty, but an invoice should have a date.
    assert [check.result for check in invoice.invoice_date.checks] == ["pass", "fail"]

    book = workbook((*HEADS, "Abgabe"), ("A-1", None, "Acme", 10, 2))
    [invoice] = read(tmp_path, book)[0]
    assert invoice.tax.status == "needs_review"
    checks: Any = getattr(invoice.tax, "checks", None)
    assert "Abgabe" in checks[0].detail


def test_lines_fit_no_invoice_when_several_have_the_number(tmp_path: Path) -> None:
    book = workbook(
        HEADS,
        ("7", None, "Acme", 10),
        ("7", None, "Bolt", 20),
        Lines=[("Invoice no.", *LINES), ("7", "Paper", 1, 10, 10)],
    )
    invoices, reports = read(tmp_path, book)

    assert all(isinstance(one.line_items, EmptyValue) for one in invoices)
    assert "Several invoices" in reports[1].rows_skipped[0].why


def test_a_sheet_laid_out_like_an_invoice(tmp_path: Path) -> None:
    book = workbook(
        ("INVOICE",),
        ("Invoice no.", "A-1", None, None),
        ("Invoice date", datetime(2026, 3, 14), None, None),
        ("Due date", datetime(2026, 4, 14), None, None),
        ("Bill to", "Example Clinic", None, None),
        (),
        LINES,
        ("Paper", 2, 5, 10),
        ("Pens", 1, 3, 3),
        (None, None, "Subtotal", 13),
        (None, None, "Sales tax", 1),
        (None, None, "Total due", 14),
    )
    [invoice] = read(tmp_path, book)[0]

    found = {name: value(getattr(invoice, name)) for name in HEADER}
    assert found == {
        "invoice_number": "A-1",
        "invoice_date": date(2026, 3, 14),
        "supplier": None,
        "customer": "Example Clinic",
        "currency": None,
        "subtotal": 13,
        "tax": 1,
        "total": 14,
    }
    assert [value(line.amount) for line in items(invoice)] == [10, 3]


def test_two_columns_for_one_value_are_unclear(tmp_path: Path) -> None:
    book = workbook(("Invoice no.", "Total", "Grand total"), ("A-1", 10, 12))
    [invoice] = read(tmp_path, book)[0]

    assert isinstance(invoice.total, EmptyValue)
    assert (invoice.total.reason, invoice.total.printed) == ("unclear", "10")


# --- CSV ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("separator", [",", ";", "\t", "|"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_separators_and_encodings(tmp_path: Path, separator: str, encoding: str) -> None:
    rows = [("Invoice no.", "Supplier", "Total"), ("A-1", "Café Zoë", "12.50")]
    text = "\r\n".join(separator.join(row) for row in rows)
    [invoice] = read_csv(tmp_path, text.encode(encoding))

    assert (value(invoice.supplier), value(invoice.total)) == ("Café Zoë", Decimal("12.50"))
    assert invoice.supplier.place == CellPlace(sheet=None, cell="B2")


def test_a_cell_that_starts_a_formula_stays_text(tmp_path: Path) -> None:
    """In a CSV file it is only text. Nothing works it out, and it never becomes a number."""
    link = '=HYPERLINK("https://evil.example","Acme")'
    rows = [("Invoice no.", "Supplier", "Total"), ("+A-1", link, "=2+3")]
    text = "\n".join("\t".join(row) for row in rows)
    [invoice] = read_csv(tmp_path, text)

    assert (value(invoice.invoice_number), value(invoice.supplier)) == ("+A-1", link)
    assert isinstance(invoice.total, EmptyValue)
    assert (invoice.total.reason, invoice.total.printed) == ("unclear", "=2+3")


def test_the_other_rows_settle_dates_and_decimal_marks(tmp_path: Path) -> None:
    text = "Invoice no.;Date;Total\nA-1;03/04/2026;1.234\nA-2;25/04/2026;99,50\n"
    first, second = read_csv(tmp_path, text)

    assert value(first.invoice_date) == date(2026, 4, 3)
    assert value(first.total) == 1234
    assert value(second.total) == Decimal("99.50")


def test_what_nothing_settles_stays_unclear(tmp_path: Path) -> None:
    [invoice] = read_csv(tmp_path, "Invoice no.;Date;Total\nA-1;03/04/2026;1.234\n")

    assert isinstance(invoice.invoice_date, EmptyValue)
    assert isinstance(invoice.total, EmptyValue)
    assert (invoice.invoice_date.reason, invoice.total.reason) == ("unclear", "unclear")


def test_a_quoted_value_can_hold_the_separator(tmp_path: Path) -> None:
    [invoice] = read_csv(tmp_path, 'Invoice no.,Supplier,Total\nA-1,"Acme, Inc.","1,250.00"\n')

    assert (value(invoice.supplier), value(invoice.total)) == ("Acme, Inc.", 1250)


# --- Limits ------------------------------------------------------------------------------------


def test_a_small_file_that_unpacks_into_a_huge_one_is_refused(tmp_path: Path) -> None:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as packed:
        packed.writestr("xl/worksheets/sheet1.xml", b" " * (sheets.MOST_UNPACKED + 1))

    assert len(file.getvalue()) < 200_000
    with pytest.raises(UnreadableFile, match="too large"):
        opened(tmp_path, file.getvalue(), XLSX)


def test_rows_are_limited_and_empty_ones_are_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book = workbook(HEADS, ("A-1", None, None, 5))
    # One stray cell makes Excel claim a million rows.
    book.worksheets[0]["A1048576"] = " "
    assert len(read(tmp_path, book)[0]) == 1

    monkeypatch.setattr(sheets, "MOST_ROWS", 3)
    with pytest.raises(UnreadableFile, match="too large"):
        read_csv(tmp_path, "a\n" * 4)


@pytest.mark.parametrize(("start", "kind"), [(b"PK\x03\x04", XLSX), (sheets.OLE, XLS)])
def test_a_damaged_spreadsheet_says_so(tmp_path: Path, start: bytes, kind: str) -> None:
    with pytest.raises(UnreadableFile, match="damaged"):
        opened(tmp_path, start + b" nothing", kind)


# --- Labels ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "good", "bad"),
    [
        ("invoice_number", ["Invoice #", "INVOICE NO.:", "Reference"], ["PO number", "Account no"]),
        ("invoice_date", ["Date", "Date of issue"], ["Due date", "Order date", "Payment due"]),
        ("customer", ["Bill To:", "Customer"], ["Ship to", "Supplier"]),
        ("tax", ["Sales Tax (8.0%)", "VAT 20%", "GST/HST"], ["Tax ID", "VAT no.", "Tax rate"]),
        ("total", ["Total due", "TOTAL AMOUNT DUE", "Total (USD)"], ["Balance due", "Subtotal"]),
        ("unit_price", ["Unit price", "Rate"], ["Qty", "Amount"]),
    ],
)
def test_labels_fit_only_their_own_field(field: str, good: list[str], bad: list[str]) -> None:
    assert [labels.fit(field, label) for label in good] == ["yes"] * len(good)
    assert [labels.fit(field, label) for label in bad] == ["no"] * len(bad)
    assert labels.fit(field, "Wibble") == "unknown"


# --- Through the worker ------------------------------------------------------------------------


def add_sheet(db: Connection, content: bytes, kind: str) -> UUID:
    document = add_document(db)
    db.execute("UPDATE documents SET content_type = %s WHERE id = %s", [kind, document])
    upload(db, document, content)
    return document


def test_a_clear_spreadsheet_needs_no_ai(db: Connection) -> None:
    document = add_sheet(db, (FIXTURES / "sample.xlsx").read_bytes(), XLSX)
    assert worker.run() == 2

    assert bare(results.load(db, document).model_dump()) == bare(KNOWN.model_dump())
    client = TestClient(app)
    report = client.get(f"/documents/{document}/sheets", headers=headers()).json()
    assert [(one["name"], one["state"], one["rows_used"]) for one in report] == [
        ("Invoices", "used", 3),
        ("Lines", "used", 20),
    ]
    assert client.get(f"/documents/{document}/sheets", headers=headers("ben")).status_code == 404
    assert db.execute("SELECT count(*) AS n FROM ai_calls").fetchone() == {"n": 0}


def test_only_unclear_headings_are_asked_about(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[dict[str, Any]] = []
    answer = {
        "columns": [
            {"column": "A", "field": "invoice_number"},
            {"column": "B", "field": "total"},
            {"column": "C", "field": "customer"},
        ]
    }

    def ask(request: dict[str, Any], shape: Any, model: str | None = None) -> gemini.Answer:
        asked.append(request)
        return gemini.understand(200, said(json.dumps(answer)), shape)

    monkeypatch.setattr(gemini, "ask", ask)
    text = 'Invoice no.,Damage,Supplier\nA-1,12.50,"Acme"\n'
    document = add_sheet(db, text.encode(), CSV)
    worker.run()

    [invoice] = results.load(db, document).invoices
    assert value(invoice.total) == Decimal("12.50")
    # We already know what `Supplier` means, so the AI can't change it.
    assert (value(invoice.supplier), value(invoice.customer)) == ("Acme", None)
    [request] = asked
    assert json.loads(request["contents"][0]["parts"][0]["text"])["columns"][1] == {
        "column": "B",
        "heading": "Damage",
        "values": ["12.50"],
    }
    assert db.execute("SELECT prompt_version FROM ai_calls").fetchone() == {
        "prompt_version": headings.PROMPT
    }
