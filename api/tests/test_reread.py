"""A second reading may only replace a value that the page itself confirms."""

import json
from datetime import timedelta
from io import BytesIO
from typing import Any
from uuid import UUID

import pypdfium2 as pdfium
import pytest

from app import results, worker
from app.db import Connection
from app.extraction import gemini, reread
from app.extraction.assemble import ReadPage, assemble
from app.extraction.reply import PageReply
from app.jobs import limits
from app.schema.result import Invoice
from app.settings import ROOT, get_settings
from tests import test_layout
from tests.test_database import add_document
from tests.test_evidence import PAGE, RIGHT, ROWS, copied, printed, problem, swapped
from tests.test_pdf import upload
from tests.test_route import cell

TEXT = " ".join(word.text for word in printed())


def reply(rows: Any = ROWS, **header: Any) -> PageReply:
    return copied(rows, None, RIGHT | header)


def together(first: PageReply, *others: PageReply, page: Any = PAGE) -> Invoice:
    words = printed(page)
    text = " ".join(word.text for word in words)
    (invoice,) = assemble([ReadPage(1, text, words, first, others)]).invoices
    return invoice


def says(value: Any) -> str | None:
    text: str | None = value.printed
    return text


# --- What is taken from another reading ---------------------------------------------------------


def test_a_value_the_page_confirms_replaces_a_wrong_one() -> None:
    invoice = together(reply(total="1,400.00"), reply())

    assert says(invoice.total) == "1,250.00"
    assert invoice.total.status == "confirmed"


def test_a_confirmed_value_is_never_replaced() -> None:
    invoice = together(reply(), reply(total="1,400.00", invoice_date="14 April 2026"))

    assert says(invoice.total) == "1,250.00"
    assert says(invoice.invoice_date) == "14 March 2026"


def test_a_number_that_only_makes_the_maths_work_is_not_taken() -> None:
    page = swapped("1,250.00", "1,520.00")
    invoice = together(reply(total="1,520.00"), reply(), page=page)

    assert says(invoice.total) == "1,520.00"
    assert problem(invoice.total, "total_adds_up")


def test_a_reading_that_saw_nothing_does_not_delete_a_value() -> None:
    """The first saw a name that isn't in the text, such as handwriting. A receipt often has no
    customer, but here somebody must look."""
    page = test_layout.SHOP + test_layout.rows() + test_layout.END
    first, second = test_layout.reply(customer="Ana Example"), test_layout.reply()

    assert together(second, page=page).customer.status == "confirmed"
    customer = together(first, second, page=page).customer
    assert says(customer) == "Ana Example"
    assert customer.status == "needs_review"


def test_a_line_that_was_left_out_is_taken() -> None:
    invoice = together(reply(ROWS[:1]), reply())

    assert isinstance(invoice.line_items, tuple)
    assert [says(line.amount) for line in invoice.line_items] == ["840.00", "320.00"]


def test_an_extra_line_that_is_not_on_the_page_is_not_taken() -> None:
    made_up = ("Pens", "1", "9.99", "9.99")
    invoice = together(reply(ROWS[:1]), reply((*ROWS, made_up)))

    assert isinstance(invoice.line_items, tuple)
    assert len(invoice.line_items) == 1


def test_an_invoice_that_was_overlooked_is_taken() -> None:
    assert says(together(PageReply(invoices=()), reply()).total) == "1,250.00"


# --- When the document itself is wrong ----------------------------------------------------------


def inconsistent(invoice: Invoice) -> bool:
    return any(one.name == "inconsistent" and one.result == "fail" for one in invoice.checks)


def test_two_readings_that_agree_blame_the_document() -> None:
    page = swapped("1,250.00", "1,520.00")
    wrong = reply(total="1,520.00")

    assert inconsistent(together(wrong, wrong, page=page))
    assert not inconsistent(together(wrong, page=page))
    assert not inconsistent(together(wrong, reply(total="1,400.00"), page=page))
    assert not inconsistent(together(reply(), reply()))


# --- From a file to a saved result --------------------------------------------------------------


def receipt(amount: str = "13.50", total: str = "26.00") -> PageReply:
    header = dict.fromkeys(RIGHT) | {
        "invoice_date": "30 Mar 2026",
        "supplier": "Corner Cafe",
        "currency": "$",
        "total": total,
    }
    rows = (("Flat white", "3", None, amount), ("Banana bread", "2", None, "10.50"))
    whole = copied(rows, None, header).model_dump()
    whole["invoices"][0]["total"] = cell(total, "TOTAL")
    return PageReply.model_validate(whole)


