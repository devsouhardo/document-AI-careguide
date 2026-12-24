"""Finding invoices by words, by meaning and with filters."""

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
import requests
from evals.search import measure as evals
from fastapi.testclient import TestClient

from app import corrections, worker
from app.db import Connection
from app.extraction.gemini import Answer
from app.files.steps import BUILD, OPEN, READ
from app.jobs import add, limits, queue, redo
from app.jobs.queue import EMBED, claim, finish
from app.main import app
from app.schema.result import DocumentResult
from app.search import embeddings, index
from app.settings import get_settings
from tests.auth import headers
from tests.test_database import add_document, count
from tests.test_documents import get, known

client = TestClient(app)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """An AI that puts texts about water near each other, and everything else far away."""
    texts: list[str] = []

    def ask(request: dict[str, Any], timeout: float = 0) -> Answer:
        text = request["content"]["parts"][0]["text"]
        texts.append(text)
        wet = any(word in text.casefold() for word in ("plumb", "leak", "tap"))
        other = not wet and text.startswith("title:")
        numbers = [float(wet), float(other), float(not wet and not other)]
        return Answer("ok", json.dumps(numbers + [0.0] * 765))

    monkeypatch.setattr(embeddings, "ask", ask)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "a key")
    return texts


def keep(db: Connection, owner: str = "ana", name: str = "sample.pdf") -> UUID:
    """A file that was read, as the worker leaves it."""
    document: UUID = add_document(db, owner)
    db.execute(
        "UPDATE documents SET status = 'done', filename = %s WHERE id = %s", [name, document]
    )
    save(db, document, known(name), owner)
    return document


def save(db: Connection, document: UUID, result: DocumentResult, owner: str = "ana") -> None:
    with db.transaction():
        corrections.save_result(db, owner, document, result)
        index.queue(db, owner, document)


def search(person: str = "ana", **asked: Any) -> dict[str, Any]:
    response = client.post("/search", json=asked, headers=headers(person))
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def suppliers(found: dict[str, Any]) -> list[str]:
    return [one["supplier"]["value"] for one in found["results"]]


def change(document: UUID, invoice: int, field: str, value: str | None, **more: Any) -> None:
    found = get(f"/documents/{document}/results")["invoices"][invoice]
    body = {"revision": found["revision"], "field": field, "action": "change", "value": value}
    response = client.patch(f"/invoices/{found['id']}", json=body | more, headers=headers())
    assert response.status_code == 200, response.text


# --- What is found -----------------------------------------------------------------------------


def test_the_known_searches_find_what_the_report_says(db: Connection) -> None:
    report = evals.measure(db)
    assert report == json.loads(evals.SAVED.read_text())
    assert all(one["found"] == one["right"] for one in report)
    for one in report:
        if one["kind"] in ("words", "filters"):
            assert (one["right_first"], one["others"]) == (True, 0), one


def test_every_result_says_why_and_where(db: Connection) -> None:
    keep(db)

    (paper,) = search(q="envelopes")["results"]
    assert paper["matches"][0].pop("place")["page"] == 1
    assert paper["matches"] == [
        {
            "by": "words",
            "field": "description",
            "line": 2,
            "text": "Envelopes, C5",
            "status": "needs_review",
            "why": "No check has confirmed it",
        }
    ]
    assert paper["spot"] == {
        "field": "description",
        "line": 2,
        "page": 1,
        "sheet": None,
        "cell": None,
    }
    # Its supplier is on the second page of the file.
    (gloves,) = search(q="bluepeak")["results"]
    assert (gloves["spot"]["field"], gloves["spot"]["page"]) == ("supplier", 2)
    assert gloves["filename"] == "sample.pdf"


def test_every_value_has_its_status_and_nothing_is_made_up(db: Connection) -> None:
    document = keep(db)
    change(document, 3, "total", "24.00")

    (cafe,) = search(q="corner cafe")["results"]

    place = cafe["total"].pop("place")
    assert (place["kind"], place["page"], place["box"] is None) == ("page", 5, False)
    assert cafe["total"] == {
        "value": "24.00",
        "printed": "24.00",
        "status": "confirmed",
        "reason": None,
        "why": None,
        "settled_by_answer_on": None,
    }
    assert cafe["supplier"]["status"] == "needs_review"
    assert cafe["currency"]["value"] is None
    assert cafe["currency"]["reason"] == "unclear"
    assert cafe["status"] == "needs_review"


