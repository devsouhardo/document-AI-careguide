"""Every endpoint refuses strangers, and hides one person's records from another."""

import base64
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app import results
from app.comparisons import store
from app.db import Connection
from app.files.steps import OPEN
from app.jobs import add
from app.main import app
from app.mcp import keys
from app.schema.result import DocumentResult
from app.settings import ROOT, get_settings
from tests.auth import headers, token
from tests.test_database import add_document

client = TestClient(app)


def add_finished_document(db: Connection, owner: str) -> UUID:
    document = add_document(db, owner)
    db.execute("UPDATE documents SET status = 'done', page_count = 2 WHERE id = %s", [document])
    return document


def add_read_page(db: Connection, owner: str) -> UUID:
    document = add_finished_document(db, owner)
    db.execute(
        "INSERT INTO pages (owner_id, document_id, page_number, text, text_source, width, height) "
        "VALUES (%s, %s, 2, '', 'digital', 612, 792)",
        [owner, document],
    )
    return document


def add_opened_document(db: Connection, owner: str) -> UUID:
    document = add_finished_document(db, owner)
    add(db, owner, document, OPEN)
    return document


def add_invoice(db: Connection, owner: str) -> UUID:
    known = (ROOT / "fixtures" / "trap-missing-tax.pdf.answers.json").read_bytes()
    document = add_finished_document(db, owner)
    results.save(db, owner, document, DocumentResult.model_validate_json(known))
    return results.revisions(db, document)[0][0]


def add_receipt(db: Connection, owner: str) -> UUID:
    """An invoice with a quantity that lacks nothing but a column heading."""
    invoice = add_invoice(db, owner)
    quantity = db.execute(
        "UPDATE evidence SET status = 'needs_review' FROM line_items "
        "WHERE line_items.id = line_item_id AND evidence.invoice_id = %s "
        "AND position = 1 AND field = 'quantity' RETURNING evidence.id",
        [invoice],
    ).fetchone()
    assert quantity
    db.execute("DELETE FROM check_results WHERE evidence_id = %s", [quantity["id"]])
    db.execute(
        "INSERT INTO check_results (owner_id, evidence_id, position, name, result, confirms, "
        "detail) VALUES (%s, %s, 1, 'layout', 'not_checked', true, 'Nothing says so')",
        [owner, quantity["id"]],
    )
    return invoice


def add_unconfirmed_supplier(db: Connection, owner: str) -> UUID:
    """A file with one invoice, whose supplier lacks nothing but a confirmation."""
    invoice = add_invoice(db, owner)
    row = db.execute(
        "INSERT INTO check_results (owner_id, evidence_id, position, name, result, confirms) "
        "SELECT owner_id, id, 99, 'as_printed', 'pass', false FROM evidence "
        "WHERE invoice_id = %s AND field = 'supplier' "
        "RETURNING (SELECT document_id FROM invoices WHERE id = %s)",
        [invoice, invoice],
    ).fetchone()
    assert row
    return UUID(str(row["document_id"]))


def its_invoices(db: Connection, document: UUID) -> dict[str, Any]:
    known = results.revisions(db, document)
    return {"invoices": [{"id": str(id), "revision": revision} for id, revision in known]}


def add_lost_correction(db: Connection, owner: str) -> UUID:
    row = db.execute(
        "INSERT INTO corrections (owner_id, document_id, field, created_by, placed) "
        "VALUES (%s, %s, 'total', %s, false) RETURNING id",
        [owner, add_document(db, owner), owner],
    ).fetchone()
    assert row
    return UUID(str(row["id"]))


def add_suggestion(db: Connection, owner: str) -> UUID:
    row = db.execute(
        "INSERT INTO suggestions (owner_id, invoice_id, field, value, reason, key_id) "
        "VALUES (%s, %s, 'tax', '1.00', 'It says so', %s) RETURNING id",
        [owner, add_invoice(db, owner), add_key(db, owner)],
    ).fetchone()
    assert row
    return UUID(str(row["id"]))


