"""An invoice that was uploaded before is flagged, but only when all of it is the same."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import results
from app.db import Connection
from app.main import app
from app.schema.result import DocumentResult, EmptyValue, Invoice
from tests.auth import headers
from tests.test_database import add_document
from tests.test_sums import invoice, nothing, shown


def add(db: Connection, *invoices: Invoice, owner: str = "ana", later: int = 0) -> UUID:
    """A finished file with these invoices, uploaded some minutes after the first."""
    document: UUID = add_document(db, owner)
    results.save(db, owner, document, DocumentResult(schema_version=1, invoices=invoices))
    db.execute(
        "UPDATE documents SET status = 'done', filename = %s, created_at = created_at + %s "
        "WHERE id = %s",
        [f"file-{later}.pdf", timedelta(minutes=later), document],
    )
    return document


def flags(document: UUID, owner: str = "ana") -> list[list[str]]:
    reply = TestClient(app).get(f"/documents/{document}/results", headers=headers(owner))
    assert reply.status_code == 200
    return [
        [check["detail"] for check in one["checks"] if check["name"] == "duplicate"]
        for one in reply.json()["invoices"]
    ]


def changed(**fields: Any) -> Invoice:
    return invoice(total="5.00").model_copy(update=fields)


def test_the_second_upload_is_flagged_and_not_the_first(db: Connection) -> None:
    # The second one was read first.
    second = add(db, invoice(total="5.00"), later=1)
    first = add(db, invoice(total="5.00"))

    assert flags(first) == [[]]
    assert flags(second) == [["The same invoice is already in file-0.pdf"]]
    db.execute("DELETE FROM documents WHERE id = %s", [first])
    assert flags(second) == [[]]


def test_two_scans_of_one_paper_differ_a_little(db: Connection) -> None:
    add(db, changed(supplier=shown("ACME, Inc."), invoice_number=shown("A 1")))
    again = add(db, changed(supplier=shown("Acme Inc")), later=1)
    assert flags(again)[0]


@pytest.mark.parametrize(
    "other",
    [
        {"supplier": shown("Bolt")},
        {"invoice_number": shown("A-2")},
        {"invoice_date": nothing()},
        {"supplier": nothing()},
        {"total": nothing()},
        {"invoice_number": nothing()},
    ],
)
def test_a_number_alone_is_never_enough(db: Connection, other: dict[str, Any]) -> None:
    add(db, invoice(total="5.00"))
    assert flags(add(db, changed(**other), later=1)) == [[]]


def test_receipts_have_no_number_to_compare(db: Connection) -> None:
    add(db, changed(invoice_number=nothing()))
    assert flags(add(db, changed(invoice_number=nothing()), later=1))[0]
    # A number that can't be read could be another one.
    lost: EmptyValue = nothing("unreadable")
    assert flags(add(db, changed(invoice_number=lost), later=2)) == [[]]


def test_the_same_invoice_twice_in_one_file(db: Connection) -> None:
    document = add(
        db, invoice(total="5.00"), changed(supplier=shown("Bolt")), invoice(total="5.00")
    )
    assert flags(document) == [[], [], ["The same invoice is already in this file, as invoice 1"]]


def test_nobody_learns_about_the_files_of_others(db: Connection) -> None:
    add(db, invoice(total="5.00"), owner="ben")
    assert flags(add(db, invoice(total="5.00"), later=1)) == [[]]


def test_a_file_with_many_invoices_takes_no_more_queries(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One query for each invoice made the review of 1,000 pages too slow to use."""

    def queries(count: int, later: int) -> int:
        many = [
            invoice(total=f"{one}.00").model_copy(
                update={"invoice_number": shown(f"{later}-{one}")}
            )
            for one in range(1, count + 1)
        ]
        document = add(db, *many, later=later)
        asked = 0
        real = psycopg.Connection.execute

        def execute(self: Any, *about: Any, **more: Any) -> Any:
            nonlocal asked
            asked += 1
            return real(self, *about, **more)

        with monkeypatch.context() as patch:
            patch.setattr(psycopg.Connection, "execute", execute)
            assert flags(document) == [[]] * count
        return asked

    assert queries(2, later=1) == queries(30, later=2)
