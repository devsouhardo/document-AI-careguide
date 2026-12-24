"""The list of files, how far each one is, and what was read so far."""

import io
import json
from collections import Counter
from typing import Any
from uuid import UUID, uuid4

import pytest
import requests
from fastapi.testclient import TestClient
from PIL import Image

from app import results, worker
from app.db import Connection
from app.extraction import gemini, steps
from app.files.steps import EXTRACT
from app.jobs.queue import claim
from app.main import app
from app.schema.result import DocumentResult
from app.settings import ROOT
from tests.auth import headers
from tests.test_database import add_document
from tests.test_extraction import answer
from tests.test_pdf import upload

FIXTURES = ROOT / "fixtures"
client = TestClient(app)


def get(path: str, person: str = "ana") -> Any:
    response = client.get(path, headers=headers(person))
    assert response.status_code == 200, response.text
    return response.json()


def known(name: str = "sample.pdf") -> DocumentResult:
    return DocumentResult.model_validate_json((FIXTURES / f"{name}.answers.json").read_bytes())


def done(db: Connection, owner: str = "ana", result: DocumentResult | None = None) -> UUID:
    document = add_document(db, owner)
    db.execute("UPDATE documents SET status = 'done' WHERE id = %s", [document])
    if result:
        results.save(db, owner, document, result)
    return document


def only_headings(value: dict[str, Any]) -> bool:
    """Whether it is open only because its line has no column headings."""
    checks = {check["name"]: check["result"] for check in value.get("checks", ())}
    understood = value["kind"] == "printed" or value.get("reason") == "not_printed"
    return understood and checks.get("layout") == "not_checked" and "fail" not in checks.values()


def questions(found: dict[str, Any]) -> int:
    """Counted from the results themselves, by the rule in docs/documents.md."""
    if found["status"] == "processing":
        return 0
    total = 0
    suppliers = set()
    for invoice in found["invoices"]:
        lines = invoice["line_items"] if isinstance(invoice["line_items"], list) else []
        in_lines = [value for line in lines for value in line.values()]
        waiting = [
            value
            for value in (*invoice.values(), *in_lines)
            if isinstance(value, dict) and value["status"] == "needs_review"
        ]
        together = [value for value in in_lines if value in waiting and only_headings(value)]
        total += len(waiting) - len(together) + bool(together)
        if invoice["supplier"] in waiting and asked_once(invoice["supplier"]):
            total -= 1
            suppliers.add(invoice["supplier"]["value"])
        failed = [check for check in invoice["checks"] if check["result"] == "fail"]
        total += any(check["name"] != "duplicate" for check in failed)
    return total + len(suppliers)


def asked_once(supplier: dict[str, Any]) -> bool:
    checks = {check["name"]: check["result"] for check in supplier["checks"]}
    return checks.get("as_printed") == "pass" and "fail" not in checks.values()


@pytest.fixture
def reading(db: Connection, monkeypatch: pytest.MonkeyPatch) -> UUID:
    """The sample after two of its pages were read. The worker stopped there."""
    monkeypatch.setattr(gemini, "ask", lambda request, shape, model=None: answer("normal"))
    # The same reply for every page would make the others doubtful.
    monkeypatch.setattr(steps, "sees_other_amounts", lambda reply, text: False)
    document: UUID = add_document(db)
    upload(db, document, (FIXTURES / "sample.pdf").read_bytes())
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    seen: Counter[str] = Counter()
    while seen[EXTRACT] < 2:
        job = claim()
        assert job
        worker._do(job, worker.STEPS)
        seen[job.kind] += 1
    return document


# --- The list ----------------------------------------------------------------------------------


def test_the_list_comes_in_pages_without_gaps(db: Connection) -> None:
    mine = [str(done(db)) for _ in range(5)]
    # Several uploads can begin in the same moment.
    db.execute("UPDATE documents SET created_at = now()")
    done(db, "ben")
    add_document(db)

    found, last = [], None
    while True:
        page = get("/documents?limit=2" + (f"&before={last}" if last else ""))
        found += [one["id"] for one in page["documents"]]
        last = page["next"]
        if last is None:
            break
    assert sorted(found) == sorted(mine)
    assert [one["id"] for one in get("/documents")["documents"]] == found