def test_a_cell_is_the_place_in_a_spreadsheet(db: Connection) -> None:
    keep(db, name="sample.xlsx")
    (one,) = search(q="CR-0077")["results"]
    assert one["spot"]["page"] is None
    assert (one["spot"]["sheet"], one["spot"]["cell"]) == ("Invoices", "A4")


def test_words_that_are_nowhere_are_named(db: Connection) -> None:
    keep(db)
    (one,) = search(q="bluepeak submarines")["results"]
    assert one["words_missing"] == ["submarines"]
    assert search(q="submarines")["results"] == []


@pytest.mark.parametrize(
    ("q", "found"),
    [
        # Only the start of "Pipette tips" is one of the words. The AI knows what they mean.
        ("fixing a leaky pipe", ["Cedar Ridge Plumbing", "Bluepeak Lab Supplies"]),
        # Every word, so it comes before what only means the same.
        ("tap pipe", ["Cedar Ridge Plumbing", "Bluepeak Lab Supplies"]),
        ("pipette tips", ["Bluepeak Lab Supplies"]),
        # The exact number, with words that its invoice doesn't have.
        ("plumbing invoice NW-1042", ["Northwind Paper Co.", "Cedar Ridge Plumbing"]),
        ("plumbing invoice 1042", ["Northwind Paper Co.", "Cedar Ridge Plumbing"]),
        # Only a part of that number.
        ("leaky 104", ["Cedar Ridge Plumbing", "Northwind Paper Co."]),
    ],
)
def test_some_of_the_words_say_less_than_the_meaning(
    db: Connection, asked: list[str], q: str, found: list[str]
) -> None:
    keep(db)
    worker.run()
    assert suppliers(search(q=q)) == found


def test_every_word_comes_before_the_meaning(db: Connection, asked: list[str]) -> None:
    keep(db)
    worker.run()
    # The AI takes this for the plumber, but only the lab has the word.
    asked_for = "tips"
    embeddings.recent.keep(asked_for, json.dumps([1.0] + [0.0] * 767))
    assert suppliers(search(q=asked_for)) == ["Bluepeak Lab Supplies", "Cedar Ridge Plumbing"]


def test_words_after_the_most_that_are_looked_for_are_named(db: Connection) -> None:
    keep(db)
    found = search(q="bluepeak one two three four five six seven eight nine ten eleven gloves tap")
    assert suppliers(found) == ["Bluepeak Lab Supplies"]
    assert found["words_skipped"] == ["gloves", "tap"]
    assert "gloves" not in found["results"][0]["words_missing"]
    assert search(q="bluepeak gloves")["words_skipped"] == []


@pytest.mark.parametrize("q", ["&", "' | !", "%", "a:* & b", "<->", "😀", "(" * 200])
def test_any_text_can_be_searched_for(db: Connection, q: str) -> None:
    keep(db)
    assert search(q=q)["results"] == []


def test_a_character_that_postgres_refuses_is_left_out(db: Connection) -> None:
    keep(db)
    assert suppliers(search(q="\x00bluepeak\x00")) == ["Bluepeak Lab Supplies"]


def test_results_come_in_parts(db: Connection) -> None:
    keep(db)
    first = search(limit=3)
    assert first["next"] == 3
    rest = search(limit=3, skip=3)
    assert rest["next"] is None
    # Newest first.
    dates = [one["invoice_date"]["value"] for one in first["results"] + rest["results"]]
    assert dates == ["2026-04-02", "2026-03-30", "2026-03-14", "2026-02-27"]


def test_every_match_by_words_can_be_reached(db: Connection) -> None:
    result = known()
    save(db, keep(db), result.model_copy(update={"invoices": result.invoices * 65}))
    found: list[str] = []
    skip: int | None = 0
    while skip is not None:
        part = search(q="sample", limit=50, skip=skip)
        found += [one["invoice_id"] for one in part["results"]]
        skip = part["next"]
    assert len(found) == len(set(found)) == 260


