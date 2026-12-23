"""The report about a file that the live site has read."""

import json
from uuid import UUID

import pytest
from evals import live

from app import results
from app.db import Connection
from tests.test_database import add_document
from tests.test_documents import done, known


def add_task(db: Connection, document: UUID, kind: str, page: int | None, *, end: int) -> None:
    """A finished task, all of them created at once and done `end` seconds after that."""
    db.execute(
        "INSERT INTO jobs (owner_id, document_id, kind, page_number, status, attempts, created_at, "
        "finished_at) SELECT owner_id, id, %s, %s, 'done', 1, created_at + interval '2 seconds', "
        "created_at + interval '2 seconds' + make_interval(secs => %s) "
        "FROM documents WHERE id = %s",
        [kind, page, end, document],
    )


def test_a_report_says_where_the_time_went_and_what_was_wrong(db: Connection) -> None:
    right = known()
    found = right.model_copy(update={"invoices": right.invoices[:-1]})
    document = done(db, result=found)
    db.execute("UPDATE documents SET filename = 'sample.pdf' WHERE id = %s", [document])
    add_task(db, document, "inspect_file", None, end=5)
    add_task(db, document, "extract_page", 1, end=12)
    add_task(db, document, "extract_page", 2, end=20)

    report = live.measure(db, document)

    assert report["seconds"] == {
        "upload": 2.0,
        "reading": 20.0,
        "stages": {
            "inspect_file": {"tasks": 1, "first_done": 5.0, "last_done": 5.0},
            "extract_page": {"tasks": 2, "first_done": 12.0, "last_done": 20.0},
        },
    }
    # The overlooked invoice has no flag that points at it.
    assert report["silent_errors"][0] > 0
    assert {one["outcome"] for one in report["mistakes"]} == {"missed"}
    assert json.dumps(report, default=str)


def test_a_file_that_is_still_being_read_gets_no_report(db: Connection) -> None:
    document = add_document(db, "ana")
    results.save(db, "ana", document, known())
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    with pytest.raises(SystemExit):
        live.measure(db, document)
