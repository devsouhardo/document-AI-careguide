"""No page and no row disappears without a word."""

import json
from typing import Any
from uuid import UUID

import pytest
from evals import run as evals
from evals.files import every_file
from fastapi.testclient import TestClient

from app import worker
from app.checks import coverage
from app.checks.coverage import NAME, SeenPage
from app.db import Connection
from app.extraction import gemini
from app.extraction.interpret import read_page
from app.extraction.reply import PageReply
from app.files import ocr, pdf
from app.jobs import Job, JobError, Save, add
from app.main import app
from app.schema.result import DocumentResult, Invoice
from tests.auth import headers
from tests.test_database import add_document
from tests.test_evidence import PAGE, RIGHT, ROWS, Row, copied, printed
from tests.test_extraction import FIXTURES, answer
from tests.test_pdf import upload
from tests.test_sums import invoice, nothing


def rows(page: tuple[Row, ...], *lines: Any) -> tuple[str, str | None]:
    (one,) = read_page(copied(lines, None, RIGHT), printed(page), 3)
    assert one.rows.name == NAME
    return one.rows.result, one.rows.detail


def without(*texts: str) -> tuple[Row, ...]:
    return tuple(tuple(one for one in row if one[1] not in texts) for row in PAGE)


def missing(row: str) -> tuple[str, str]:
    return "fail", f'Page 3 has a row that isn\'t in the lines: "{row}"'


# --- Rows --------------------------------------------------------------------------------------


@pytest.mark.parametrize("number", [0, 1])
def test_a_removed_line_is_flagged_even_without_a_subtotal(number: int) -> None:
    page = without("Subtotal", "1,160.00", "Sales tax (8%)", "90.00")
    left = [row for index, row in enumerate(ROWS) if index != number]

    assert rows(page, *ROWS) == ("pass", None)
    assert rows(page, *left) == missing(" ".join(ROWS[number]))
    # Without column headings too, as on a receipt.
    bare = tuple(row for row in page if (0.5, "Qty") not in row)
    assert rows(bare, *left) == missing(" ".join(ROWS[number]))


def test_every_line_removed_from_a_real_reply_is_flagged() -> None:
    tried = 0
    names = {f"fixtures/{name}" for name in ("sample.pdf", "mixed-10.pdf", "mixed-15.pdf")}
    for page in evals.read([one for one in every_file() if one.file in names]):
        if not page.request:
            continue
        reply = json.loads(json.loads(page.saved.read_text())["text"])
        words = page.content.words
        whole = read_page(PageReply.model_validate(reply), words, page.number)
        assert {one.rows.result for one in whole} <= {"pass"}
        for index, copy in enumerate(reply["invoices"]):
            for line in range(len(copy["lines"])):
                changed = json.loads(json.dumps(reply))
                del changed["invoices"][index]["lines"][line]
                found = read_page(PageReply.model_validate(changed), words, page.number)
                assert "fail" in {one.rows.result for one in found}, (page.file.file, line)
                tried += 1
    assert tried > 50


def test_a_description_over_two_lines_is_one_row() -> None:
    page = (*PAGE[:8], ((0.1, "white, 80 g"),), *PAGE[8:])
    assert rows(page, *ROWS) == ("pass", None)
    assert rows(page, ROWS[1]) == missing("Copy paper 20 42.00 840.00")


@pytest.mark.parametrize(
    "row",
    [
        ((0.1, "Carried forward"), (0.8, "1,160.00")),
        ((0.1, "Page 2 of 3"),),
        ((0.1, "19%"), (0.6, "198.00 EUR"), (0.8, "37.62 EUR")),
        ((0.6, "Discount"), (0.8, "12.00")),
    ],
)
def test_rows_that_are_not_lines_are_left_alone(row: Row) -> None:
    assert rows((*PAGE[:9], row, *PAGE[10:]), *ROWS) == ("pass", None)


def test_what_stands_below_the_total_is_left_alone() -> None:
    assert rows((*PAGE, ((0.1, "Pay 50.00 more after May"),)), *ROWS) == ("pass", None)


def test_delivery_can_be_a_line_too() -> None:
    line = ((0.1, "Delivery"), (0.5, "1"), (0.6, "15.00"), (0.8, "15.00"))
    assert rows((*PAGE[:9], line, *PAGE[10:]), *ROWS) == missing("Delivery 1 15.00 15.00")


def test_a_page_without_text_is_not_checked() -> None:
    (one,) = read_page(copied((), None, RIGHT), [], 3)
    assert one.rows.result == "not_checked"