def add_comparison(db: Connection, owner: str) -> UUID:
    two = add_finished_document(db, owner), add_finished_document(db, owner)
    return store.make(db, owner, *two)[0]


def add_key(db: Connection, owner: str) -> UUID:
    return keys.make_key(keys.NewKey(name="Claude Code"), owner).id


# Open to anyone, on purpose.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/openapi.json"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
}

# For agents, which bring a key instead of a session. test_mcp.py tries it.
BY_KEY = {("ANY", "/mcp")}

# Every other endpoint, and how to make the record it loads. None when it loads no record.
PRIVATE: dict[tuple[str, str], Callable[[Connection, str], UUID] | None] = {
    ("GET", "/ready"): None,
    ("GET", "/documents"): None,
    # Its own tests are in test_search.py.
    ("POST", "/search"): None,
    ("POST", "/documents"): None,
    ("GET", "/documents/{document_id}"): add_document,
    ("DELETE", "/documents/{document_id}"): add_document,
    ("POST", "/documents/{document_id}/complete"): add_finished_document,
    ("GET", "/documents/{document_id}/status"): add_document,
    ("GET", "/documents/{document_id}/results"): add_document,
    ("GET", "/documents/{document_id}/sheets"): add_document,
    ("GET", "/documents/{document_id}/pages/{page}/image"): add_read_page,
    ("PUT", "/documents/{document_id}/pages/{page}/start"): add_finished_document,
    ("POST", "/documents/{document_id}/reprocess"): add_opened_document,
    ("POST", "/documents/{document_id}/accept-supplier"): add_unconfirmed_supplier,
    ("PATCH", "/invoices/{invoice_id}"): add_invoice,
    ("POST", "/invoices/{invoice_id}/accept"): add_receipt,
    ("DELETE", "/corrections/{correction_id}"): add_lost_correction,
    ("DELETE", "/suggestions/{suggestion_id}"): add_suggestion,
    # Its two files are named in the body. test_comparisons.py tries those of someone else.
    ("POST", "/comparisons"): None,
    ("GET", "/comparisons/{comparison_id}"): add_comparison,
    ("PUT", "/comparisons/{comparison_id}/decisions"): add_comparison,
    # Its own tests are in test_demo.py.
    ("POST", "/demo/reset"): None,
    ("GET", "/agent-keys"): None,
    ("POST", "/agent-keys"): None,
    ("DELETE", "/agent-keys/{key_id}"): add_key,
    # Its own tests are in test_mcp.py.
    ("GET", "/agent-calls"): None,
}


# What an endpoint needs besides the record, so that only the record can be missing. A function
# makes it for that record.
BODIES: dict[tuple[str, str], Any] = {
    ("POST", "/documents/{document_id}/accept-supplier"): its_invoices,
    ("PUT", "/documents/{document_id}/pages/{page}/start"): {"choice": "join"},
    ("POST", "/documents/{document_id}/reprocess"): {"what": "all"},
    ("PATCH", "/invoices/{invoice_id}"): {"revision": 1, "field": "total", "action": "accept"},
    ("PUT", "/comparisons/{comparison_id}/decisions"): {"left": 1, "right": 1, "same": None},
    ("POST", "/invoices/{invoice_id}/accept"): {
        "revision": 1,
        "values": [{"line": 1, "field": "quantity"}],
    },
}


@pytest.fixture(autouse=True)
def no_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.documents.start_worker", lambda: None)


def forged() -> str:
    """A token with a changed owner that keeps the real signature."""
    head, body, signature = token("ben").split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    changed = base64.urlsafe_b64encode(json.dumps(claims | {"sub": "ana"}).encode())
    return f"{head}.{changed.decode().rstrip('=')}.{signature}"


def bad_tokens() -> dict[str, str | None]:
    now = int(time.time())
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return {
        "missing": None,
        "not a token": "hello",
        "expired": token(exp=now - 60),
        "not valid yet": token(nbf=now + 60),
        "signed by someone else": token(key=stranger),
        "changed after signing": forged(),
        "unsigned": jwt.encode({"sub": "ana", "exp": now + 60}, "", "none"),
        "another Clerk app": token(iss="https://other.clerk.accounts.dev"),
        "another website": token(azp="https://evil.example"),
        "no website": token(azp=None),
        "no expiry": token(exp=None),
        "no person": token(sub=None),
        "blank person": token(sub=""),
    }


