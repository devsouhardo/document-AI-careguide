"""The demo account opens without any AI, and one button puts it back for the next visitor."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient

from app import storage, worker
from app.db import Connection
from app.demo import samples
from app.documents import deletion
from app.main import app
from app.mcp import keys
from app.settings import get_settings
from tests.auth import headers
from tests.test_database import add_document

client = TestClient(app)


@pytest.fixture(autouse=True)
def demo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_owner", "visitor")
    monkeypatch.setattr("app.documents.start_worker", lambda: None)


def ask(path: str, method: str = "GET", person: str = "visitor", **more: Any) -> Any:
    response = client.request(method, path, headers=headers(person), **more)
    assert response.is_success, response.text
    return response.json() if response.content else None


def reset(person: str = "visitor") -> int:
    return client.post("/demo/reset", headers=headers(person)).status_code


def files() -> dict[str, dict[str, Any]]:
    return {one["filename"]: one for one in ask("/documents")["documents"]}


def test_the_samples_open_without_any_ai(db: Connection) -> None:
    # Every request to the AI or OCR fails here, see conftest.py.
    assert reset() == 204

    found = files()
    assert list(found) == ["mixed-15-pages.pdf", "supplier-invoices.pdf", "ledger.xlsx"]
    assert {one["status"] for one in found.values()} == {"done"}
    assert [one["to_review"] > 0 for one in found.values()] == [True, False, False]
    mixed = found["mixed-15-pages.pdf"]["id"]
    values = [
        value
        for invoice in ask(f"/documents/{mixed}/results")["invoices"]
        for value in invoice.values()
        if isinstance(value, dict)
    ]
    # Somebody has begun, and there is something left to look at.
    assert any(value.get("decision") for value in values)
    assert any(value.get("status") == "needs_review" for value in values)
    for page in range(1, 16):
        picture = requests.get(ask(f"/documents/{mixed}/pages/{page}/image")["url"], timeout=10)
        assert picture.headers["Content-Type"] == "image/webp"
    assert worker.run() == 0, "Nothing is left to read"


def test_the_comparison_shows_one_difference(db: Connection) -> None:
    assert reset() == 204
    made = db.execute("SELECT id FROM comparisons").fetchone()
    assert made

    answer = ask(f"/comparisons/{made['id']}")

    assert answer["current"]
    different = [one for one in answer["invoices"] if one["status"] == "different"]
    assert len(different) == 1
    # Choosing the same files finds this answer again.
    found = files()
    two = {
        "left_document_id": found["supplier-invoices.pdf"]["id"],
        "right_document_id": found["ledger.xlsx"]["id"],
    }
    assert ask("/comparisons", "POST", json=two)["id"] == str(made["id"])


def test_what_a_visitor_did_is_gone_and_nobody_elses(db: Connection) -> None:
    assert reset() == 204
    before = files()
    mine, theirs = add_document(db, "visitor"), add_document(db, "ana")
    db.execute("UPDATE documents SET status = 'done' WHERE id = %s", [mine])
    ask(f"/documents/{before['ledger.xlsx']['id']}", "DELETE")
    keys.make_key(keys.NewKey(name="Theirs", access="full"), "visitor")
    keys.make_key(keys.NewKey(name="Ana's", access="full"), "ana")

    assert reset() == 204

    after = files()
    assert list(after) == list(before)
    assert not {one["id"] for one in after.values()} & {one["id"] for one in before.values()}
    assert db.execute("SELECT id FROM documents WHERE owner_id = 'ana'").fetchall() == [
        {"id": theirs}
    ]
    assert db.execute("SELECT name FROM access_keys").fetchall() == [{"name": "Ana's"}]
    # The folders of the old files are emptied, and those of the new ones aren't.
    deletion.clean_up()
    old, new = before["mixed-15-pages.pdf"]["id"], after["mixed-15-pages.pdf"]["id"]
    assert not [*storage.bucket().list_blobs(prefix=storage.folder(old))]
    assert len([*storage.bucket().list_blobs(prefix=storage.folder(new))]) == 32


def test_a_sample_can_be_read_again_without_the_ai(db: Connection) -> None:
    assert reset() == 204
    mixed = files()["mixed-15-pages.pdf"]
    ask(f"/documents/{mixed['id']}/reprocess", "POST", json={"what": "all"})

    worker.run()

    after = files()["mixed-15-pages.pdf"]
    assert (after["status"], after["error"]) == ("done", None)
    assert after["to_review"] == mixed["to_review"]


def test_nobody_else_can_put_anything_back(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    document = add_document(db, "ana")

    assert reset("ana") == 404
    monkeypatch.setattr(get_settings(), "demo_owner", "")
    assert reset() == 404

    assert [row["id"] for row in db.execute("SELECT id FROM documents")] == [document]


def test_it_can_only_be_put_back_so_often(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_resets_a_day", 1)

    assert [reset(), reset()] == [204, 409]
    assert len(files()) == 3


def test_two_visitors_at_once_leave_one_set(db: Connection) -> None:
    with ThreadPoolExecutor(2) as pool:
        assert [*pool.map(lambda _: reset(), range(2))] == [204, 204]

    assert len(files()) == 3


def test_the_first_worker_of_a_day_puts_it_back(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(samples, "_store", lambda documents: 1 / 0)
        worker.run()
    assert files() == {}

    # The next one tries again, and the one after that leaves the visitor's work alone.
    worker.run()
    first = files()
    worker.run()

    assert len(first) == 3
    assert files() == first


def test_every_table_about_a_file_is_in_the_snapshot(db: Connection) -> None:
    rows = db.execute(
        "SELECT DISTINCT conrelid::regclass::text AS name FROM pg_constraint WHERE contype = 'f'"
    ).fetchall()
    # The samples have never been read again, and no agent has asked about them. The comparison is
    # made again.
    left_out = {"earlier_results", "agent_calls", "suggestions", "comparisons", "match_decisions"}
    assert {row["name"] for row in rows} == set(samples.TABLES) - {"documents"} | left_out
