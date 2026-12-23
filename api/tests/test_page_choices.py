"""Pages joined into invoices, from real replies and by hand."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest
from evals import run as evals
from evals.files import every_file
from fastapi.testclient import TestClient

from app import results, worker
from app.db import Connection
from app.extraction import gemini
from app.extraction.assemble import ReadPage, assemble
from app.extraction.grouping import Choice
from app.extraction.reply import PageReply
from app.files.page import Word
from app.main import app
from app.schema.result import LINE, DocumentResult, Invoice
from app.settings import ROOT
from tests.auth import headers
from tests.test_database import add_document
from tests.test_extraction import answer
from tests.test_pdf import upload

FIXTURES = ROOT / "fixtures"


def pages(found: Sequence[Invoice]) -> list[tuple[int, ...]]:
    return [invoice.pages for invoice in found]


# --- Real replies ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["sample.pdf", "mixed-10.pdf", "mixed-15.pdf"])
def test_saved_replies_become_the_known_invoices(name: str) -> None:
    read = evals.read([one for one in every_file() if one.file == f"fixtures/{name}"])
    known = DocumentResult.model_validate_json((FIXTURES / f"{name}.answers.json").read_bytes())

    found = evals.results_of(read)[f"fixtures/{name}"]

    def outline(result: DocumentResult) -> list[Any]:
        return [
            (
                invoice.pages,
                getattr(invoice.invoice_number, "printed", None),
                [
                    [getattr(getattr(line, field), "printed", None) for field in LINE]
                    for line in invoice.line_items
                ]
                if isinstance(invoice.line_items, tuple)
                else None,
            )
            for invoice in result.invoices
        ]

    assert outline(found) == outline(known), "After changing a prompt, run `make eval` first"
    checks = [check for invoice in found.invoices for check in invoice.checks]
    assert {check.result for check in checks} == {"pass"}


# --- By hand -----------------------------------------------------------------------------------


@pytest.fixture
def joined(db: Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> UUID:
    """Two pages of one file, which both say that they are invoice NW-1042."""
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    monkeypatch.setattr(gemini, "ask", lambda request, shape, model=None: answer("normal"))
    document = add_document(db)
    upload(db, document, (FIXTURES / "sample.pdf").read_bytes())
    monkeypatch.setattr("app.extraction.steps.assemble", only_two(document))
    worker.run()
    return document


def only_two(document: UUID) -> Any:
    def two(read: list[ReadPage], choices: dict[int, Choice] | None = None) -> DocumentResult:
        return assemble([changed(page) for page in read[:2]], choices)

    def changed(page: ReadPage) -> ReadPage:
        reply = page.reply.model_dump()
        # The second page has other lines, or it would be a copy. Its own "Page 1 of 2" is left out.
        reply["invoices"][0]["lines"] = reply["invoices"][0]["lines"][page.number - 1 :]
        words: tuple[Word, ...] = tuple(page.words)
        return ReadPage(page.number, "", words, PageReply.model_validate(reply))

    return two


def choose(document: UUID, page: int, choice: str) -> int:
    return (
        TestClient(app)
        .put(
            f"/documents/{document}/pages/{page}/start",
            json={"choice": choice},
            headers=headers(),
        )
        .status_code
    )


def test_a_person_can_split_and_join_without_a_new_reading(db: Connection, joined: UUID) -> None:
    calls = db.execute("SELECT count(*) FROM ai_calls").fetchone()
    assert pages(results.load(db, joined).invoices) == [(1, 2)]

    assert choose(joined, 2, "split") == 202
    row = db.execute("SELECT status FROM documents").fetchone()
    assert row == {"status": "processing"}
    assert choose(joined, 2, "join") == 409, "It is still being put together"
    worker.run()
    assert pages(results.load(db, joined).invoices) == [(1,), (2,)]

    assert choose(joined, 2, "join") == 202
    worker.run()
    (invoice,) = results.load(db, joined).invoices
    joins = [check.detail for check in invoice.checks if check.name == "pages_joined"]
    assert joins == ["You joined page 2 to page 1"]
    assert db.execute("SELECT count(*) FROM ai_calls").fetchone() == calls


def test_only_a_page_that_exists_can_begin_an_invoice(db: Connection, joined: UUID) -> None:
    assert choose(joined, 6, "split") == 404
    assert choose(joined, 1, "split") == 422
    assert choose(joined, 2, "both") == 422