def endpoints() -> set[tuple[str, str]]:
    return {
        (method, str(route.path))
        for route in iter_route_contexts(app.routes)
        for method in (route.methods or {"ANY"}) - {"HEAD"}
    }


def test_every_endpoint_is_listed_here() -> None:
    listed = PUBLIC | BY_KEY | PRIVATE.keys()

    assert endpoints() == listed, "Add new endpoints to PRIVATE, with the record they load"
    unproved = [key for key in PRIVATE if "{" in key[1] and PRIVATE[key] is None]
    assert unproved == [], "An endpoint with an ID needs a record to test against"


@pytest.mark.parametrize("endpoint", PRIVATE, ids=" ".join)
@pytest.mark.parametrize("kind", bad_tokens())
def test_every_endpoint_refuses_a_bad_token(endpoint: tuple[str, str], kind: str) -> None:
    method, path = endpoint
    bad = bad_tokens()[kind]
    response = client.request(
        method,
        path.replace("{document_id}", str(uuid4())),
        headers={"Authorization": f"Bearer {bad}"} if bad else {},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in first"}


@pytest.mark.parametrize("endpoint", [key for key in PRIVATE if PRIVATE[key]], ids=" ".join)
def test_a_second_person_finds_nothing(db: Connection, endpoint: tuple[str, str]) -> None:
    method, path = endpoint
    make = PRIVATE[endpoint]
    assert make
    record = make(db, "ana")
    body = BODIES.get(endpoint)
    if callable(body):
        body = body(db, record)
    path = path.replace("{page}", "2")
    mine = path.replace(path[path.index("{") : path.index("}") + 1], str(record))
    none = path.replace(path[path.index("{") : path.index("}") + 1], str(uuid4()))

    stranger = client.request(method, mine, headers=headers("ben"), json=body)
    missing = client.request(method, none, headers=headers("ben"), json=body)

    assert stranger.status_code == missing.status_code == 404
    assert stranger.json() == missing.json()
    assert client.request(method, mine, headers=headers("ana"), json=body).status_code < 300


def test_one_person_can_only_send_so_many_requests_a_minute(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "requests_a_minute_each", 2)
    clock = [600.0]
    monkeypatch.setattr("app.auth.token.monotonic", lambda: clock[0])

    def ask(person: str) -> int:
        return client.get("/documents", headers=headers(person)).status_code

    site = {"Origin": get_settings().site_origin}
    assert [ask("ana") for _ in range(3)] == [200, 200, 429]
    assert ask("ben") == 200
    clock[0] += 45.5
    refused = client.get("/documents", headers=headers() | site)
    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "15")
    # A browser only shows it to the website when it is named here.
    assert "Retry-After" in refused.headers["access-control-expose-headers"]
    clock[0] += 15
    assert ask("ana") == 200


def test_an_owner_in_the_request_changes_nothing(db: Connection) -> None:
    document = add_document(db, "ana")
    response = client.get(
        f"/documents/{document}",
        params={"owner": "ana", "owner_id": "ana"},
        headers=headers("ben") | {"X-Owner": "ana"},
    )

    assert response.status_code == 404


def test_a_document_never_shows_its_owner_or_where_it_is_stored(db: Connection) -> None:
    body = client.get(f"/documents/{add_document(db)}", headers=headers()).json()

    shown = {"id", "filename", "status", "page_count", "error", "created_at", "kept_until"}
    assert body.keys() == shown | {"paused_until", "paused_why", "reading", "invoices", "to_review"}


def test_sign_in_that_cannot_be_checked_is_not_a_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    class Down:
        def get_signing_key_from_jwt(self, token: str) -> None:
            raise jwt.PyJWKClientConnectionError("no answer")

    monkeypatch.setattr("app.auth.token.signing_keys", Down)

    assert client.get("/ready", headers=headers()).status_code == 503
