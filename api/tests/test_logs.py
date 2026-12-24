"""No text from a file, no name of one and no key reaches our logs."""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import worker
from app.db import Connection
from app.files import apart, sheets
from app.files.steps import OPEN
from app.jobs import Job, Save, add
from app.main import app
from app.search import embeddings
from app.settings import get_settings
from tests.auth import headers, token
from tests.crash.stage import Stage, add_file
from tests.test_corrections import decide, invoices
from tests.test_database import add_document

APP = Path(worker.__file__).parent
client = TestClient(app)
# Never written as one text, because a traceback shows the lines of the code.
SECRET = "-".join(("Quillfeather", "1200.00"))


def test_reading_correcting_searching_and_deleting_logs_nothing_private(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    document = add_file(db, "pages")
    db.execute("UPDATE documents SET filename = 'Quillfeather March.pdf'")
    stage = Stage(monkeypatch)
    monkeypatch.setattr(get_settings(), "gemini_api_key", SECRET)
    stage.run()
    decide(invoices(document)[0], "supplier", value="Quillfeather Ltd")
    monkeypatch.setattr(embeddings, "ask", lambda request, timeout=0: 1 / 0)
    stage.run()
    found = client.post("/search", json={"supplier": "Quillfeather"}, headers=headers())
    assert len(found.json()["results"]) == 1
    client.delete(f"/documents/{document}", headers=headers())
    stage.run()

    assert "ZeroDivisionError" in caplog.text
    assert "Deleted files: 1" in caplog.text
    rows = [invoice for invoice in found.json()["results"]]
    private = {"Quillfeather", SECRET, "March", token(), rows[0]["total"]["value"]}
    assert [text for text in private if text in caplog.text] == []


def test_a_request_that_breaks_is_logged_without_its_message(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object) -> None:
        raise ValueError(SECRET)

    monkeypatch.setattr("app.documents.progress.newest", broken)
    site = get_settings().site_origin
    # It would be raised here if the server got to see it, and the server logs all of it.
    answer = client.get("/documents", headers=headers() | {"Origin": site})

    assert (answer.status_code, answer.json()["detail"]) == (500, "Something went wrong. Try again")
    assert answer.headers["access-control-allow-origin"] == site
    assert "ValueError" in caplog.text
    assert "in broken" in caplog.text
    assert SECRET not in caplog.text


def test_a_step_that_breaks_is_logged_without_its_message(
    db: Connection, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(job: Job) -> Save:
        raise ValueError(SECRET)

    add(db, "ana", add_document(db), OPEN)
    worker.run({OPEN: broken})

    assert "ValueError" in caplog.text
    assert SECRET not in caplog.text


def test_a_worker_that_breaks_prints_no_message() -> None:
    nowhere = "postgresql://quillfeather@localhost:1/none"
    ended = subprocess.run(
        [sys.executable, "-m", "app.worker"],
        cwd=APP.parent,
        env=os.environ | {"DATABASE_URL": nowhere, "GEMINI_API_KEY": "a key"},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert ended.returncode == 1
    assert "OperationalError" in ended.stderr
    assert "port 1" not in ended.stderr


def test_opening_a_file_prints_nothing_from_it(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    book = openpyxl.Workbook()
    assert book.active
    # Far too large for a date. The library warns about that, and quotes the value.
    book.active["A1"] = 98765432.19
    book.active["A1"].number_format = "yyyy-mm-dd"
    book.save(tmp_path / "a.xlsx")
    # A new process, so that what it prints is captured here.
    apart.stop()

    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    apart.run(sheets.read, tmp_path / "a.xlsx", kind)
    apart.stop()

    printed = capfd.readouterr()
    assert "98765432" not in printed.out + printed.err


def test_no_module_logs_a_message_of_an_error() -> None:
    found = [
        str(path.relative_to(APP))
        for path in APP.rglob("*.py")
        if re.search(r"\blog\.exception\(|exc_info|format_exc|print_exc", path.read_text())
    ]
    assert found == []


def test_an_address_never_holds_words() -> None:
    """Every request log keeps the address, also the ones of the platform."""
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    loose = []
    for path, methods in paths.items():
        for method, about in methods.items():
            for one in about.get("parameters", []):
                shape = one["schema"]
                kinds = shape.get("anyOf", [shape])
                if any(
                    kind.get("type") not in ("integer", "null") and kind.get("format") != "uuid"
                    for kind in kinds
                ):
                    loose.append(f"{method} {path} {one['name']}")
    assert loose == []
