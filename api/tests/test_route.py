import io
from pathlib import Path
from typing import Any

import pytest
from evals.files import every_file
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app import results, worker
from app.db import Connection
from app.extraction import gemini
from app.files import ocr, pdf, route, steps
from app.schema.result import PrintedValue
from tests.test_database import add_document
from tests.test_extraction import said
from tests.test_ocr import reply
from tests.test_pdf import upload

WIDTH, HEIGHT = 600, 800
LINES = ("INVOICE", "Example Works Ltd", "Copy paper 20 at 42.00", "Total due 840.00", "Thank you")


def write(canvas: Canvas, lines: tuple[str, ...] = LINES, mode: int = 0) -> None:
    words = canvas.beginText(60, 700)
    words.setFont("Helvetica", 20)
    words.setTextRenderMode(mode)
    for line in lines:
        words.textLine(line)
    canvas.drawText(words)


def scanned(folder: Path) -> ImageReader:
    """The same page as a picture."""
    path = folder / "clean.pdf"
    canvas = Canvas(str(path), pagesize=(WIDTH, HEIGHT))
    write(canvas)
    canvas.save()
    return ImageReader(Image.open(io.BytesIO(pdf.read_page(path, 1).image)))


WRONG = tuple(line.replace("840.00", "340.00") for line in LINES)


def mixed(folder: Path) -> Path:
    """Digital, scanned, hidden wrong text, wrong text under the picture, and only a footer."""
    path, picture = folder / "mixed.pdf", scanned(folder)
    canvas = Canvas(str(path), pagesize=(WIDTH, HEIGHT))
    write(canvas)
    canvas.showPage()
    canvas.drawImage(picture, 0, 0, WIDTH, HEIGHT)
    canvas.showPage()
    canvas.drawImage(picture, 0, 0, WIDTH, HEIGHT)
    write(canvas, WRONG, mode=3)
    canvas.showPage()
    write(canvas, WRONG)
    canvas.drawImage(picture, 0, 0, WIDTH, HEIGHT)
    canvas.showPage()
    canvas.drawImage(picture, 100, 350, WIDTH / 2, HEIGHT / 2)
    canvas.drawString(60, 20, "Page 5")
    canvas.showPage()
    canvas.showPage()
    canvas.save()
    return path


def test_each_page_of_a_mixed_file_takes_its_own_path(tmp_path: Path) -> None:
    path = mixed(tmp_path)
    chosen = [route.choose(pdf.read_page(path, number)) for number in range(1, 7)]

    assert [one.source for one in chosen] == ["digital", "ocr", "ocr", "ocr", "ocr", "digital"]
    whys = [one.why for one in chosen]
    assert "own text" in whys[0]
    assert "no text" in whys[1]
    # Text that can't be seen isn't read at all.
    assert "no text" in whys[2]
    assert "A picture covers" in whys[3]
    assert "Most of what is printed is missing" in whys[4]
    assert "empty" in whys[5]


def test_letters_that_mean_nothing_are_noticed(tmp_path: Path) -> None:
    page = pdf.read_page(mixed(tmp_path), 1)

    assert page.garbled == 0
    assert route.choose(page.model_copy(update={"garbled": 0.2})).why.endswith("garbled")


@pytest.mark.parametrize(
    "file",
    [one for one in every_file() if one.set == "tuning" and one.path.suffix == ".pdf"],
    ids=lambda one: one.path.name,
)
def test_real_layouts_are_not_mistaken_for_scans(file: Any) -> None:
    for number in range(1, pdf.count_pages(file.path) + 1):
        page = pdf.read_page(file.path, number)
        assert route.choose(page).source == ("digital" if page.words else "ocr"), number


# --- What the AI saw ---------------------------------------------------------------------------


def cell(text: str | None, label: str | None = None) -> dict[str, Any]:
    return {"printed": text, "why_empty": None if text else "not_printed", "label": label}


def seen(total: str) -> gemini.Answer:
    """A reply for a page with nothing on it but a total."""
    import json

    header = ("invoice_number", "invoice_date", "supplier", "customer", "currency", "subtotal")
    invoice = dict.fromkeys((*header, "tax"), cell(None)) | {
        "total": cell(total, "Total due"),
        "columns": dict.fromkeys(("description", "quantity", "unit_price", "amount")),
        "lines": [],
    }
    return gemini.understand(200, said(json.dumps({"invoices": [invoice]})))


def ocr_says(total: str) -> dict[str, Any]:
    """The words of the saved scan, with another total."""
    saved = reply("clean")
    text = saved["document"]["text"]
    assert "$5,000.00" in text
    saved["document"]["text"] = text.replace("$5,000.00", total.rjust(9))
    return saved


@pytest.fixture
def patched(tmp_path: Path) -> bytes:
    """A page whose own text says 340.00, and a small picture over it that says 840.00."""
    path = tmp_path / "patched.pdf"
    canvas = Canvas(str(path), pagesize=(WIDTH, HEIGHT))
    write(canvas, (*LINES[:3], "Total due 340.00", *["Terms and conditions apply here"] * 8))
    canvas.save()
    return path.read_bytes()


def run(db: Connection, data: bytes) -> tuple[Any, dict[str, Any]]:
    document = add_document(db)
    upload(db, document, data)
    worker.run()
    page = db.execute("SELECT text_source, source_reason FROM pages").fetchone()
    assert page
    return results.load(db, document).invoices[0].total, page


def test_when_the_ai_sees_another_total_ocr_settles_it(
    db: Connection, monkeypatch: pytest.MonkeyPatch, patched: bytes
) -> None:
    asked: list[dict[str, Any]] = []

    def ask(request: dict[str, Any], shape: object, model: str | None = None) -> gemini.Answer:
        if model == gemini.MODEL:
            asked.append(request)
        return seen("840.00")

    monkeypatch.setattr(gemini, "ask", ask)
    monkeypatch.setattr(ocr, "ask", lambda image: ocr_says("840.00"))

    total, page = run(db, patched)

    assert (page["text_source"], page["source_reason"]) == route.DISAGREES
    assert len(asked) == 2
    assert isinstance(total, PrintedValue)
    assert total.printed == "840.00"


def test_the_hidden_total_never_wins_when_ocr_is_not_available(
    db: Connection, monkeypatch: pytest.MonkeyPatch, patched: bytes
) -> None:
    monkeypatch.setattr(gemini, "ask", lambda request, shape, model=None: seen("840.00"))

    total, page = run(db, patched)

    assert page["text_source"] == "digital"
    assert "couldn't settle it" in page["source_reason"]
    assert (total.kind, total.status) == ("empty", "needs_review")
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {"status": "done", "error": None}


def test_a_page_that_agrees_is_not_scanned(
    db: Connection, monkeypatch: pytest.MonkeyPatch, patched: bytes
) -> None:
    monkeypatch.setattr(gemini, "ask", lambda request, shape, model=None: seen("340.00"))
    run(db, patched)

    kinds = db.execute("SELECT DISTINCT kind FROM jobs ORDER BY kind").fetchall()
    assert steps.SCAN not in [row["kind"] for row in kinds]