# --- Filters -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filters", "right"),
    [
        ({"supplier": "PAPER"}, {"Northwind Paper Co."}),
        ({"supplier": "%"}, set()),
        (
            {"date_from": "2026-03-14", "date_to": "2026-03-30"},
            {"Northwind Paper Co.", "Corner Cafe"},
        ),
        # To the last digit, and without a rounding of our own.
        ({"amount_min": "648.74", "amount_max": "648.74"}, {"Bluepeak Lab Supplies"}),
        ({"amount_min": "648.7400000000000000000001", "amount_max": "700"}, set()),
        ({"currency": "usd", "amount_max": "400"}, {"Cedar Ridge Plumbing"}),
        ({"currency": "EUR"}, set()),
        ({"q": "clinic", "date_from": "2026-04-01"}, {"Bluepeak Lab Supplies"}),
    ],
)
def test_filters_work_with_and_without_words(
    db: Connection, filters: dict[str, str], right: set[str]
) -> None:
    keep(db)
    assert set(suppliers(search(**filters))) == right


def test_an_empty_total_is_not_zero(db: Connection) -> None:
    document = keep(db)
    change(document, 3, "total", None)
    assert "Corner Cafe" not in suppliers(search(amount_min="0"))
    assert "Corner Cafe" not in suppliers(search(amount_max="1000"))


def test_the_status_is_that_of_the_whole_invoice(db: Connection) -> None:
    document = keep(db)
    invoice = get(f"/documents/{document}/results")["invoices"][0]["id"]
    db.execute("UPDATE evidence SET status = 'confirmed' WHERE invoice_id = %s", [invoice])

    assert suppliers(search(status="confirmed")) == ["Northwind Paper Co."]
    assert len(search(status="needs_review")["results"]) == 3

    # Another page may still change everything.
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    assert suppliers(search(status="confirmed")) == []
    assert {one["complete"] for one in search()["results"]} == {False}


@pytest.mark.parametrize(
    "wrong",
    [
        {"amount_min": "1e3"},
        {"amount_min": "NaN"},
        {"amount_max": "1,000"},
        {"date_from": "20260314"},
        {"date_to": "2026-02-30"},
        {"currency": "dollars"},
        {"status": "fine"},
        {"suplier": "x"},
        {"limit": 1000},
        {"q": "x" * 201},
        {"amount_min": "0." + "1" * 20_000},
        {"amount_max": "9" * 41},
    ],
)
def test_what_is_not_clear_is_refused(db: Connection, wrong: dict[str, Any]) -> None:
    assert client.post("/search", json=wrong, headers=headers()).status_code == 422


# --- Only their own ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "way",
    [{"q": "NW-1042"}, {"q": "sample"}, {"q": "gloves"}, {"q": "leaking"}, {"currency": "USD"}],
)
def test_nobody_finds_someone_elses_invoices(
    db: Connection, asked: list[str], way: dict[str, str]
) -> None:
    theirs = keep(db, "ben")
    worker.run()

    assert search("ana", **way)["results"] == []
    found = search("ben", **way)["results"]
    assert found
    assert {one["document_id"] for one in found} == {str(theirs)}


def test_many_closer_invoices_of_others_hide_nothing(db: Connection, asked: list[str]) -> None:
    mine = keep(db)
    worker.run()
    # Their vectors are all closer to the search than mine is.
    db.execute(
        "UPDATE invoices SET embedding = (ARRAY[1, 0.2] || array_fill(0, ARRAY[766]))::vector "
        "WHERE supplier = 'Cedar Ridge Plumbing'"
    )
    other = add_document(db, "ben")
    db.execute(
        "INSERT INTO invoices (owner_id, document_id, position, schema_version, embedding) "
        "SELECT 'ben', %s, n, 1, (ARRAY[1, 0] || array_fill(0, ARRAY[766]))::vector "
        "FROM generate_series(1, 500) AS n",
        [other],
    )
    db.execute("ANALYZE invoices")

    (found,) = search(q="leaking")["results"]
    assert found["document_id"] == str(mine)


# --- Without AI --------------------------------------------------------------------------------


def no_key(patch: pytest.MonkeyPatch) -> None:
    patch.setattr(get_settings(), "gemini_api_key", "")