def test_the_list_cannot_start_at_someone_elses_file(db: Connection) -> None:
    theirs = done(db, "ben")
    for document in (theirs, uuid4()):
        response = client.get(f"/documents?before={document}", headers=headers())
        assert response.status_code == 404


def test_the_list_counts_what_is_left_to_review(db: Connection) -> None:
    document = done(db, result=known())
    empty = done(db)

    counts = {one["id"]: one["to_review"] for one in get("/documents")["documents"]}
    assert counts[str(document)] == questions(get(f"/documents/{document}/results")) > 0
    assert counts[str(empty)] == 0


# --- While it is being read --------------------------------------------------------------------


def test_finished_pages_are_there_before_the_others(reading: UUID) -> None:
    status = get(f"/documents/{reading}/status")
    states = [page["state"] for page in status["pages"]]
    assert (len(states), states.count("done")) == (5, 2)
    assert {page["outcome"] for page in status["pages"]} == {None}

    found = get(f"/documents/{reading}/results")
    ready = [page["page"] for page in status["pages"] if page["state"] == "done"]
    assert (found["status"], found["complete"]) == ("processing", False)
    assert [invoice["pages"] for invoice in found["invoices"]] == [[page] for page in ready]
    assert status["to_review"] == 0, "Nothing is asked until the whole file has been read"


def test_the_time_left_comes_from_the_pages_already_read(db: Connection, reading: UUID) -> None:
    # Two pages were read and the scan failed. That took a minute, so two more need 40 seconds.
    db.execute("UPDATE jobs SET finished_at = now() - interval '1 minute' WHERE kind = 'open_file'")
    [listed] = get("/documents")["documents"]
    seen = listed["reading"]
    assert seen["pages_finished"] == 3
    assert 40 <= seen["seconds_left"] <= 45
    assert get(f"/documents/{reading}/status")["reading"]["pages_finished"] == 3

    # The hours of a pause that is over don't count, and nobody knows how long after a pause.
    db.execute("UPDATE documents SET paused_until = now() + interval '1 hour', paused_why = 'x'")
    assert get(f"/documents/{reading}")["reading"] == {"pages_finished": 3, "seconds_left": None}
    db.execute("UPDATE documents SET paused_until = now()")
    assert get(f"/documents/{reading}")["reading"]["seconds_left"] is None

    db.execute("UPDATE documents SET paused_until = NULL, paused_why = NULL")
    worker.run()
    assert get(f"/documents/{reading}")["reading"] is None


def test_no_time_is_named_before_the_first_page_is_finished(db: Connection) -> None:
    document = add_document(db)
    upload(db, document, (FIXTURES / "sample.pdf").read_bytes())
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    assert get(f"/documents/{document}")["reading"] is None, "It hasn't been opened"

    job = claim()
    assert job
    worker._do(job, worker.STEPS)
    assert get(f"/documents/{document}")["reading"] == {"pages_finished": 0, "seconds_left": None}


