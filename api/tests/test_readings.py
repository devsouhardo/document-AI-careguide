"""Two separate readings of a scan: the AI's, from the picture alone, and OCR's."""

import json
from typing import Any

import pytest

from app import results, worker
from app.checks import readings
from app.db import Connection
from app.extraction import gemini
from app.extraction.interpret import interpret
from app.extraction.places import Places
from app.extraction.reply import PageReply
from app.files import ocr
from app.files.page import Word
from app.schema.result import LINE, Box, Check, Invoice
from tests.test_ocr import add_picture, picture
from tests.test_route import cell, ocr_says, seen

ROWS = (
    ("Invoice no. A-17",),
    ("Description", "Qty", "Unit price", "Amount"),
    ("Desk lamp", "3", "1,050.00", "3,150.00"),
    ("Bookshelf", "2", "400.00", "800.00"),
    ("Total due", "3,950.00"),
)
COLUMNS = (0.1, 0.4, 0.55, 0.75)


def words(tilt: float = 0, sure: float | None = 0.98, **changes: str) -> list[Word]:
    """The rows as OCR gives them. `changes` says what it read instead, by row and column."""
    found = []
    for number, row in enumerate(ROWS):
        for column, text in enumerate(row):
            shown = changes.get(f"r{number}c{column}", text)
            left = COLUMNS[column]
            for part in shown.split():
                right = left + 0.012 * len(part)
                top = 0.2 + number * 0.05 + tilt * left
                box = Box(left=left, top=top, right=right, bottom=top + 0.02)
                found.append(Word(text=part, box=box, confidence=sure))
                left = right + 0.01
    return found


def reply(**changes: str) -> PageReply:
    """What the AI copied from the picture, which is right unless it is changed."""
    lines = [
        dict(zip(("description", "quantity", "unit_price", "amount"), map(cell, row), strict=True))
        for row in ROWS[2:4]
    ]
    for line in lines:
        for one in line.values():
            del one["label"]
    if "amount" in changes:
        lines[0]["amount"]["printed"] = changes["amount"]
    invoice = dict.fromkeys(
        ("invoice_date", "supplier", "customer", "currency", "subtotal", "tax"), cell(None)
    )
    whole = invoice | {
        "invoice_number": cell("A-17", "Invoice no."),
        "total": cell(changes.get("total", "3,950.00"), "Total due"),
        "columns": dict(
            zip(("description", "quantity", "unit_price", "amount"), ROWS[1], strict=True)
        ),
        "lines": lines,
    }
    return PageReply.model_validate({"invoices": [whole]})


def read(copied: PageReply, printed: list[Word]) -> Invoice:
    (invoice,) = interpret(copied, printed, 1)
    return invoice


def checks(invoice: Invoice) -> dict[str, tuple[Check, ...]]:
    found = {"number": invoice.invoice_number, "total": invoice.total}
    assert isinstance(invoice.line_items, tuple)
    for number, line in enumerate(invoice.line_items):
        found |= {f"{number}.{name}": getattr(line, name) for name in LINE}
    return {
        name: tuple(one for one in getattr(value, "checks", ()) if one.name == readings.NAME)
        for name, value in found.items()
    }


def failed(invoice: Invoice) -> dict[str, str | None]:
    return {
        name: check.detail
        for name, some in checks(invoice).items()
        for check in some
        if check.result == "fail"
    }


@pytest.mark.parametrize("tilt", [0, 0.06, -0.06])
def test_readings_that_agree_pass_even_on_a_tilted_page(tilt: float) -> None:
    invoice = read(reply(), words(tilt))

    assert failed(invoice) == {}
    # It proves that the text was read right, not that it is the right text for this field.
    every = [one for some in checks(invoice).values() for one in some]
    assert {(one.result, one.confirms) for one in every} == {("pass", False)}
    # The labels and headings are still found on a tilted page, and they do prove that.
    assert invoice.total.status == "confirmed"
    assert isinstance(invoice.line_items, tuple)
    assert {getattr(line, name).status for line in invoice.line_items for name in LINE} == {
        "confirmed"
    }


def test_a_misread_digit_is_flagged_with_both_readings() -> None:
    invoice = read(reply(amount="8,150.00"), words())

    assert failed(invoice) == {"0.amount": "The AI read 8,150.00, but OCR read 3,150.00"}
    assert isinstance(invoice.line_items, tuple)
    amount: Any = invoice.line_items[0].amount
    # The reviewer sees the spot, and the value isn't thrown away: OCR may be the wrong one.
    assert (amount.printed, amount.status) == ("8,150.00", "needs_review")
    assert amount.place.box.left == pytest.approx(0.75)


def test_it_does_not_matter_who_misread_it() -> None:
    invoice = read(reply(), words(r4c1="3,350.00"))

    assert failed(invoice) == {"total": "The AI read 3,950.00, but OCR read 3,350.00"}


def test_the_same_text_elsewhere_on_the_page_does_not_help() -> None:
    # The AI's wrong amount for the first line is printed too, but in the row below.
    invoice = read(reply(amount="800.00"), words())

    assert failed(invoice) == {"0.amount": "The AI read 800.00, but OCR read 3,150.00"}


def test_text_that_ocr_missed_is_flagged() -> None:
    invoice = read(reply(), words(r4c1="."))

    assert failed(invoice) == {"total": "The AI read 3,950.00, but OCR didn't find that here"}


def test_the_same_reading_twice_is_not_enough_when_ocr_is_unsure() -> None:
    unsure = [
        word.model_copy(update={"confidence": 0.61}) if word.text == "3,150.00" else word
        for word in words()
    ]
    assert failed(read(reply(), unsure)) == {
        "0.amount": "The AI and OCR both read 3,150.00, but OCR is only 61% sure"
    }


def test_a_digital_page_has_exact_text_and_nothing_to_compare() -> None:
    assert set(checks(read(reply(), words(sure=None))).values()) == {()}


def test_an_empty_page_has_no_slope() -> None:
    assert Places([]).slope == 0


def test_a_scan_is_sent_as_a_picture_and_never_with_the_ocr_text(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[dict[str, Any]] = []

    def ask(request: dict[str, Any], shape: object, model: str | None = None) -> gemini.Answer:
        if model == gemini.MODEL:
            asked.append(request)
        return seen("8,150.00")

    monkeypatch.setattr(gemini, "ask", ask)
    monkeypatch.setattr(ocr, "ask", lambda image: ocr_says("3,150.00"))
    document = add_picture(db, picture())
    worker.run()

    (request,) = asked
    parts = request["contents"][0]["parts"]
    assert [list(part) for part in parts] == [["inlineData", "mediaResolution"]]
    page = db.execute("SELECT text FROM pages").fetchone()
    assert page
    sent = json.dumps(request)
    assert "3,150.00" in page["text"]
    assert not [word for word in page["text"].split() if len(word) > 7 and word in sent]

    total: Any = results.load(db, document).invoices[0].total
    assert (total.printed, total.status) == ("8,150.00", "needs_review")
    assert [check.detail for check in total.checks if check.name == readings.NAME] == [
        "The AI read 8,150.00, but OCR read 3,150.00"
    ]
    call = db.execute("SELECT prompt_version FROM ai_calls").fetchone()
    assert call == {"prompt_version": gemini.SCAN_PROMPT}


def test_both_prompts_ask_for_the_same_fields() -> None:
    digital, scan = (gemini.prompt(name).split("Return one entry", 1)[1] for name in PROMPTS)
    assert digital == scan


PROMPTS = (gemini.PROMPT, gemini.SCAN_PROMPT)