# --- Pages -------------------------------------------------------------------------------------


def result(*invoices: Invoice) -> DocumentResult:
    return DocumentResult(schema_version=1, invoices=invoices)


def seen(words: Any = (), *, scan: bool = False, text: bool | None = None) -> SeenPage:
    return SeenPage(words, scan, bool(words) if text is None else text)


def test_every_page_gets_one_outcome() -> None:
    on_first = invoice(total="5.00").model_copy(update={"pages": (1,)})
    terms = tuple(((0.1, text),) for text in ("Terms and conditions", "A late fee of 50.00"))
    pages = {
        1: seen(printed()),
        2: seen(printed()),
        3: seen(printed(terms)),
        4: seen(),
        5: seen(scan=True),
        6: seen(text=True),
        7: seen(),
    }
    found = coverage.pages(8, pages, {7: "The AI didn't answer"}, result(on_first))

    assert [one.page for one in found] == list(range(1, 9))
    assert [one.state for one in found] == [
        "used", "flagged", "irrelevant", "irrelevant", "flagged", "failed", "failed", "failed",
    ]  # fmt: skip
    assert all(one.detail for one in found[1:])


def test_an_invoice_before_a_failed_page_may_go_on_there() -> None:
    open_end = invoice().model_copy(update={"pages": (1, 2), "total": nothing()})
    finished = invoice(total="5.00").model_copy(update={"pages": (4,)})
    first, second = coverage.beside_failed(result(open_end, finished), {3, 5}).invoices
    assert [check.detail for check in first.checks] == [
        "Page 3 couldn't be read, and may belong to this invoice"
    ]
    assert second.checks == ()


@pytest.fixture
def partly(db: Connection, monkeypatch: pytest.MonkeyPatch) -> UUID:
    """The sample, of which page 4 is a scan that OCR can't read."""

    def refuse(image: bytes) -> Any:
        raise JobError("The scan reader didn't answer", retry=False)

    monkeypatch.setattr(ocr, "ask", refuse)
    monkeypatch.setattr(gemini, "ask", lambda request, shape, model=None: answer("normal"))
    document: UUID = add_document(db)
    upload(db, document, (FIXTURES / "sample.pdf").read_bytes())
    worker.run()
    return document


def test_a_file_with_a_failed_page_is_partly_done_and_names_it(
    db: Connection, partly: UUID
) -> None:
    client = TestClient(app)
    file = client.get(f"/documents/{partly}", headers=headers()).json()
    assert (file["status"], file["error"]) == ("done", "Partly done. Page 4 could not be read")

    pages = client.get(f"/documents/{partly}/status", headers=headers()).json()["pages"]
    assert len(pages) == file["page_count"] == 5
    assert {page["page"]: page["outcome"] for page in pages}[4] == "failed"
    assert pages[3]["detail"] == "The scan reader didn't answer"
    assert [page["state"] for page in pages] == ["done", "done", "done", "failed", "done"]


def test_many_failed_pages_are_counted_and_the_first_are_named(db: Connection) -> None:
    def step(job: Job) -> Save:
        if (job.page_number or 0) > 1:
            raise JobError("No", retry=False)
        return lambda db: None

    document = add_document(db)
    add(db, "ana", document, "note", range(1, 14))
    worker.run({"note": step})
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {
        "status": "done",
        "error": "Partly done. 12 of 13 pages could not be read: 2, 3, 4, 5, 6, 7, 8, 9, 10, 11 "
        "and more",
    }


def test_the_sample_leaves_no_row_out() -> None:
    words = pdf.read_page(FIXTURES / "sample.pdf", 1).words
    text = answer("normal").text or ""
    (one,) = read_page(PageReply.model_validate_json(text), words, 1)
    assert one.rows.result == "pass"


def test_a_page_of_rows_alone_is_not_called_irrelevant() -> None:
    rows = printed((((0.1, "Copy paper"), (0.8, "840.00")), ((0.1, "Envelopes"), (0.8, "320.00"))))
    fee = printed((((0.1, "Parking now costs"), (0.4, "12.50"), (0.5, "a day")),))
    none = DocumentResult(schema_version=1, invoices=())

    seen = {
        1: SeenPage(rows, is_scan=False, has_text=True),
        2: SeenPage(fee, is_scan=False, has_text=True),
    }
    assert [one.state for one in coverage.pages(2, seen, {}, none)] == ["flagged", "irrelevant"]
