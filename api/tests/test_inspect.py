"""Files that can't be read, and files that stop the program reading them."""

import ctypes
import io
import os
import time
import zipfile
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image

from app import worker
from app.db import Connection
from app.files import apart, inspect, sheets, steps
from app.files.page import UnreadableFile
from app.jobs import JobError, queue
from app.settings import ROOT
from tests.test_database import add_document
from tests.test_pdf import upload

FIXTURES = ROOT / "fixtures"


def picture(kind: str) -> bytes:
    file = io.BytesIO()
    Image.effect_noise((300, 200), 50).save(file, kind)
    return file.getvalue()


def packed(**parts: str) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name.replace("__", "/"), text)
    return file.getvalue()


def old_office(part: str) -> bytes:
    return sheets.OLE + bytes(600) + part.encode("utf-16-le") + bytes(600)


# 12 KB on disk, and 100 million dots once open.
HUGE = io.BytesIO()
Image.new("1", (10_000, 10_000)).save(HUGE, "PNG")

# Every way a file can be bad: what is in it, its type by name, and what the person is told.
BAD = {
    "corrupted.pdf": (
        (FIXTURES / "bad-corrupted.pdf").read_bytes(),
        "application/pdf",
        "This file is damaged, or isn't a PDF",
    ),
    "locked.pdf": (
        (FIXTURES / "bad-locked.pdf").read_bytes(),
        "application/pdf",
        "This file is locked with a password",
    ),
    "empty.pdf": (b"", "application/pdf", "This file is empty"),
    "cut-short.jpg": (picture("JPEG")[:4000], "image/jpeg", "This file is damaged"),
    "huge.png": (
        HUGE.getvalue(),
        "image/png",
        "This picture is too large. The most is 75 million dots",
    ),
    "locked.xlsx": (
        old_office("EncryptedPackage"),
        sheets.XLSX,
        "This file is locked with a password",
    ),
    "letter.xlsx": (
        packed(word__document="hello"),
        sheets.XLSX,
        "This file isn't really an Excel file",
    ),
    "letter.xls": (
        old_office("WordDocument"),
        sheets.XLS,
        "This file isn't really an Excel file",
    ),
    "corrupted.xlsx": (
        (FIXTURES / "sample.xlsx").read_bytes()[:3000],
        sheets.XLSX,
        "This spreadsheet is damaged",
    ),
    "blank.csv": (b"\n , ,\n", sheets.CSV, "This file is empty. It has no filled cells"),
    "video.mp4": (b"\0\0\0\x20ftyp", "video/mp4", "This kind of file isn't supported"),
}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "WAITS", (timedelta(0),) * len(queue.WAITS))


def add_file(db: Connection, name: str, kind: str, data: bytes) -> UUID:
    document = add_document(db)
    db.execute(
        "UPDATE documents SET filename = %s, content_type = %s WHERE id = %s",
        [name, kind, document],
    )
    upload(db, document, data)
    return document


def outcomes(db: Connection) -> dict[str, tuple[str, str | None]]:
    rows = db.execute("SELECT filename, status, error FROM documents").fetchall()
    return {row["filename"]: (row["status"], row["error"]) for row in rows}


# The good file still finishes, so nothing after reading it matters here.
READING = {
    steps.OPEN: steps.open_file,
    steps.READ: steps.read_page,
    steps.SHEETS: worker.STEPS[steps.SHEETS],
    steps.EXTRACT: lambda job: lambda db: None,
    steps.BUILD: lambda job: lambda db: None,
}


def test_each_bad_file_says_why_while_a_good_one_beside_it_finishes(db: Connection) -> None:
    for name, (data, kind, _) in BAD.items():
        add_file(db, name, kind, data)
    good = (FIXTURES / "trap-two-dates.pdf").read_bytes()
    add_file(db, "good.pdf", "application/pdf", good)

    worker.run(READING)

    expected: dict[str, tuple[str, str | None]] = {
        name: ("failed", why) for name, (_, _, why) in BAD.items()
    }
    assert outcomes(db) == expected | {"good.pdf": ("done", None)}
    # None of this gets better by trying again.
    tries = db.execute("SELECT max(attempts) AS most FROM jobs").fetchone()
    assert tries == {"most": 1}


def hang(path: Path, kind: str, most: int) -> int | None:
    """Stands in for a reader that never comes back from some files, and crashes on others."""
    if path.read_bytes() == b"hang":
        time.sleep(600)
    if path.read_bytes() == b"crash":
        ctypes.string_at(0)
    return inspect.inspect(path, kind, most)


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"hang", "This file takes too long to open"),
        (b"crash", "This file crashes the program that opens it"),
    ],
)
def test_a_file_that_hangs_or_crashes_the_reader_fails_and_the_worker_carries_on(
    db: Connection, monkeypatch: pytest.MonkeyPatch, data: bytes, why: str
) -> None:
    apart.run(os.getpid)  # Started already, so that the short limit covers only the file.
    monkeypatch.setattr(apart, "SECONDS", 3)
    monkeypatch.setattr("app.files.steps.inspect.inspect", hang)
    monkeypatch.setattr(queue, "WAITS", (timedelta(0),))
    monkeypatch.setattr(queue, "TRIES", 2)
    add_file(db, "bad.pdf", "application/pdf", data)
    good = (FIXTURES / "trap-two-dates.pdf").read_bytes()
    add_file(db, "good.pdf", "application/pdf", good)

    worker.run(READING)

    assert outcomes(db) == {"bad.pdf": ("failed", why), "good.pdf": ("done", None)}
    tries = db.execute("SELECT max(attempts) AS most FROM jobs").fetchone()
    assert tries == {"most": 2}


def test_the_other_process_is_kept_until_it_has_to_be_stopped() -> None:
    first = apart.run(os.getpid)
    assert first != os.getpid()
    assert apart.run(os.getpid) == first

    with pytest.raises(JobError, match="crashes"):
        apart.run(os._exit, 1)
    assert apart.run(os.getpid) != first


def too_much() -> int:
    return len(bytearray(apart.MEMORY))


def test_a_file_that_needs_too_much_memory_is_refused() -> None:
    with pytest.raises(UnreadableFile, match="too much memory"):
        apart.run(too_much)


kept: list[bytearray] = []


def leaky() -> int:
    kept.append(bytearray(apart.MEMORY // 3))
    return len(kept)


def test_memory_that_earlier_files_left_in_use_refuses_nothing() -> None:
    apart.stop()
    assert [apart.run(leaky) for _ in range(4)] in ([1, 2, 1, 2], [1, 1, 1, 1])


def secret() -> None:
    raise ValueError("ACME, 1200.00")


def test_an_unexpected_error_does_not_quote_the_file(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(JobError, match="Something went wrong") as error:
        apart.run(secret)

    assert error.value.retry
    assert "ValueError" in caplog.text
    assert "ACME, 1200.00" not in caplog.text.replace('raise ValueError("ACME, 1200.00")', "")


def test_an_old_excel_file_with_a_new_name_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "old.xlsx"
    path.write_bytes(old_office("Workbook"))

    with pytest.raises(UnreadableFile, match="isn't really an Excel file"):
        inspect.inspect(path, sheets.XLSX)
