"""Nothing is asked before the whole file has been read, because more pages can settle it."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from evals.run import OCR, REPLIES
from fastapi.testclient import TestClient

from app import worker
from app.db import Connection
from app.extraction import gemini
from app.extraction.reply import PageReply
from app.files import ocr
from app.files.page import PageContent
from app.files.steps import EXTRACT
from app.jobs.queue import claim
from app.main import app
from app.settings import ROOT
from tests.auth import headers
from tests.test_database import add_document
from tests.test_documents import get, questions
from tests.test_pdf import upload

client = TestClient(app)
# One invoice of mixed-15.pdf is on these pages. The others aren't read here, to save time.
PAGES = (4, 5, 6)


@pytest.fixture(autouse=True)
def saved_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    """The AI and OCR say what they really said about this file."""

    def ask(
        request: dict[str, Any], shape: object = PageReply, model: str | None = None
    ) -> gemini.Answer:
        saved = REPLIES / f"{gemini.fingerprint(request, model)}.json"
        if not saved.exists():
            return gemini.Answer("error", problem="There is no saved reply")
        reply = json.loads(saved.read_text())
        return gemini.Answer(reply["outcome"], reply["text"], reply["problem"])

    def understand(body: dict[str, Any], sent: PageContent) -> PageContent:
        name = hashlib.sha256(ocr.VERSION.encode() + sent.image).hexdigest()
        found = json.loads((OCR / f"{name}.json").read_text())
        picture = found.pop("image")
        image = base64.b64decode(picture) if picture else sent.image
        return PageContent.model_validate(found | {"image": image})

    monkeypatch.setattr(gemini, "ask", ask)
    monkeypatch.setattr(ocr, "ask", lambda image: {})
    monkeypatch.setattr(ocr, "understand", understand)
    monkeypatch.setattr("app.documents.start_worker", lambda: None)


@pytest.mark.parametrize("order", [(4, 5, 6), (6, 5, 4), (5, 6, 4), (6, 4, 5)])
def test_joining_pages_settles_values_that_nobody_was_asked_about(
    db: Connection, order: tuple[int, ...]
) -> None:
    document = begin(db)
    doubts: list[int] = []
    asked: list[int] = []
    for page in order:
        extract(db, document, page)
        # Finished pages are shown. Only the asking waits.
        found = get(f"/documents/{document}/results")
        assert (found["complete"], len(found["invoices"])) == (False, len(doubts) + 1)
        doubts.append(open_values(found))
        asked.append(get(f"/documents/{document}/status")["to_review"])
    worker.run()

    whole = get(f"/documents/{document}/results")
    assert [invoice["pages"] for invoice in whole["invoices"]] == [list(PAGES)]
    # Why it waits: the doubts grow with the pages, and the join settles many of them.
    assert doubts[0] <= doubts[1] <= doubts[2]
    assert open_values(whole) < doubts[2]
    assert asked == [0, 0, 0]
    assert listed(document)["to_review"] == get(f"/documents/{document}/status")["to_review"]
    assert listed(document)["to_review"] == questions(whole) == open_values(whole)


def test_a_paused_file_asks_nothing_until_it_goes_on(db: Connection) -> None:
    document = begin(db)
    extract(db, document, 6)
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    db.execute("UPDATE documents SET paused_until = %s, paused_why = 'Used up'", [tomorrow])

    shown = listed(document)
    assert (shown["status"], shown["paused_why"], shown["to_review"]) == (
        "processing",
        "Used up",
        0,
    )
    assert open_values(get(f"/documents/{document}/results")) > 0


def test_reading_again_asks_nothing_but_keeps_lost_corrections(db: Connection) -> None:
    document = begin(db)
    for page in PAGES:
        extract(db, document, page)
    worker.run()
    db.execute(
        "INSERT INTO invoice_checks (owner_id, invoice_id, position, name, result, confirms, "
        "detail) SELECT 'ana', id, 99, 'inconsistent', 'fail', false, 'A doubt' FROM invoices"
    )
    before = get(f"/documents/{document}/results")
    waiting = listed(document)["to_review"]
    assert waiting > 0
    db.execute(
        "INSERT INTO corrections (id, owner_id, document_id, field, old_value, new_value, "
        "place_field, created_by, placed) "
        "VALUES (%s, 'ana', %s, 'total', '1.00', '2.00', 'total', 'ana', false)",
        [uuid4(), document],
    )
    assert listed(document)["to_review"] == waiting + 1

    response = client.post(
        f"/documents/{document}/reprocess", json={"what": "all"}, headers=headers()
    )
    assert response.json()["to_review"] == 1
    # The old result stays in view.
    assert get(f"/documents/{document}/results")["invoices"] == before["invoices"]


def test_a_file_that_failed_asks_about_what_it_still_shows(db: Connection) -> None:
    document = begin(db)
    extract(db, document, 6)
    db.execute("UPDATE documents SET status = 'failed'")
    found = get(f"/documents/{document}/results")
    assert listed(document)["to_review"] >= open_values(found) > 0


def open_values(found: dict[str, Any]) -> int:
    """The values that aren't confirmed, whether anyone is asked about them or not. Those that are
    missing are left out, because a page alone always lacks some."""
    return sum(
        value["status"] == "needs_review" and value["kind"] != "empty"
        for invoice in found["invoices"]
        for part in (invoice, *invoice["line_items"])
        for value in part.values()
        if isinstance(value, dict) and "status" in value
    )


def listed(document: UUID) -> Any:
    return next(one for one in get("/documents")["documents"] if one["id"] == str(document))


def begin(db: Connection) -> UUID:
    """Everything up to asking the AI about each page, which waits."""
    document: UUID = add_document(db)
    upload(db, document, (ROOT / "fixtures" / "mixed-15.pdf").read_bytes())
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    while job := claim(skip=[EXTRACT]):
        worker._do(job, worker.STEPS)
        db.execute("DELETE FROM jobs WHERE page_number <> ALL(%s)", [[*PAGES]])
    db.execute("UPDATE jobs SET run_after = now() + interval '1 hour' WHERE kind = %s", [EXTRACT])
    return document


def extract(db: Connection, document: UUID, page: int) -> None:
    """Ask the AI about this page now, and about no other."""
    db.execute(
        "UPDATE jobs SET run_after = now() WHERE document_id = %s AND kind = %s "
        "AND page_number = %s",
        [document, EXTRACT, page],
    )
    job = claim()
    assert job and (job.kind, job.page_number) == (EXTRACT, page)
    worker._do(job, worker.STEPS)
