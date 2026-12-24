"""An agent uploads a file and suggests corrections, over the real protocol. A person decides."""

import hashlib
import logging
import shlex
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from app.corrections import suggestions
from app.db import Connection
from app.documents import kinds, uploads
from app.main import app
from app.mcp import keys, tools
from app.schema.result import HEADER, LINE
from app.settings import get_settings
from app.storage import bucket
from tests.auth import headers
from tests.crash.look import SHARED, tables
from tests.test_corrections import RECEIPT, decide, invoices, known, read, without
from tests.test_database import count
from tests.test_documents import get
from tests.test_mcp import Agent, file, first, kept
from tests.test_suppliers import accept as accept_supplier
from tests.test_suppliers import named, open_suppliers
from tests.test_uploads import PDF, about, complete

client = TestClient(app)


@pytest.fixture(autouse=True)
def workers(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Counts the workers that would have started."""
    started: list[bool] = []
    monkeypatch.setattr(uploads, "start_worker", lambda: started.append(True))
    return started


@pytest.fixture
def agent(db: Connection, server: str) -> Agent:
    return Agent(server, access="full")


@pytest.fixture
def document(db: Connection) -> UUID:
    return file(db, known())


# --- Which key ---------------------------------------------------------------------------------


def test_a_read_only_key_is_refused(db: Connection, server: str, document: UUID) -> None:
    """Every tool that needs more, also one that is added later. The history says so."""
    reader = Agent(server)
    asked = {
        "start_upload": about("a.pdf", PDF),
        "suggest_correction": total(document),
    }
    needs_full = [name for name, tool in tools.TOOLS.items() if tool.needs_full]
    assert set(needs_full) == set(asked)
    # Whatever else writes something needs no more than the website's own way to look at files.
    assert {name for name, tool in tools.TOOLS.items() if tool.saves} - asked.keys() == {
        "compare_documents"
    }

    for name in needs_full:
        for arguments in (asked[name], {}):
            said = reader.refused(name, **arguments)
            assert "can only read" in said
            assert f"{get_settings().site_origin}/connect" in said

    calls = [(call["tool"], call["outcome"]) for call in get("/agent-calls")]
    assert calls == [(name, "refused") for name in reversed(needs_full) for _ in range(2)]
    assert (count(db, "documents"), count(db, "suggestions")) == (1, 0)


# --- start_upload ------------------------------------------------------------------------------


def shell(command: str, folder: Path) -> str:
    """What an agent on a person's own machine can do."""
    ran = subprocess.run(  # noqa: S603 - our own command, as an agent would run it
        ["/bin/sh", "-c", command], cwd=folder, capture_output=True, text=True, check=True
    )
    return ran.stdout


def test_an_agent_uploads_a_file_with_curl(
    db: Connection, agent: Agent, workers: list[bool], tmp_path: Path
) -> None:
    # Whoever sent the file chose its name. Each part would run something, or be a pattern.
    name = "-March'; touch ran; ' [1] {a,b} $(touch ran) `touch ran`.pdf"
    (tmp_path / name).write_bytes(PDF)
    path = shlex.quote(f"./{name}")
    asked = {
        "filename": name,
        "size_bytes": int(shell(f"wc -c < {path}", tmp_path)),
        "sha256": shell(f"sha256sum < {path}", tmp_path).split()[0],
    }

    begun = agent.ask("start_upload", **asked)
    assert begun["state"] == "send_the_file"
    assert (
        "Google's free AI reads these files, and people at Google may see them" in begun["warning"]
    )
    assert "Don't upload private documents" in begun["warning"]
    assert "deleted for good 7 days after" in begun["warning"]
    assert "within 15 minutes" in begun["what_next"]
    # Calling again too early starts nothing, and gives a link again.
    early = agent.ask("start_upload", **asked)
    assert (early["state"], early["document_id"]) == ("send_the_file", begun["document_id"])
    assert (workers, count(db, "jobs")) == ([], 0)

    # The headers that let a link store one new file, and nothing else, are in the command.
    command = early["send"]["command"]
    assert f"x-goog-content-length-range: {len(PDF)},{len(PDF)}" in command
    assert "x-goog-if-generation-match: 0" in command
    shell(command, tmp_path)
    assert [one.name for one in tmp_path.iterdir()] == [name]
    done = agent.ask("start_upload", **asked)

    assert (done["state"], done["send"]) == ("reading", None)
    assert done["document_id"] == begun["document_id"]
    assert workers == [True]
    (row,) = db.execute("SELECT kind FROM jobs").fetchall()
    assert row == {"kind": "open_file"}
    seen = agent.ask("get_document", document_id=done["document_id"])["from_documents"]
    assert (seen["status"], seen["filename"]) == ("processing", name)
    stored = bucket().blob(f"documents/{done['document_id']}/original").download_as_bytes()
    assert stored == PDF
    # And once more does nothing.
    known = agent.ask("start_upload", **asked)
    assert (known["state"], known["document_id"]) == ("already_uploaded", done["document_id"])
    assert (workers, count(db, "documents")) == ([True], 1)


def test_what_arrives_is_checked_as_on_the_website(
    db: Connection, agent: Agent, workers: list[bool]
) -> None:
    asked = about("a.pdf", PDF)
    send = agent.ask("start_upload", **asked)["send"]
    other = b"x" * len(PDF)
    # Not one byte more, and no other type.
    assert httpx.put(send["url"], content=other, headers=send["headers"]).status_code == 200

    assert "isn't the one you chose" in agent.refused("start_upload", **asked)

    assert (workers, count(db, "jobs")) == ([], 0)
    assert db.execute("SELECT status FROM documents").fetchall() == [{"status": "failed"}]
    # As on the website, it can be tried again.
    assert agent.ask("start_upload", **asked)["state"] == "send_the_file"


def test_the_limits_are_those_of_the_website(
    db: Connection, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = agent.refused("start_upload", **about("Quillfeather.docx", b"x"))
    assert "isn't supported" in said and "Quillfeather" not in said
    large = about("a.pdf", PDF) | {"size_bytes": kinds.MOST_BYTES + 1}
    assert "larger than 50 MB" in agent.refused("start_upload", **large)
    assert "`sha256`" in agent.refused("start_upload", **about("a.pdf", PDF) | {"sha256": "x"})
    assert "`owner`" in agent.refused("start_upload", **about("a.pdf", PDF), owner="ben")

    # The website and all keys share the files of a day.
    monkeypatch.setattr(get_settings(), "files_a_day_each", 1)
    website = client.post("/documents", json={"files": [about("a.pdf", PDF)]}, headers=headers())
    assert website.json()[0]["upload"]
    assert "today's limit of 1 files" in agent.refused("start_upload", **about("b.pdf", b"b"))


def test_a_worker_that_cannot_start_leaves_the_upload_to_be_finished(
    db: Connection, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError

    asked = about("a.pdf", PDF)
    send = agent.ask("start_upload", **asked)["send"]
    httpx.put(send["url"], content=PDF, headers=send["headers"])
    with monkeypatch.context() as patch:
        patch.setattr(uploads, "start_worker", broken)
        assert "Try again" in agent.refused("start_upload", **asked)
    assert agent.ask("start_upload", **asked)["state"] == "reading"


def test_the_link_is_in_the_answer_and_nowhere_else(
    db: Connection, agent: Agent, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    # The client is in this process too, and would log what it gets. That isn't ours.
    for ours in ("mcp_server", "uploads", "documents", "uvicorn"):
        logging.getLogger(ours).setLevel(logging.DEBUG)
    link = agent.ask("start_upload", **about("a.pdf", PDF))["send"]["url"]
    signature = httpx.URL(link).params["X-Goog-Signature"]

    logged = [
        one.getMessage()
        for one in caplog.records
        if not one.name.startswith(("mcp.client", "httpx", "httpcore", "sse"))
    ]
    assert signature not in "\n".join(logged)
    assert link not in "\n".join(logged)
    assert count(db, "documents") == 1
    for name in (*tables(db), *SHARED):
        assert signature not in str(kept(db, name)), name


# --- suggest_correction ------------------------------------------------------------------------


def total(document: UUID, value: str | None = "24.00", **more: Any) -> dict[str, Any]:
    """The receipt's lines add up to 24.00, and its total says 26.00."""
    receipt = invoices(document)[RECEIPT]
    asked = {
        "invoice_id": receipt["id"],
        "revision": receipt["revision"],
        "field": "total",
        "value": value,
        "reason": "The two lines are 13.50 and 10.50",
    }
    return asked | more


def everything(db: Connection) -> dict[str, dict[Any, str]]:
    """Every row of every table, exactly, except those that say that an agent did something."""
    said = {"suggestions", "agent_calls", "access_keys", "usage_counts"}
    return {name: kept(db, name) for name in tables(db).keys() - said}


def shown(document: UUID, at: int = RECEIPT) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = invoices(document)[at]["suggestions"]
    return found


def accept(
    invoice: dict[str, Any], one: dict[str, Any], status: int = 200, **more: Any
) -> dict[str, Any]:
    says = {name: one[name] for name in ("field", "line", "value")}
    return decide(invoice, status=status, **says | {"suggestion": one["id"]} | more)


def test_a_suggestion_changes_nothing(db: Connection, agent: Agent, document: UUID) -> None:
    before, website = everything(db), get(f"/documents/{document}/results")
    waiting = get(f"/documents/{document}")["to_review"]

    answer = agent.ask("suggest_correction", **total(document))

    assert answer["state"] == "waits_for_the_person"
    assert "Nothing has changed yet" in answer["what_next"]
    receipt = invoices(document)[RECEIPT]
    assert answer["open"] == (
        f"{get_settings().site_origin}/review?id={document}&invoice={receipt['id']}&field=total"
    )
    assert everything(db) == before
    assert get(f"/documents/{document}")["to_review"] == waiting
    after = get(f"/documents/{document}/results")
    (one,) = after["invoices"][RECEIPT].pop("suggestions")
    website["invoices"][RECEIPT].pop("suggestions")
    assert after == website
    assert one | {"id": None} == {
        "id": None,
        "field": "total",
        "line": None,
        "value": "24.00",
        "reason": "The two lines are 13.50 and 10.50",
        "key_name": "Claude Code",
    }
    # The agent itself still gets the value as nobody has confirmed it.
    seen = agent.ask("get_invoice", invoice_id=receipt["id"])["from_documents"]
    assert (seen["total"]["status"], seen["total"]["unconfirmed_value"]) == (
        "needs_review",
        "26.00",
    )
    assert (
        client.post("/search", json={"amount_max": "24.00"}, headers=headers()).json()["results"]
        == []
    )


def test_a_confirmed_value_takes_no_suggestion(
    db: Connection, agent: Agent, document: UUID
) -> None:
    """Neither one that the checks confirmed nor one that a person did. Nothing opens it again."""
    first_one = invoices(document)[0]
    assert first_one["total"]["status"] == "confirmed"
    decide(first_one, "supplier", action="accept")
    before = everything(db)

    for field in ("total", "supplier"):
        about_it = {"invoice_id": first_one["id"], "revision": 2, "field": field, "reason": "Look"}
        assert "is confirmed" in agent.refused("suggest_correction", **about_it, value="1.00")
        assert "is confirmed" in agent.refused("suggest_correction", **about_it, value=None)

    assert everything(db) == before
    assert count(db, "suggestions") == 0


def test_only_the_invoice_that_was_seen(db: Connection, agent: Agent, document: UUID) -> None:
    asked = total(document)
    decide(invoices(document)[RECEIPT], "customer", value="Somebody")

    assert "has changed" in agent.refused("suggest_correction", **asked)
    seen = agent.ask("get_invoice", invoice_id=asked["invoice_id"])["from_documents"]
    agent.ask("suggest_correction", **asked | {"revision": seen["revision"]})

    db.execute("UPDATE documents SET status = 'processing'")
    said = agent.refused("suggest_correction", **total(document, value="25.00"))
    assert "is being read" in said


def test_someone_elses_invoice_is_like_one_that_does_not_exist(
    db: Connection, server: str, document: UUID
) -> None:
    ben = Agent(server, "ben", access="full")
    asked = total(document)
    said = ben.refused("suggest_correction", **asked)
    assert said == ben.refused("suggest_correction", **asked | {"invoice_id": str(uuid4())})
    assert count(db, "suggestions") == 0


@pytest.mark.parametrize(
    ("asked", "says"),
    [
        ({"value": "about 24"}, "Write the amount"),
        ({"value": 24.0}, "valid string"),
        ({"value": ""}, "Write a value"),
        ({"value": "26.0"}, "what was read already"),
        ({"field": "tax", "value": None}, "what was read already"),
        ({"field": "currency", "value": "$"}, "three letters"),
        ({"field": "invoice_date", "value": "soon"}, "year-month-day"),
        ({"field": "checks"}, "`field`"),
        ({"field": "line_items"}, "`field`"),
        ({"field": "quantity"}, "needs a line"),
        ({"line": 1}, "leave the line out"),
        ({"field": "quantity", "line": 3, "value": "1"}, "no such line"),
        ({"field": "quantity", "line": 0, "value": "1"}, "`line`"),
        ({"field": "supplier", "value": "Acme\u200b Ltd"}, "nobody can see"),
        ({"field": "supplier", "value": "Acme\u202e Ltd"}, "nobody can see"),
        ({"field": "supplier", "value": "Acme\ufffd Ltd"}, "nobody can see"),
        ({"field": "supplier", "value": "x" * 1001}, "`value`"),
        ({"reason": "x" * 301}, "`reason`"),
        ({"reason": " \n "}, "say why"),
        ({"reason": "\u200b\u2060"}, "say why"),
    ],
)
def test_only_what_the_field_can_hold(
    db: Connection, agent: Agent, document: UUID, asked: dict[str, Any], says: str
) -> None:
    assert says in agent.refused("suggest_correction", **total(document) | asked)
    assert count(db, "suggestions") == 0


def test_every_value_can_be_suggested() -> None:
    kind = tools.NewSuggestion.model_json_schema()["properties"]["field"]
    assert tuple(kind["enum"]) == (*HEADER, *LINE)


def test_a_value_is_kept_as_a_persons_would_be(agent: Agent, document: UUID) -> None:
    long = "12345678901234567890.123456789"
    for field, given, saved in (
        ("total", "1,250.00", "1250.00"),
        ("subtotal", long, long),
        ("currency", "eur", "EUR"),
        ("invoice_date", "14 March 2026", "2026-03-14"),
        ("customer", "  Example   Clinic ", "Example Clinic"),
    ):
        agent.ask("suggest_correction", **total(document, field=field, value=given))
        assert shown(document)[-1]["value"] == saved


def test_what_nobody_can_see_in_a_reason_is_shown(agent: Agent, document: UUID) -> None:
    reason = "Look\u202e at\n\n<b>line</b> 2\x1b[8m"
    agent.ask("suggest_correction", **total(document, reason=reason))
    assert shown(document)[0]["reason"] == "Look\ufffd at <b>line</b> 2\ufffd[8m"


# --- Too many ----------------------------------------------------------------------------------


def test_the_same_again_is_joined(db: Connection, server: str, document: UUID) -> None:
    one, other = Agent(server, access="full"), Agent(server, access="full")
    one.ask("suggest_correction", **total(document))

    for agent, value in ((one, "24.00"), (one, "24.0"), (other, "24.00")):
        again = agent.ask("suggest_correction", **total(document, value, reason="Look again"))
        assert again["state"] == "was_there_already"

    assert [one["reason"] for one in shown(document)] == ["The two lines are 13.50 and 10.50"]
    assert count(db, "suggestions") == 1


def test_one_value_can_have_only_so_many(db: Connection, agent: Agent, document: UUID) -> None:
    for value in ("1.00", "2.00", "3.00"):
        agent.ask("suggest_correction", **total(document, value))
    assert "has had 3" in agent.refused("suggest_correction", **total(document, "4.00"))
    # Dismissing them makes no room for more about the same value.
    for one in shown(document):
        dismiss(one["id"])
    assert "has had 3" in agent.refused("suggest_correction", **total(document, "4.00"))
    agent.ask("suggest_correction", **total(document, "5.00", field="tax"))


def test_one_file_can_have_only_so_many(
    db: Connection, agent: Agent, document: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(suggestions, "EACH_FILE", 2)
    agent.ask("suggest_correction", **total(document))
    agent.ask("suggest_correction", **total(document, "1.00", field="tax"))
    full = agent.refused("suggest_correction", **total(document, "1.00", field="subtotal"))
    assert "2 suggestions wait in this file" in full
    # What is there is still joined, and another file has room.
    agent.ask("suggest_correction", **total(document))
    agent.ask("suggest_correction", **total(file(db, known())))
    dismiss(shown(document)[0]["id"])
    agent.ask("suggest_correction", **total(document, "1.00", field="subtotal"))


def test_a_person_gets_only_so_many_in_a_day(
    db: Connection, server: str, document: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "suggestions_a_day_each", 2)
    one, other = Agent(server, access="full"), Agent(server, access="full")
    one.ask("suggest_correction", **total(document))
    other.ask("suggest_correction", **total(document, "1.00", field="tax"))
    said = one.refused("suggest_correction", **total(document, "1.00", field="subtotal"))
    assert "today's 2 suggestions" in said and "UTC" in said
    assert get("/agent-calls")[0]["outcome"] == "refused"
    # The person isn't held up.
    decide(invoices(document)[RECEIPT], "subtotal", value="24.00")


# --- The person decides ------------------------------------------------------------------------


def dismiss(one: str, person: str = "ana") -> int:
    return client.delete(f"/suggestions/{one}", headers=headers(person)).status_code


def test_accepting_records_the_person_and_the_key(
    db: Connection, agent: Agent, document: UUID
) -> None:
    agent.ask("suggest_correction", **total(document))
    before = invoices(document)[RECEIPT]

    after = accept(before, before["suggestions"][0])

    assert (after["total"]["value"], after["total"]["status"]) == ("24.00", "confirmed")
    decision = after["total"]["decision"]
    assert (decision["by"], decision["before"]) == ("ana", "26.00")
    assert decision["suggested_by"] == "Claude Code"
    assert after["suggestions"] == []
    (row,) = db.execute(
        "SELECT created_by, new_value, access_keys.name FROM corrections "
        "JOIN access_keys ON access_keys.id = suggested_by"
    ).fetchall()
    assert row == {"created_by": "ana", "new_value": "24.00", "name": "Claude Code"}
    # The checks ran again, as after any correction.
    assert not [one for one in after["total"]["checks"] if one["result"] == "fail"]
    # It stays with the decision when the file is read again, and when the key is cancelled.
    read(db, document, known())
    key = get("/agent-keys")["keys"][0]["id"]
    client.delete(f"/agent-keys/{key}", headers=headers())
    still = invoices(document)[RECEIPT]["total"]["decision"]
    assert (still["by"], still["suggested_by"]) == ("ana", "Claude Code")
    # A later change is the person's own.
    own = decide(invoices(document)[RECEIPT], "total", value="25.00")["total"]["decision"]
    assert (own["by"], "suggested_by" in own) == ("ana", False)


def test_nothing_is_printed_can_be_suggested(agent: Agent, document: UUID) -> None:
    agent.ask("suggest_correction", **total(document, None))
    receipt = invoices(document)[RECEIPT]
    after = accept(receipt, receipt["suggestions"][0])["total"]
    assert (after["kind"], after["reason"], after["status"]) == (
        "empty",
        "not_printed",
        "confirmed",
    )


def test_only_what_the_person_saw_can_be_accepted(
    db: Connection, agent: Agent, document: UUID
) -> None:
    agent.ask("suggest_correction", **total(document))
    agent.ask("suggest_correction", **total(document, "1.00", field="tax"))
    receipt = invoices(document)[RECEIPT]
    of_total, of_tax = receipt["suggestions"]
    before = everything(db)

    # Another value, another field, another invoice, and one that never was.
    accept(receipt, of_total, 409, value="240.00")
    accept(receipt, of_total, 409, field="tax")
    accept(receipt, of_total | {"id": of_tax["id"]}, 409)
    accept(invoices(document)[1], of_tax, 409)
    accept(receipt, of_total | {"id": str(uuid4())}, 409)
    decide(receipt, "total", 422, action="accept", suggestion=of_total["id"])
    assert everything(db) == before

    # Accepting what was read is no acceptance of the suggestion.
    accepted = decide(receipt, "total", action="accept")
    assert accepted["total"]["value"] == "26.00"
    assert "suggested_by" not in accepted["total"]["decision"]
    assert [one["field"] for one in accepted["suggestions"]] == ["tax"]
    accept(accepted, of_total, 409)


def test_a_dismissed_one_does_not_come_back(db: Connection, agent: Agent, document: UUID) -> None:
    agent.ask("suggest_correction", **total(document))
    receipt, before = invoices(document)[RECEIPT], everything(db)
    (one,) = receipt["suggestions"]

    assert dismiss(one["id"], "ben") == dismiss(str(uuid4()), "ben") == 404
    assert dismiss(one["id"]) == dismiss(one["id"]) == 204

    assert shown(document) == []
    assert everything(db) == before, "The value waits as it did"
    accept(receipt, one, 409)
    assert "dismissed" in agent.refused("suggest_correction", **total(document))


def test_cancelling_a_key_takes_its_suggestions_away(
    db: Connection, server: str, document: UUID
) -> None:
    """One click ends a flood. The same can then come from another key."""
    agent, other = Agent(server, access="full"), Agent(server, access="full")
    agent.ask("suggest_correction", **total(document))
    receipt = invoices(document)[RECEIPT]
    (one,) = receipt["suggestions"]
    key = get("/agent-keys")["keys"][0]["id"]
    client.delete(f"/agent-keys/{key}", headers=headers())

    assert shown(document) == []
    accept(receipt, one, 409)
    again = other.ask("suggest_correction", **total(document))
    assert again["state"] == "waits_for_the_person"


# --- The value changes -------------------------------------------------------------------------


def test_a_value_that_is_settled_otherwise_needs_no_suggestion(
    agent: Agent, document: UUID
) -> None:
    agent.ask("suggest_correction", **total(document, "14.00", field="amount", line=1))
    agent.ask("suggest_correction", **total(document, "Flat whites", field="description", line=1))
    receipt = invoices(document)[RECEIPT]
    amount, _ = receipt["suggestions"]

    # The lines now make the total, so nobody asks about the amounts any more.
    after = decide(receipt, "total", value="24.00")

    assert after["line_items"][0]["amount"]["status"] == "confirmed"
    assert [one["field"] for one in after["suggestions"]] == ["description"]
    accept(after, amount, 409)


@pytest.mark.parametrize("gone", [(), (0,), (RECEIPT,)])
def test_reading_again_or_joining_leaves_no_suggestion_behind(
    db: Connection, agent: Agent, document: UUID, gone: tuple[int, ...]
) -> None:
    """The invoices are new ones then, and may be in another order."""
    agent.ask("suggest_correction", **total(document))
    receipt = invoices(document)[RECEIPT]

    read(db, document, without(known(), *gone))

    assert count(db, "suggestions") == 0
    assert not any(one["suggestions"] for one in invoices(document))
    accept(receipt, receipt["suggestions"][0], 404)
    if RECEIPT not in gone:
        before = first(document, RECEIPT - len(gone))
        assert before != receipt["id"]


def test_the_website_can_finish_what_an_agent_began(
    db: Connection, agent: Agent, workers: list[bool]
) -> None:
    begun = agent.ask("start_upload", **about("a.pdf", PDF))
    send = begun["send"]
    httpx.put(send["url"], content=PDF, headers=send["headers"])
    assert complete(begun["document_id"]).json()["status"] == "processing"
    assert agent.ask("start_upload", **about("a.pdf", PDF))["state"] == "already_uploaded"
    assert workers == [True]


def test_the_history_and_the_log_hold_nothing_of_a_suggestion(
    db: Connection, server: str, document: UUID, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    agent = Agent(server, access="full")
    words = "-".join(("Quillfeather", "says"))
    agent.ask("suggest_correction", **total(document, words, field="customer", reason=words))
    agent.refused("suggest_correction", **total(document, words, field="tax", reason=words))
    agent.refused("start_upload", **about(f"{words}.exe", b"x"))
    history = str(db.execute("SELECT * FROM agent_calls").fetchall())
    assert words not in history and words not in caplog.text
    assert hashlib.sha256(b"x").hexdigest() not in history
    assert keys.START not in caplog.text


# --- The same supplier on several invoices -----------------------------------------------------


def test_a_suggestion_is_never_accepted_for_another_invoice(db: Connection, agent: Agent) -> None:
    """One answer can settle the same supplier on all three. A suggestion is about one of them."""
    document = file(db, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    left, middle, right = invoices(document)
    about_it = {"invoice_id": middle["id"], "revision": 1, "field": "supplier"}
    agent.ask("suggest_correction", **about_it, value="Acme Paper Ltd", reason="See the footer")
    waiting = get(f"/documents/{document}")["to_review"]
    assert [len(one["suggestions"]) for one in invoices(document)] == [0, 1, 0]
    (one,) = invoices(document)[1]["suggestions"]

    accept(left, one, 409)
    # Accepting the name that is printed for all of them takes nothing from the agent.
    accept_supplier(document, left, middle, right)
    assert open_suppliers(document) == []
    now = invoices(document)
    assert [one["supplier"]["value"] for one in now] == ["Acme Ltd"] * 3
    assert not any("suggested_by" in one["supplier"]["decision"] for one in now)
    accept(now[1], one, 409)

    # The person takes that back, so the other two are open again, and only one has a suggestion.
    decide(now[0], "supplier", value="Bee")
    now = invoices(document)
    assert [len(one["suggestions"]) for one in now] == [0, 1, 0]
    accept(now[1], one)
    names = [one["supplier"]["value"] for one in invoices(document)]
    assert (names, open_suppliers(document)) == (["Bee", "Acme Paper Ltd", "Acme Ltd"], [2])
    assert get(f"/documents/{document}")["to_review"] == waiting