def used_up(patch: pytest.MonkeyPatch) -> None:
    every = get_settings().ai_limits
    patch.setattr(get_settings(), "ai_limits", every | {embeddings.MODEL: (100, 0)})


def one_persons_limit(patch: pytest.MonkeyPatch) -> None:
    patch.setattr(get_settings(), "searches_a_day_each", 0)


def refused(patch: pytest.MonkeyPatch) -> None:
    answer = Answer("error", problem="The AI's limit was reached", retry=True, limit="day")
    patch.setattr(embeddings, "ask", lambda request, timeout=0: answer)


def broken(patch: pytest.MonkeyPatch) -> None:
    answer = Answer("error", problem="The AI couldn't answer")
    patch.setattr(embeddings, "ask", lambda request, timeout=0: answer)


@pytest.mark.parametrize(
    ("trouble", "why"),
    [
        (no_key, "it isn't set up here"),
        (used_up, "today's free AI requests are used up"),
        (one_persons_limit, "you've reached today's limit of 0 such searches"),
        (refused, "today's free AI requests are used up"),
        (broken, "the AI didn't answer"),
    ],
)
def test_words_still_work_without_ai_and_the_answer_says_so(
    db: Connection,
    asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    trouble: Callable[[pytest.MonkeyPatch], None],
    why: str,
) -> None:
    keep(db)
    worker.run()
    trouble(monkeypatch)

    found = search(q="plumbing")

    assert suppliers(found) == ["Cedar Ridge Plumbing"]
    assert found["meaning"] == {"state": "unavailable", "why": why, "not_ready": 0}


def test_only_a_search_that_was_sent_counts_for_the_person(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    used = "SELECT used FROM usage_counts WHERE name = 'searches:ana'"
    with monkeypatch.context() as patch:
        used_up(patch)
        search(q="plumbing")
    assert db.execute(used).fetchone() == {"used": 0}
    broken(monkeypatch)
    search(q="plumbing")
    assert db.execute(used).fetchone() == {"used": 1}


def test_a_silent_ai_is_not_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    waited: list[float] = []

    def post(url: str, **how: Any) -> None:
        waited.append(how["timeout"])
        raise requests.Timeout

    monkeypatch.setattr(requests, "post", post)
    answer = embeddings.ask(embeddings.for_query("x"), embeddings.QUERY_TIMEOUT)
    assert (answer.outcome, answer.retry) == ("error", True)
    assert waited == [3]


def test_a_limit_that_google_names_stops_the_next_search_from_asking(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    refused(monkeypatch)
    search(q="plumbing")
    calls: list[object] = []
    monkeypatch.setattr(embeddings, "ask", lambda request, timeout=0: calls.append(request))
    assert search(q="another")["meaning"]["state"] == "unavailable"
    assert calls == []


def test_the_same_search_and_a_number_cost_nothing(db: Connection, asked: list[str]) -> None:
    keep(db)
    worker.run()
    asked.clear()
    for more in ({}, {"skip": 1}, {"currency": "USD"}):
        assert search(q="a leaking sink", **more)["meaning"]["state"] == "used"
    assert asked == ["task: search result | query: a leaking sink"]
    row = db.execute("SELECT used FROM usage_counts WHERE name = %s", [embeddings.MODEL])
    # One for each of the 4 invoices, and the search.
    assert row.fetchone() == {"used": 5}

    assert search(q="NW-1042")["meaning"]["state"] == "not_needed"
    assert len(asked) == 1


@pytest.mark.parametrize("q", ["চাল", "पानी"])
def test_a_word_with_vowel_signs_is_searched_by_meaning(
    db: Connection, asked: list[str], q: str
) -> None:
    assert search(q=q)["meaning"]["state"] == "used"


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        None,
        {"embedding": {"values": [1.0]}},
        {"embedding": {"values": ["NaN"] * 768}},
        {"embedding": {"values": [0.0] * 768}},
        # Postgres can't keep the first, and can't compare the second.
        {"embedding": {"values": [1e300] + [0.0] * 767}},
        {"embedding": {"values": [1e30] + [0.0] * 767}},
        {"embedding": {"values": [10**400] + [0] * 767}},
    ],
)
def test_half_a_vector_is_no_vector(body: Any) -> None:
    answer = embeddings.understand(body)
    assert (answer.outcome, answer.text) == ("invalid", None)


