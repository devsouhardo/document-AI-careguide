"""Reading a file again: only what failed, or everything, and what stays as it was."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import results, worker
from app.db import Connection
from app.extraction import gemini, steps
from app.files.steps import CHECK, EXTRACT, OPEN, READ
from app.jobs import JobError, add
from app.main import app
from app.settings import ROOT
from tests.auth import headers
from tests.test_database import add_document
from tests.test_documents import get
from tests.test_extraction import answer
from tests.test_pdf import upload

client = TestClient(app)
asked: list[str] = []


@pytest.fixture(autouse=True)
def outside(monkeypatch: pytest.MonkeyPatch) -> None:
    def ask(request: dict[str, Any], shape: object = None, model: str | None = None) -> Any:
        asked.append(gemini.fingerprint(request, model))
        return answer("normal")

    asked.clear()
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    monkeypatch.setattr(gemini, "ask", ask)
    monkeypatch.setattr(steps, "sees_other_amounts", lambda reply, text: False)
    monkeypatch.setattr("app.files.route.choose", lambda page: route())


def route() -> Any:
    """Every page has its own text here, so that no test needs a saved scan."""
    from app.files.route import Route

    return Route("digital", "In a test")


def failing(
    monkeypatch: pytest.MonkeyPatch, *pages: int, why: str = "The AI didn't answer"
) -> None:
    real = steps.extract_page

    def extract(job: Any) -> Any:
        if job.page_number in pages:
            raise JobError(why, retry=False)
        return real(job)

    monkeypatch.setattr(worker, "STEPS", dict(worker.STEPS) | {EXTRACT: extract})


def read(db: Connection, name: str = "sample.pdf") -> UUID:
    document: UUID = add_document(db)
    upload(db, document, (ROOT / "fixtures" / name).read_bytes())
    if not db.execute("SELECT 1 FROM jobs WHERE document_id = %s", [document]).fetchone():
        add(db, "ana", document, OPEN)
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    worker.run(worker.STEPS)
    return document


def again(document: UUID, status: int = 202, **what: Any) -> Any:
    response = client.post(f"/documents/{document}/reprocess", json=what, headers=headers())
    assert response.status_code == status, response.text
    return response.json()


def tasks(db: Connection, document: UUID) -> dict[tuple[str, int | None], Any]:
    rows = db.execute(
        "SELECT kind, page_number, finished_at FROM jobs WHERE document_id = %s", [document]
    )
    return {(row["kind"], row["page_number"]): row["finished_at"] for row in rows}


def accept(document: UUID, invoice: int, field: str, value: str) -> str:
    found = get(f"/documents/{document}/results")["invoices"][invoice]
    body = {
        "revision": found["revision"],
        "field": field,
        "action": "change",
        "value": value,
    }
    response = client.patch(f"/invoices/{found['id']}", json=body, headers=headers())
    assert response.status_code == 200, response.text
    return str(response.json()[field]["decision"]["id"])


def test_one_failed_page_is_read_again_and_no_other(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        failing(patch, 3)
        document = read(db)
    decision = accept(document, 0, "supplier", "Corrected by hand")
    before, used = tasks(db, document), len(asked)

    assert again(document, what="failed")["status"] == "processing"
    waiting = get(f"/documents/{document}/status")
    assert [page["state"] for page in waiting["pages"]] == ["done", "done", "reading"] + [
        "done"
    ] * 2
    # What was there stays in view meanwhile.
    assert get(f"/documents/{document}/results")["invoices"]
    worker.run()

    status = get(f"/documents/{document}/status")
    assert (status["status"], status["error"]) == ("done", None)
    after = tasks(db, document)
    touched = {page for (kind, page), when in after.items() if when != before.get((kind, page))}
    assert touched == {None, 3}
    assert after[READ, 3] == before[READ, 3]
    # Its first reading, and the second ones of a page in doubt.
    assert 1 <= len(asked) - used <= 3
    supplier = get(f"/documents/{document}/results")["invoices"][0]["supplier"]
    assert (supplier["value"], supplier["decision"]["id"]) == ("Corrected by hand", decision)


def test_pressing_twice_starts_one_job(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[int] = []
    monkeypatch.setattr("app.documents.start_worker", lambda: started.append(1))
    document = read(db)

    with ThreadPoolExecutor(5) as pool:
        answers = list(pool.map(lambda _: again(document, what="all"), range(5)))

    assert {one["status"] for one in answers} == {"processing"}
    assert len(started) == 1
    assert list(tasks(db, document)) == [(OPEN, None)]
    history = "SELECT count(*) AS n FROM processing_history WHERE event = 'read_again'"
    assert db.execute(history).fetchone() == {"n": 1}


def test_everything_again_uses_what_was_saved_unless_fresh(db: Connection) -> None:
    document = read(db)
    first, before = get(f"/documents/{document}/results"), len(asked)
    values = [one["total"].get("value") for one in first["invoices"]]
    decision = accept(document, 0, "supplier", "Corrected by hand")

    again(document, what="all")
    worker.run()
    assert len(asked) == before

    again(document, what="all", fresh=True)
    worker.run()
    assert Counter(asked[before:]) == Counter(asked[:before])
    # Saved replies are used again after that too, and nothing is there twice.
    again(document, what="all")
    worker.run()
    assert len(asked) == 2 * before

    found = get(f"/documents/{document}/results")
    assert [one["total"].get("value") for one in found["invoices"]] == values
    assert found["invoices"][0]["supplier"]["decision"]["id"] == decision
    kept = db.execute("SELECT result FROM earlier_results ORDER BY created_at").fetchall()
    assert [row["result"]["invoices"][0]["supplier"]["value"] for row in kept] == [
        "Corrected by hand"
    ] * 3


def test_a_fresh_reading_that_fails_keeps_the_earlier_one(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = read(db)
    before = [one["pages"] for one in get(f"/documents/{document}/results")["invoices"]]
    with monkeypatch.context() as patch:
        patch.setattr(gemini, "ask", lambda *_, **__: gemini.Answer("error", problem="No answer"))
        again(document, what="all", fresh=True)
        worker.run()

    status = get(f"/documents/{document}/status")
    # Page 4 has no text of its own, so there was nothing to ask about it.
    assert status["error"] == "Partly done. 4 of 5 pages could not be read: 1, 2, 3, 5"
    found = get(f"/documents/{document}/results")["invoices"]
    assert [one["pages"] for one in found] == before


def test_says_how_often_it_failed_for_the_same_reason(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing(monkeypatch, 2)
    document = read(db)
    again(document, what="failed")
    worker.run(worker.STEPS)
    page = get(f"/documents/{document}/status")["pages"][1]
    assert (page["state"], page["detail"], page["attempts"]) == (
        "failed",
        "The AI didn't answer",
        2,
    )

    failing(monkeypatch, 2, why="Another reason")
    again(document, what="failed")
    worker.run(worker.STEPS)
    page = get(f"/documents/{document}/status")["pages"][1]
    assert (page["detail"], page["attempts"]) == ("Another reason", 1)


def test_a_file_that_does_not_open_can_be_tried_again(db: Connection) -> None:
    document = read(db, "bad-locked.pdf")
    status = get(f"/documents/{document}/status")
    assert (status["status"], status["attempts"], status["can_read_again"]) == ("failed", 1, True)

    again(document, what="failed")
    worker.run()
    status = get(f"/documents/{document}/status")
    assert (status["status"], status["attempts"]) == ("failed", 2)


def test_refuses_when_there_is_nothing_to_do(db: Connection) -> None:
    document = read(db)
    assert again(document, 409, what="failed") == {"detail": "Nothing in this file failed"}
    assert get(f"/documents/{document}")["status"] == "done"

    refused = add_document(db)
    db.execute("UPDATE documents SET status = 'failed' WHERE id = %s", [refused])
    assert again(refused, 409, what="all")["detail"] == "This file wasn't kept. Upload it again"
    assert get(f"/documents/{refused}/status")["can_read_again"] is False
    assert results.load(db, document).invoices
    assert (CHECK, None) in tasks(db, document)
