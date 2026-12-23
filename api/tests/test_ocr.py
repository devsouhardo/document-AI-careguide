import io
import json
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import google.auth
import pytest
from evals.files import every_file
from evals.score import HEADER, shows
from PIL import Image

from app import worker
from app.db import Connection
from app.files import ocr, pictures, steps
from app.files.page import WORDS, PageContent, UnreadableFile, Word
from app.jobs import JobError, Step, limits, queue
from app.settings import get_settings
from app.storage import bucket
from tests.test_database import add_document
from tests.test_extraction import FIXTURES
from tests.test_pdf import upload

REPLIES = Path(__file__).parent / "replies"
LATER: dict[str, Step] = dict.fromkeys((steps.EXTRACT, steps.BUILD), lambda job: lambda db: None)
READING: dict[str, Step] = {steps.OPEN: steps.open_file, steps.READ: steps.read_page} | LATER


def reply(name: str) -> dict[str, Any]:
    """What Document AI really sent, without its copy of the picture."""
    saved: dict[str, Any] = json.loads((REPLIES / f"ocr-{name}.json").read_text())
    return saved


def picture(width: int = 400, height: int = 600, kind: str = "JPEG", **options: Any) -> bytes:
    """A white page with a black mark in its top left corner."""
    page = Image.new("RGB", (width, height), "white")
    page.paste("black", (0, 0, width // 4, height // 4))
    file = io.BytesIO()
    page.save(file, kind, **options)
    return file.getvalue()


def page(width: int, height: int) -> PageContent:
    file = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(file, "WEBP")
    points = pictures.POINTS_PER_DOT
    return PageContent(
        text="", words=(), width=width * points, height=height * points, image=file.getvalue()
    )


def find(words: tuple[Word, ...], text: str) -> Word:
    [word] = [word for word in words if word.text == text]
    return word


# --- Saved replies -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "file", "size"),
    [
        ("clean", "consulting-scan.pdf", (1653, 2339)),
        ("tilted", "consulting-scan.pdf", (1963, 2547)),
        ("photo", "cord-15.jpg", (864, 1296)),
    ],
)
def test_a_scan_becomes_words_with_places(name: str, file: str, size: tuple[int, int]) -> None:
    found = ocr.understand(reply(name), page(*size))

    assert found.source == "ocr"
    assert found.quality
    assert found.quality > 0.9
    assert found.words
    assert all(word.confidence is not None for word in found.words)
    if name != "photo":
        [label] = [one.label() for one in every_file() if one.path.name == file]
        for field in HEADER:
            value = getattr(label.invoices[0], field)
            assert value is None or field == "currency" or shows(found.text, value), field


def test_pieces_without_a_space_are_one_word() -> None:
    words = ocr.understand(reply("clean"), page(1653, 2339)).words

    assert find(words, "INV-2024-001").box.left < find(words, "INV-2024-001").box.right
    assert find(words, "$5,000.00")
    assert [word.text for word in words[:3]] == ["#", "INVOICE", "Company:"]


def test_a_tilted_scan_is_straightened_and_its_words_lie_flat() -> None:
    sent = page(1963, 2547)
    found = ocr.understand(reply("tilted"), sent)
    company, name = find(found.words, "Company:"), find(found.words, "TechCorp")

    # Google's picture is larger, because the turned page needs more room.
    assert Image.open(io.BytesIO(found.image)).size == (2288, 2788)
    assert found.width / sent.width == pytest.approx(2288 / 1963)
    assert found.height / sent.height == pytest.approx(2788 / 2547)
    assert company.box.top == pytest.approx(name.box.top, abs=0.003)


def test_a_photo_keeps_its_picture_and_its_doubts() -> None:
    sent = page(864, 1296)
    found = ocr.understand(reply("photo"), sent)

    assert found.image == sent.image
    assert find(found.words, "70,000").box.left > 0.5
    assert min(word.confidence or 0 for word in found.words) < 0.9


def test_a_blank_page_has_no_words() -> None:
    found = ocr.understand(reply("blank"), page(850, 1100))

    assert (found.text, found.words) == ("", ())


def test_a_missing_confidence_is_none_at_all() -> None:
    unsure = reply("photo")
    del unsure["document"]["pages"][0]["tokens"][0]["layout"]["confidence"]

    assert ocr.understand(unsure, page(864, 1296)).words[0].confidence == 0


# --- Pictures ----------------------------------------------------------------------------------


def saved(folder: Path, data: bytes) -> Path:
    path = folder / "picture"
    path.write_bytes(data)
    return path


def dark(image: bytes, across: float, down: float) -> bool:
    shown = Image.open(io.BytesIO(image)).convert("L")
    level = shown.getpixel((int(shown.width * across), int(shown.height * down)))
    assert isinstance(level, int)
    return level < 128


def test_a_photo_is_turned_the_right_way_up(tmp_path: Path) -> None:
    turned = Image.Exif()
    turned[0x0112] = 6  # Turn a quarter clockwise to see it as it was taken
    path = saved(tmp_path, picture(exif=turned))

    found = pictures.read_page(path, 1)

    assert found.width > found.height
    assert dark(found.image, 0.9, 0.1)
    assert not dark(found.image, 0.1, 0.1)


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_a_large_photo_is_made_smaller_and_still_turned(tmp_path: Path, kind: str) -> None:
    turned = Image.Exif()
    turned[0x0112] = 6
    large = Image.new("RGB", (4000, 6000), "white")
    large.paste("black", (0, 0, 1000, 1000))
    file = io.BytesIO()
    large.save(file, kind, exif=turned)

    found = pictures.read_page(saved(tmp_path, file.getvalue()), 1)

    width, height = Image.open(io.BytesIO(found.image)).size
    assert pictures.MOST_DOTS * 0.98 < width * height <= pictures.MOST_DOTS
    assert width / height == pytest.approx(1.5, abs=0.01)
    assert dark(found.image, 0.95, 0.05)
    assert not dark(found.image, 0.05, 0.05)


def test_every_page_of_a_tiff_is_read(tmp_path: Path) -> None:
    file = io.BytesIO()
    sizes = [(300, 200), (200, 300), (100, 100)]
    first, *rest = [Image.new("1", size, 1) for size in sizes]
    first.save(file, "TIFF", save_all=True, append_images=rest, compression="group4")
    path = saved(tmp_path, file.getvalue())

    assert pictures.count_pages(path) == 3
    found = [pictures.read_page(path, number) for number in (1, 2, 3)]
    assert [Image.open(io.BytesIO(one.image)).size for one in found] == sizes


def test_nothing_turns_black_or_white_by_accident(tmp_path: Path) -> None:
    clear = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    clear.paste((0, 0, 0, 255), (0, 0, 50, 50))
    levels = [2_000 if max(x, y) < 50 else 60_000 for y in range(100) for x in range(100)]
    grey = b"".join(level.to_bytes(2, "little") for level in levels)
    deep = Image.frombytes("I;16", (100, 100), grey)
    for one in (clear, deep):
        file = io.BytesIO()
        one.save(file, "PNG")
        found = pictures.read_page(saved(tmp_path, file.getvalue()), 1).image
        assert dark(found, 0.2, 0.2)
        assert not dark(found, 0.8, 0.8)


def test_a_long_receipt_stays_wide_enough_to_read(tmp_path: Path) -> None:
    found = pictures.read_page(saved(tmp_path, picture(1200, 7200)), 1)
    size = Image.open(io.BytesIO(found.image)).size

    assert size[0] > 850
    assert size[0] * size[1] <= pictures.MOST_DOTS


@pytest.mark.parametrize("data", [b"", b"not a picture", picture()[:300]])
def test_a_damaged_picture_says_so(tmp_path: Path, data: bytes) -> None:
    path = saved(tmp_path, data)
    with pytest.raises(UnreadableFile, match="damaged"):
        pictures.count_pages(path)
        pictures.read_page(path, 1)


# --- From a file to pages ----------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Answer every picture with the saved photo. Keeps the pictures."""
    images: list[bytes] = []

    def ask(image: bytes) -> dict[str, Any]:
        images.append(image)
        return reply("photo")

    monkeypatch.setattr(ocr, "ask", ask)
    return images


def add_picture(db: Connection, data: bytes, owner: str = "ana") -> UUID:
    document = add_document(db, owner)
    db.execute("UPDATE documents SET content_type = 'image/jpeg' WHERE id = %s", [document])
    upload(db, document, data, owner)
    return document


def documents(db: Connection) -> list[dict[str, Any]]:
    return db.execute("SELECT status, error FROM documents ORDER BY created_at").fetchall()


def test_a_photo_becomes_a_page(db: Connection, sent: list[bytes]) -> None:
    document = add_picture(db, picture())
    worker.run(READING)

    row = db.execute("SELECT text, text_source, quality FROM pages").fetchone()
    assert row
    assert "BLACK SAKURA" in row["text"]
    assert (row["text_source"], row["quality"] > 0.9) == ("ocr", True)
    words = WORDS.validate_json(bucket().blob(steps.words_key(document, 1)).download_as_bytes())
    assert find(words, "70,000").confidence
    assert documents(db) == [{"status": "done", "error": None}]


def test_only_the_scanned_page_of_a_pdf_is_sent(db: Connection, sent: list[bytes]) -> None:
    upload(db, add_document(db), (FIXTURES / "sample.pdf").read_bytes())
    worker.run(READING)

    rows = db.execute("SELECT text_source FROM pages ORDER BY page_number").fetchall()
    assert [row["text_source"] for row in rows] == ["digital"] * 3 + ["ocr", "digital"]
    assert len(sent) == 1


def test_a_picture_is_never_sent_twice(db: Connection, sent: list[bytes]) -> None:
    add_picture(db, picture())
    worker.run(READING)
    add_picture(db, picture())
    worker.run(READING)

    assert len(sent) == 1
    pages = db.execute("SELECT text, quality FROM pages").fetchall()
    assert pages[0] == pages[1]
    # What one person had read says nothing to another.
    add_picture(db, picture(), owner="ben")
    worker.run(READING)
    assert len(sent) == 2


def test_an_empty_page_is_not_sent(db: Connection, sent: list[bytes]) -> None:
    file = io.BytesIO()
    Image.new("RGB", (400, 600), "white").save(file, "JPEG")
    add_picture(db, file.getvalue())
    worker.run()

    assert sent == []
    assert documents(db) == [{"status": "done", "error": None}]


def test_at_the_limit_nothing_is_sent_and_the_page_says_why(
    db: Connection, sent: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ocr_pages_a_month", 1)
    add_picture(db, picture())
    add_picture(db, picture(500))
    worker.run(READING)

    assert len(sent) == 1
    # Checking the result fails too: this worker has no such step.
    [row] = db.execute(
        "SELECT error, attempts FROM jobs WHERE status = 'failed' AND kind = 'read_page'"
    ).fetchall()
    assert "This month's limit" in row["error"]
    assert row["attempts"] == 1


def test_workers_together_never_pass_the_limit(db: Connection) -> None:
    taken: list[bool] = []
    ready = threading.Barrier(8)

    def take() -> None:
        ready.wait()
        for _ in range(5):
            taken.append(limits.reserve("ocr", "2026-12", 25))

    threads = [threading.Thread(target=take) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert taken.count(True) == 25
    assert db.execute("SELECT used FROM usage_counts").fetchone() == {"used": 25}
    assert limits.reserve("ocr", "2027-01", 25)
    assert not limits.reserve("another", "2026-12", 0)


def test_when_the_service_is_down_only_its_page_fails(
    db: Connection, monkeypatch: pytest.MonkeyPatch, no_waiting: None
) -> None:
    tries: list[bytes] = []

    def down(image: bytes) -> dict[str, Any]:
        tries.append(image)
        raise JobError("The service that reads scans didn't answer", retry=True)

    monkeypatch.setattr(ocr, "ask", down)
    upload(db, add_document(db), (FIXTURES / "sample.pdf").read_bytes())
    worker.run(READING)

    assert len(tries) == 4
    assert documents(db) == [{"status": "done", "error": "Partly done. Page 4 could not be read"}]


@pytest.mark.parametrize(("status", "retry"), [(503, True), (429, True), (400, False)])
def test_failures_worth_retrying(
    monkeypatch: pytest.MonkeyPatch, status: int, retry: bool, real_ask: Callable[[bytes], Any]
) -> None:
    class Session:
        def __init__(self, credentials: object) -> None: ...

        def post(self, *_: object, **__: object) -> Any:
            return type("Reply", (), {"status_code": status, "json": lambda self: {}})()

    monkeypatch.setattr(ocr, "AuthorizedSession", Session)
    monkeypatch.setattr(google.auth, "default", lambda **_: (None, None))
    with pytest.raises(JobError) as refused:
        real_ask(b"picture")
    assert refused.value.retry == retry


@pytest.fixture
def real_ask() -> Callable[[bytes], Any]:
    return REAL_ASK


@pytest.fixture
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "WAITS", (timedelta(0),) * len(queue.WAITS))


# Taken before any test replaces it.
REAL_ASK = ocr.ask