# --- Keeping it up to date ----------------------------------------------------------------------


def task(db: Connection, document: UUID) -> dict[str, Any]:
    row = db.execute(
        "SELECT status, attempts FROM jobs WHERE document_id = %s AND kind = %s", [document, EMBED]
    ).fetchone()
    assert row
    return row


def test_a_corrected_value_is_not_found_under_its_old_text(
    db: Connection, asked: list[str]
) -> None:
    document = keep(db)
    worker.run()
    assert suppliers(search(q="cedar")) == ["Cedar Ridge Plumbing"]
    assert suppliers(search(q="leaking")) == ["Cedar Ridge Plumbing"]

    change(document, 2, "supplier", "Maple Bakery")
    change(document, 2, "description", "Birthday cake", line=1)

    # At once, before any worker has run.
    for old in ("cedar", "leaking", "mixer"):
        assert search(q=old)["results"] == []
    assert suppliers(search(supplier="maple")) == ["Maple Bakery"]
    (now,) = search(q="maple")["results"]
    assert now["matches"][0]["status"] == "confirmed"
    assert search(q="leaking")["meaning"]["not_ready"] == 1

    worker.run()
    assert search(q="leaking") == {
        "results": [],
        "next": None,
        "words_skipped": [],
        "meaning": {"state": "used", "why": None, "not_ready": 0},
    }
    assert asked[-1].startswith("title: Maple Bakery | text: Birthday cake; ")


