import io
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

from app import worker
from app.db import Connection
from app.files import inspect, pdf, steps
from app.files.page import WORDS, PageContent, UnreadableFile
from app.jobs import Step, add
from app.settings import ROOT
from app.storage import bucket, folder
from tests.test_database import add_document

WIDTH, HEIGHT = 600, 800


def make(path: Path, pages: int = 1, rotation: int = 0, **options: object) -> Path:
    """A page with TOTAL in its top left and 950.00 in its bottom right, before rotation."""
    canvas = Canvas(str(path), pagesize=(WIDTH, HEIGHT), **options)
    for number in range(1, pages + 1):
        canvas.setFont("Helvetica", 20)
        canvas.drawString(60, 720, "TOTAL due")
        canvas.drawString(60, 400, f"Page {number}")
        canvas.drawString(480, 80, "950.00")
        canvas.showPage()
    canvas.save()
    if rotation:
        # Reportlab also swaps the page's sides when it rotates, which would hide the text.
        with pdfium.PdfDocument(path.read_bytes()) as document:
            document[0].set_rotation(rotation)
            document.save(path)
    return path


def center(page: PageContent, text: str) -> tuple[float, float]:
    [box] = [word.box for word in page.words if word.text == text]
    return (box.left + box.right) / 2, (box.top + box.bottom) / 2


# Where each word appears once the page is turned clockwise.
@pytest.mark.parametrize(
    ("rotation", "total", "amount"),
    [
        (0, (0.15, 0.09), (0.85, 0.89)),
        (90, (0.91, 0.15), (0.11, 0.85)),
        (180, (0.85, 0.91), (0.15, 0.11)),
        (270, (0.09, 0.85), (0.89, 0.15)),
    ],
)
def test_known_words_are_at_their_known_places(
    tmp_path: Path, rotation: int, total: tuple[float, float], amount: tuple[float, float]
) -> None:
    page = pdf.read_page(make(tmp_path / "a.pdf", rotation=rotation), 1)

    assert center(page, "TOTAL") == pytest.approx(total, abs=0.02)
    assert center(page, "950.00") == pytest.approx(amount, abs=0.02)
    assert (page.width > page.height) == (rotation in (90, 270))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_words_box_covers_its_ink_in_the_picture(tmp_path: Path, rotation: int) -> None:
    page = pdf.read_page(make(tmp_path / "a.pdf", rotation=rotation), 1)
    picture = Image.open(io.BytesIO(page.image)).convert("L").point(lambda v: 255 * (v < 128))

    for word in page.words:
        box = word.box
        edges = (
            int(box.left * picture.width) - 2,
            int(box.top * picture.height) - 2,
            int(box.right * picture.width) + 2,
            int(box.bottom * picture.height) + 2,
        )
        assert picture.crop(edges).getbbox(), f"no ink under {word.text}"
        picture.paste(0, edges)
    assert picture.getbbox() is None, "ink outside every box"


def test_text_keeps_its_lines(tmp_path: Path) -> None:
    assert pdf.read_page(make(tmp_path / "a.pdf"), 1).text.splitlines() == [
        "TOTAL due",
        "Page 1",
        "950.00",
    ]


def test_a_cropped_page_is_measured_as_displayed(tmp_path: Path) -> None:
    canvas = Canvas(str(tmp_path / "a.pdf"), pagesize=(WIDTH, HEIGHT))
    canvas.setCropBox((300, 0, 600, 400))
    canvas.drawString(20, 700, "hidden")
    canvas.drawString(450, 200, "shown")
    canvas.save()

    page = pdf.read_page(tmp_path / "a.pdf", 1)

    assert [word.text for word in page.words] == ["shown"]
    assert center(page, "shown") == pytest.approx((0.55, 0.49), abs=0.03)


def test_a_page_without_text_is_empty(tmp_path: Path) -> None:
    canvas = Canvas(str(tmp_path / "a.pdf"))
    canvas.showPage()
    canvas.save()
    page = pdf.read_page(tmp_path / "a.pdf", 1)

    assert (page.text, page.words) == ("", ())