def test_only_the_pages_read_again_say_how_long_it_takes(
    db: Connection, reading: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    worker.run()
    # Beside the scan, which failed already.
    db.execute("UPDATE jobs SET status = 'failed' WHERE kind = 'extract_page' AND page_number = 1")
    client.post(f"/documents/{reading}/reprocess", json={"what": "failed"}, headers=headers())

    assert get(f"/documents/{reading}")["reading"] == {"pages_finished": 3, "seconds_left": None}


def test_a_file_says_how_many_invoices_it_has_once_it_is_read(
    db: Connection, reading: UUID
) -> None:
    assert get(f"/documents/{reading}")["invoices"] is None, "Its pages can still be joined"
    worker.run()

    [listed] = get("/documents")["documents"]
    assert listed["invoices"] == len(get(f"/documents/{reading}/results")["invoices"]) > 0

    # Nothing found is a number. A file that couldn't be read has none.
    db.execute("DELETE FROM invoices")
    assert get(f"/documents/{reading}")["invoices"] == 0
    db.execute("UPDATE documents SET status = 'failed', error = 'x'")
    assert get(f"/documents/{reading}")["invoices"] is None


def test_the_whole_result_replaces_the_single_pages(db: Connection, reading: UUID) -> None:
    worker.run()

    found = get(f"/documents/{reading}/results")
    assert found["complete"]
    assert found["count"] == len(results.load(db, reading).invoices)
    assert get(f"/documents/{reading}")["to_review"] == questions(found)
    # Reading one page again must not put it back beside the whole.
    results.save_page(db, "ana", reading, 1, known())
    assert get(f"/documents/{reading}/results") == found


def test_a_file_nobody_has_opened_yet_has_no_pages(db: Connection) -> None:
    document = add_document(db)
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])

    assert get(f"/documents/{document}/status")["pages"] == []
    assert get(f"/documents/{document}/results")["invoices"] == []


# --- Results -----------------------------------------------------------------------------------


def test_results_are_in_the_agreed_format(db: Connection) -> None:
    result = known()
    document = done(db, result=result)

    found = get(f"/documents/{document}/results")
    ids = [invoice.pop("id") for invoice in found["invoices"]]
    assert {invoice.pop("revision") for invoice in found["invoices"]} == {1}
    assert all(invoice.pop("suggestions") == [] for invoice in found["invoices"])
    assert ids == [str(one) for one in [one for one, _ in results.revisions(db, document)]]
    # The format refuses an unknown field, a missing one and a status its checks don't support.
    sent = json.dumps({"schema_version": 1, "invoices": found["invoices"]})
    assert DocumentResult.model_validate_json(sent) == result


def test_results_come_in_pages(db: Connection) -> None:
    document = done(db, result=known("mixed-10.pdf"))
    path = f"/documents/{document}/results"
    whole = get(path)

    first = get(f"{path}?limit=3")
    second = get(f"{path}?limit=100&skip={first['next']}")
    assert (first["count"], first["next"], second["next"]) == (whole["count"], 3, None)
    assert first["invoices"] + second["invoices"] == whole["invoices"]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "skip=-1"])
def test_a_page_of_results_has_a_size(db: Connection, query: str) -> None:
    response = client.get(f"/documents/{done(db)}/results?{query}", headers=headers())
    assert response.status_code == 422


def test_the_api_describes_itself() -> None:
    assert client.get("/docs").status_code == 200
    described = client.get("/openapi.json").json()["components"]["schemas"]
    # A value can't be read without seeing its status.
    kinds = [
        one for name, one in described.items() if "PrintedValue" in name or name == "EmptyValue"
    ]
    assert len(kinds) > 1
    assert all("status" in one["required"] for one in kinds)


# --- Pictures ----------------------------------------------------------------------------------


def test_a_page_has_a_picture_that_fits_its_boxes(reading: UUID) -> None:
    read_so_far = [one["pages"][0] for one in get(f"/documents/{reading}/results")["invoices"]]
    found = get(f"/documents/{reading}/pages/{read_so_far[0]}/image")

    answer = requests.get(found["url"], timeout=10)
    assert (answer.status_code, answer.headers["Content-Type"]) == (200, "image/webp")
    picture = Image.open(io.BytesIO(answer.content))
    proportions = picture.width / picture.height
    assert proportions == pytest.approx(found["width"] / found["height"], abs=0.01)
    assert "X-Goog-Expires=900" in found["url"]


def test_a_page_that_was_not_read_has_no_picture(db: Connection) -> None:
    document = done(db)
    response = client.get(f"/documents/{document}/pages/1/image", headers=headers())
    assert response.status_code == 404
    assert response.json() == {"detail": "There is no picture of this page"}