def test_only_a_changed_text_needs_a_new_vector(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    document = keep(db)
    worker.run()
    started: list[bool] = []
    monkeypatch.setattr(index, "start_worker", lambda: started.append(True))

    change(document, 2, "total", "372.60")
    change(document, 2, "supplier", None, action="accept")
    assert (started, task(db, document)["status"]) == ([], "done")

    change(document, 2, "supplier", "Maple Bakery")
    assert (started, task(db, document)["status"]) == ([True], "waiting")


def test_a_correction_is_saved_even_if_no_worker_starts(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def start() -> None:
        raise requests.ConnectionError

    document = keep(db)
    monkeypatch.setattr(index, "start_worker", start)
    change(document, 2, "supplier", "Maple Bakery")
    assert suppliers(search(q="maple")) == ["Maple Bakery"]


def test_a_change_while_the_vectors_are_made_is_not_missed(
    db: Connection, asked: list[str]
) -> None:
    document = keep(db)
    job = claim()
    assert job
    save_vectors = index.embed_invoices(job)
    # The task has read everything, and isn't marked as done yet.
    change(document, 2, "supplier", "Maple Bakery")

    assert finish(job, save_vectors) is False
    worker.run()
    assert asked[-1].startswith("title: Maple Bakery")
    assert task(db, document)["status"] == "done"


def test_reading_again_replaces_the_text_and_asks_only_about_what_is_new(
    db: Connection, asked: list[str]
) -> None:
    document = keep(db)
    worker.run()
    assert len(asked) == 4

    save(db, document, known())
    assert suppliers(search(q="cedar")) == ["Cedar Ridge Plumbing"]
    worker.run()
    # The saved answers were used, and one more search was made.
    assert len(asked) == 5
    assert search(q="cedar")["meaning"]["not_ready"] == 0

    first = known().model_copy(update={"invoices": known().invoices[:1]})
    save(db, document, first)
    assert search(q="cedar", supplier="cedar")["results"] == []


def test_deleting_a_file_deletes_what_the_search_knows(db: Connection, asked: list[str]) -> None:
    document = keep(db)
    worker.run()
    db.execute("DELETE FROM documents WHERE id = %s", [document])
    assert (count(db, "invoices"), count(db, "ai_calls"), count(db, "jobs")) == (0, 0, 0)
    assert search(q="leaking")["results"] == []


# --- A file is complete without it --------------------------------------------------------------


def look(document: UUID) -> tuple[Any, ...]:
    found = get(f"/documents/{document}")
    return found["status"], found["error"], found["paused_until"]


def test_a_failed_vector_leaves_the_file_as_it_was(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    broken(monkeypatch)
    document = keep(db)
    before = db.execute("SELECT finished_at FROM documents").fetchone()

    worker.run()

    assert task(db, document) == {"status": "failed", "attempts": 1}
    assert look(document) == ("done", None, None)
    assert db.execute("SELECT finished_at FROM documents").fetchone() == before
    status = get(f"/documents/{document}/status")
    assert status["attempts"] == 0
    # There is nothing here that a person could try again.
    body = {"what": "failed"}
    again = client.post(f"/documents/{document}/reprocess", json=body, headers=headers())
    assert (again.status_code, again.json()["detail"]) == (409, "Nothing in this file failed")


def test_waiting_for_a_limit_pauses_no_file_and_holds_nothing_up(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    every = get_settings().ai_limits
    monkeypatch.setattr(get_settings(), "ai_limits", every | {embeddings.MODEL: (100, 2)})
    document = keep(db)
    worker.run()
    assert task(db, document) == {"status": "waiting", "attempts": 0}
    assert look(document) == ("done", None, None)
    # Those that were ready before the limit are in use.
    ready = "SELECT count(embedding) AS ready FROM invoices"
    assert db.execute(ready).fetchone() == {"ready": 2}

    # The file is put together again meanwhile.
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    redo(db, "ana", document, BUILD, None)
    assert worker.run({BUILD: lambda job: lambda db: None}) == 1
    assert look(document) == ("done", None, None)


def test_a_pause_of_the_search_is_not_a_pause_of_a_file_being_read(
    db: Connection, asked: list[str]
) -> None:
    document = keep(db)
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    job = claim()
    assert job
    queue.pause(job, limits.Paused("Used up", limits.now() + timedelta(hours=5)))
    assert look(document) == ("processing", None, None)


def test_older_files_get_their_vectors_later(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(get_settings(), "gemini_api_key", "")
        document = keep(db)
        worker.run()
        assert count(db, "jobs") == 0

    worker.run()
    assert task(db, document)["status"] == "done"
    assert index.queue_missing() == 0

    # One that failed gets another chance the next day, not at every start.
    db.execute("UPDATE invoices SET embedding = NULL")
    db.execute("UPDATE jobs SET status = 'failed', finished_at = now()")
    assert index.queue_missing() == 0
    db.execute("UPDATE jobs SET finished_at = now() - interval '25 hours'")
    assert index.queue_missing() == 1


@pytest.mark.parametrize("died", [False, True])
def test_a_new_upload_goes_before_all_older_vectors(
    db: Connection, asked: list[str], died: bool
) -> None:
    waiting = {keep(db), keep(db)}
    db.execute("UPDATE jobs SET run_after = now() - interval '1 day'")
    if died:
        db.execute(
            "UPDATE jobs SET status = 'running', claim_id = gen_random_uuid(), "
            "claimed_until = now() - interval '1 hour'"
        )
    upload = add_document(db, "ben")
    add(db, "ben", upload, OPEN)
    add(db, "ben", upload, READ, [1, 2])
    jobs = [claim() for _ in range(5)]
    assert [job.kind for job in jobs if job] == [OPEN, READ, READ, EMBED, EMBED]
    assert {job.document_id for job in jobs[3:] if job} == waiting


def test_after_a_death_every_vector_is_a_go_of_its_own(db: Connection, asked: list[str]) -> None:
    keep(db)
    assert claim()
    db.execute("UPDATE jobs SET claimed_until = now() - interval '1 second'")
    job = claim()
    assert job
    assert job.died
    with pytest.raises(limits.Paused) as pause:
        index.embed_invoices(job)
    assert len(asked) == 1
    queue.pause(job, pause.value)
    # The others may be made together again.
    worker.run()
    assert len(asked) == 4
    assert task(db, job.document_id) == {"status": "done", "attempts": 2}


def test_a_file_with_many_invoices_is_done_in_several_goes(
    db: Connection, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(index, "A_GO", -1)
    document = keep(db)
    add(db, "ana", document, EMBED)
    job = claim()
    assert job
    with pytest.raises(limits.Paused) as pause:
        index.embed_invoices(job)
    assert pause.value.wait == timedelta(0)