def test_a_huge_page_makes_a_small_picture(tmp_path: Path) -> None:
    canvas = Canvas(str(tmp_path / "a.pdf"), pagesize=(200_000, 100_000))
    canvas.drawString(10, 10, "x")
    canvas.save()

    assert Image.open(io.BytesIO(pdf.read_page(tmp_path / "a.pdf", 1).image)).size == (2200, 1100)


def test_locked_and_damaged_files_say_so(tmp_path: Path) -> None:
    locked = make(tmp_path / "locked.pdf", encrypt=StandardEncryption("secret"))
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes(b"%PDF-1.7 nothing more")

    with pytest.raises(UnreadableFile, match="locked with a password"):
        pdf.count_pages(locked)
    with pytest.raises(UnreadableFile, match="damaged"):
        pdf.count_pages(damaged)


READ_ALL = """
import resource, sys
from pathlib import Path
from app.files import pdf

pdf.LONGEST_SIDE = 300  # Smaller pictures, so that 1,000 of them take seconds
path = Path(sys.argv[1])
peaks = []
for number in range(1, pdf.count_pages(path) + 1):
    page = pdf.read_page(path, number)
    assert f"Page {number}" in page.text
    if number in (100, 1000):
        peaks.append(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
print(*peaks)
"""


def test_a_thousand_pages_need_no_more_memory_than_a_hundred(tmp_path: Path) -> None:
    path = make(tmp_path / "long.pdf", pages=1000)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", READ_ALL, str(path)],
        cwd=ROOT / "api",
        capture_output=True,
        text=True,
        check=True,
    )
    after_100, after_1000 = map(int, done.stdout.split())
    unit = 1024 if sys.platform != "darwin" else 1024 * 1024

    assert (after_1000 - after_100) / unit < 10, "megabytes grown over 900 pages"


def upload(db: Connection, document: UUID, data: bytes, owner: str = "ana") -> None:
    key = f"{folder(document)}original"
    db.execute("UPDATE documents SET storage_key = %s WHERE id = %s", [key, document])
    bucket().blob(key).upload_from_string(data)
    add(db, owner, document, steps.OPEN)


def test_an_uploaded_file_becomes_pages(db: Connection, tmp_path: Path) -> None:
    document = add_document(db)
    upload(db, document, make(tmp_path / "a.pdf", pages=3).read_bytes())

    later: dict[str, Step] = dict.fromkeys(
        (steps.EXTRACT, steps.BUILD), lambda job: lambda db: None
    )
    assert worker.run({steps.OPEN: steps.open_file, steps.READ: steps.read_page} | later) == 8
    row = db.execute("SELECT status, page_count, error FROM documents").fetchone()
    assert row == {"status": "done", "page_count": 3, "error": None}
    pages = db.execute("SELECT * FROM pages ORDER BY page_number").fetchall()
    assert [page["text"].splitlines()[1] for page in pages] == ["Page 1", "Page 2", "Page 3"]
    assert {page["text_source"] for page in pages} == {"digital"}

    words = WORDS.validate_json(bucket().blob(steps.words_key(document, 2)).download_as_bytes())
    assert [word.text for word in words] == ["TOTAL", "due", "Page", "2", "950.00"]
    image = bucket().blob(steps.image_key(document, 2)).download_as_bytes()
    assert Image.open(io.BytesIO(image)).format == "WEBP"


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"not a pdf", "This file is damaged, or isn't a PDF"),
        (b"", "This file is empty"),
        (None, "The uploaded file is missing"),
    ],
)
def test_a_bad_file_fails_once_with_a_reason(
    db: Connection, data: bytes | None, reason: str
) -> None:
    document = add_document(db)
    if data is None:
        add(db, "ana", document, steps.OPEN)
    else:
        upload(db, document, data)

    assert worker.run() == 0
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {"status": "failed", "error": reason}
    assert db.execute("SELECT attempts FROM jobs").fetchone() == {"attempts": 1}


def test_a_file_with_too_many_pages_is_refused(
    db: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inspect, "MOST_PAGES", 2)
    upload(db, add_document(db), make(tmp_path / "a.pdf", pages=3).read_bytes())

    assert worker.run() == 0
    row = db.execute("SELECT error FROM documents").fetchone()
    assert row == {"error": "This file is too large. The most is 2 pages"}