type Asked = list[tuple[str, dict[str, Any]]]


@pytest.fixture
def replies(monkeypatch: pytest.MonkeyPatch) -> dict[str, PageReply | gemini.Answer]:
    """What each model answers. The tests change it."""
    return {
        gemini.MODEL: receipt(),
        reread.SECOND: receipt(),
        reread.HARDEST: receipt(),
    }


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch, replies: dict[str, PageReply | gemini.Answer]) -> Asked:
    requests: Asked = []

    def ask(request: dict[str, Any], shape: object, model: str | None = None) -> gemini.Answer:
        name = model or gemini.MODEL
        requests.append((name, request))
        found = replies[name]
        if isinstance(found, gemini.Answer):
            return found
        text = found.model_dump_json()
        content = {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
        return gemini.understand(200, content)

    monkeypatch.setattr(gemini, "ask", ask)
    monkeypatch.setattr("app.jobs.queue.WAITS", (timedelta(0),) * 3)
    return requests


@pytest.fixture
def document(db: Connection) -> UUID:
    """The receipt whose printed total is wrong, as a file of its own."""
    whole, alone = pdfium.PdfDocument(ROOT / "fixtures" / "sample.pdf"), pdfium.PdfDocument.new()
    alone.import_pages(whole, [4])
    saved = BytesIO()
    alone.save(saved)
    document = add_document(db)
    upload(db, document, saved.getvalue())
    return document


def result(db: Connection, document: UUID) -> Invoice:
    found = results.load(db, document)
    assert found
    (invoice,) = found.invoices
    return invoice


def test_a_wrong_printed_total_stays_wrong(db: Connection, document: UUID, asked: Asked) -> None:
    worker.run()

    invoice = result(db, document)
    assert says(invoice.total) == "26.00"
    assert invoice.total.status == "needs_review"
    assert inconsistent(invoice)
    # Both readings agree, so the strongest model has nothing to settle.
    assert [model for model, _ in asked] == [gemini.MODEL, reread.SECOND]


def test_the_second_model_is_not_told_anything(
    db: Connection, document: UUID, asked: Asked, replies: dict[str, Any]
) -> None:
    # Values that aren't printed anywhere, so finding them would mean that they were passed on.
    replies[gemini.MODEL] = receipt(amount="77.31", total="88.42")
    replies[reread.SECOND] = receipt(amount="66.53")
    worker.run()

    first, second, third = asked
    assert [first[0], second[0], third[0]] == [gemini.MODEL, reread.SECOND, reread.HARDEST]
    # The very same request, so there is no room for a hint.
    assert second[1] == first[1]
    assert third[1]["contents"] == first[1]["contents"]
    assert third[1]["systemInstruction"] == first[1]["systemInstruction"]
    for _, request in asked:
        sent = json.dumps(request)
        for hint in ("77.31", "88.42", "66.53", "adds_up", "on_page", "needs_review", "fail"):
            assert hint not in sent


def test_every_reading_is_kept(
    db: Connection, document: UUID, asked: Asked, replies: dict[str, Any]
) -> None:
    replies[reread.SECOND] = receipt(total="24.00")
    worker.run()

    kept = db.execute("SELECT model, reply FROM ai_calls ORDER BY created_at").fetchall()
    assert [one["model"] for one in kept] == [gemini.MODEL, reread.SECOND, reread.HARDEST]
    assert "24.00" in kept[1]["reply"]
    assert says(result(db, document).total) == "26.00"


def test_no_readings_left_today_means_a_person_looks(
    db: Connection, document: UUID, asked: Asked, replies: dict[str, Any]
) -> None:
    a_day = get_settings().ai_limits[reread.HARDEST][1]
    for _ in range(a_day):
        assert limits.reserve(reread.HARDEST, limits.day(), a_day)
    replies[reread.SECOND] = receipt(total="24.00")
    worker.run()

    assert reread.HARDEST not in [model for model, _ in asked]
    assert result(db, document).total.status == "needs_review"
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {"status": "done", "error": None}


def test_a_second_reading_that_fails_loses_nothing(
    db: Connection, document: UUID, asked: Asked, replies: dict[str, Any]
) -> None:
    replies[reread.SECOND] = gemini.understand(503, {})
    worker.run()

    assert says(result(db, document).total) == "26.00"
    assert [model for model, _ in asked].count(reread.SECOND) == 4
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {"status": "done", "error": None}
