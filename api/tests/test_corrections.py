"""A person's decision is kept, checked at once, and never overwritten."""

import threading
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import corrections
from app.checks import sums
from app.db import Connection
from app.jobs import add
from app.jobs import queue as jobs
from app.main import app
from app.schema.result import Box, Check, DocumentResult, EmptyValue, Invoice, PagePlace
from app.settings import ROOT
from tests.auth import headers
from tests.test_database import add_document, count
from tests.test_documents import get, questions

client = TestClient(app)
# The receipt in the sample, whose lines add up to 24.00 and whose total says 26.00.
RECEIPT = 3


def known(name: str = "sample.pdf") -> DocumentResult:
    """The right answers, with the sums checked."""
    data = (ROOT / "fixtures" / f"{name}.answers.json").read_bytes()
    invoices = DocumentResult.model_validate_json(data).invoices
    return DocumentResult(schema_version=1, invoices=tuple(map(sums.check, invoices)))


def read(db: Connection, document: UUID, result: DocumentResult) -> None:
    """What a worker does when it has read the file, for the first time or again."""
    with db.transaction():
        corrections.save_result(db, "ana", document, result)


@pytest.fixture
def document(db: Connection) -> UUID:
    made: UUID = add_document(db)
    db.execute("UPDATE documents SET status = 'done', page_count = 5 WHERE id = %s", [made])
    read(db, made, known())
    return made


def invoices(document: UUID) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = get(f"/documents/{document}/results")["invoices"]
    return found


def decide(invoice: dict[str, Any], field: str, status: int = 200, **more: Any) -> dict[str, Any]:
    body = {"revision": invoice["revision"], "field": field, "action": "change"} | more
    response = client.patch(f"/invoices/{invoice['id']}", json=body, headers=headers())
    assert response.status_code == status, response.text
    answer: dict[str, Any] = response.json()
    return answer


def failed(value: dict[str, Any]) -> list[str]:
    return [check["name"] for check in value["checks"] if check["result"] == "fail"]


def without(result: DocumentResult, *positions: int) -> DocumentResult:
    kept = tuple(one for at, one in enumerate(result.invoices) if at not in positions)
    return result.model_copy(update={"invoices": kept})


# --- One decision ------------------------------------------------------------------------------


def test_a_change_is_kept_with_the_original_and_checked_at_once(document: UUID) -> None:
    before = invoices(document)[RECEIPT]
    assert "lines_add_up" in failed(before["total"])
    waiting = get(f"/documents/{document}")["to_review"]

    after = decide(before, "total", value="24.00")

    assert (after["total"]["value"], after["total"]["status"]) == ("24.00", "confirmed")
    decision = after["total"]["decision"]
    assert (decision["before"], decision["by"]) == ("26.00", "ana")
    assert after["total"]["place"] == before["total"]["place"]
    assert failed(after["total"]) == []
    assert not any("lines_add_up" in failed(line["amount"]) for line in after["line_items"])
    assert (after["id"], after["revision"]) == (before["id"], before["revision"] + 1)
    assert invoices(document)[RECEIPT] == after
    left = get(f"/documents/{document}")["to_review"]
    assert left == questions(get(f"/documents/{document}/results")) < waiting


def test_a_change_that_breaks_a_sum_shows_it_at_once(document: UUID) -> None:
    before = invoices(document)[0]
    assert failed(before["total"]) == []

    after = decide(before, "amount", line=1, value="1.00")

    assert after["line_items"][0]["amount"]["value"] == "1.00"
    assert "line_adds_up" in failed(after["line_items"][0]["quantity"])
    assert "lines_add_up" in failed(after["subtotal"])


def test_accepting_keeps_the_value_and_what_is_wrong_with_it(document: UUID) -> None:
    after = decide(invoices(document)[RECEIPT], "total", action="accept")

    assert (after["total"]["value"], after["total"]["status"]) == ("26.00", "confirmed")
    assert "lines_add_up" in failed(after["total"])


def test_the_first_reading_stays_the_original(document: UUID) -> None:
    once = decide(invoices(document)[RECEIPT], "total", value="25.00")
    twice = decide(once, "total", value="24.00")

    assert twice["total"]["decision"]["before"] == "26.00"


def test_a_value_can_be_added_and_taken_away(document: UUID) -> None:
    receipt = invoices(document)[RECEIPT]
    assert receipt["customer"]["kind"] == "empty"

    added = decide(receipt, "customer", value="  Example   Clinic ")
    assert (added["customer"]["value"], added["customer"]["place"]) == ("Example Clinic", None)
    gone = decide(added, "customer", value=None)
    assert (gone["customer"]["kind"], gone["customer"]["status"]) == ("empty", "confirmed")


@pytest.mark.parametrize(
    ("field", "typed", "value"),
    [
        ("total", "1,250.00", "1250.00"),
        ("total", "1.234", "1.234"),
        ("total", "0.00", "0.00"),
        ("invoice_date", "14 March 2026", "2026-03-14"),
        ("currency", "eur", "EUR"),
        ("supplier", "Acme\0 Ltd", "Acme Ltd"),
    ],
)
def test_what_a_person_types_is_understood(
    document: UUID, field: str, typed: str, value: str
) -> None:
    assert decide(invoices(document)[0], field, value=typed)[field]["value"] == value


@pytest.mark.parametrize(
    ("field", "typed", "says"),
    [
        ("total", "1,234", "with a point"),
        ("total", "ten", "with a point"),
        ("total", "NaN", "with a point"),
        ("total", " ", "Write a value"),
        ("invoice_date", "03/04/2026", "year-month-day"),
        ("currency", "$", "three letters"),
        ("supplier", "x" * 1001, "too long"),
    ],
)
def test_what_is_not_clear_is_never_guessed(
    document: UUID, field: str, typed: str, says: str
) -> None:
    before = invoices(document)
    assert says in decide(before[0], field, 422, value=typed)["detail"]
    assert invoices(document) == before


@pytest.mark.parametrize(
    "change",
    [
        {"field": "amount"},
        {"field": "total", "line": 1},
        {"field": "amount", "line": 99},
        {"field": "id"},
        {"field": "checks"},
        {"field": "total", "action": "accept", "value": "1.00"},
    ],
)
def test_only_a_value_that_exists_can_be_decided(
    db: Connection, document: UUID, change: dict[str, Any]
) -> None:
    change = {"value": None} | change
    decide(invoices(document)[0], change.pop("field"), 422, **change)
    assert count(db, "corrections") == 0


def test_two_edits_at_the_same_moment_give_one_conflict(db: Connection, document: UUID) -> None:
    receipt = invoices(document)[RECEIPT]
    ready = threading.Barrier(2)
    answers: list[tuple[int, str]] = []

    def edit(value: str) -> None:
        body = {"revision": receipt["revision"], "field": "total", "action": "change"}
        ready.wait()
        response = client.patch(
            f"/invoices/{receipt['id']}", json=body | {"value": value}, headers=headers()
        )
        answers.append((response.status_code, value))

    both = [threading.Thread(target=edit, args=[value]) for value in ("24.00", "25.00")]
    for one in both:
        one.start()
    for one in both:
        one.join()

    (code, value), (late, _) = sorted(answers)
    assert (code, late) == (200, 409)
    assert invoices(document)[RECEIPT]["total"]["value"] == value
    assert count(db, "corrections") == 1


# --- When the file is read again ----------------------------------------------------------------


def test_reading_again_keeps_every_kind_of_decision(db: Connection, document: UUID) -> None:
    first = decide(invoices(document)[0], "amount", line=2, value="7.77")
    receipt = invoices(document)[RECEIPT]
    choices: dict[str, dict[str, Any]] = {
        "total": {"value": "24.00"},
        "customer": {"value": "Example Clinic"},
        "supplier": {"action": "accept"},
        "invoice_date": {"value": None},
    }
    for field, more in choices.items():
        receipt = decide(receipt, field, **more)

    read(db, document, known())
    read(db, document, known())

    again = invoices(document)
    for one, now in ((first, again[0]), (receipt, again[RECEIPT])):
        ignored = {"id", "revision"}
        assert {key: now[key] for key in now.keys() - ignored} == {
            key: one[key] for key in one.keys() - ignored
        }
    assert get(f"/documents/{document}/results")["lost_corrections"] == []


def test_a_decision_follows_its_value_to_another_invoice(db: Connection, document: UUID) -> None:
    decide(invoices(document)[RECEIPT], "total", value="24.00")

    # The first two invoices are gone, so the receipt is now the second one.
    read(db, document, without(known(), 0, 1))

    found = [invoice["total"]["value"] for invoice in invoices(document)]
    assert found == [*[_total(one) for one in without(known(), 0, 1, RECEIPT).invoices], "24.00"]


def _total(invoice: Invoice) -> str:
    return str(getattr(invoice.total, "value", None))


def test_a_decision_without_its_value_is_flagged_and_can_be_dismissed(
    db: Connection, document: UUID
) -> None:
    decide(invoices(document)[RECEIPT], "total", value="24.00")
    read(db, document, without(known(), RECEIPT))

    found = get(f"/documents/{document}/results")
    [lost] = found["lost_corrections"]
    assert (lost["field"], lost["before"], lost["value"], lost["page"]) == (
        "total",
        "26.00",
        "24.00",
        5,
    )
    waiting = get(f"/documents/{document}")["to_review"]
    assert waiting == questions(found) + 1

    path = f"/corrections/{lost['id']}"
    assert client.delete(path, headers=headers()).status_code == 204
    assert get(f"/documents/{document}/results")["lost_corrections"] == []
    assert get(f"/documents/{document}")["to_review"] == waiting - 1
    assert count(db, "corrections") == 1


def test_a_lost_decision_comes_back_with_its_value(db: Connection, document: UUID) -> None:
    decide(invoices(document)[RECEIPT], "total", value="24.00")
    read(db, document, without(known(), RECEIPT))
    read(db, document, known())

    assert get(f"/documents/{document}/results")["lost_corrections"] == []
    assert invoices(document)[RECEIPT]["total"]["value"] == "24.00"


def test_a_decision_in_use_cannot_be_dismissed(db: Connection, document: UUID) -> None:
    after = decide(invoices(document)[0], "total", action="accept")
    path = f"/corrections/{after['total']['decision']['id']}"

    assert client.delete(path, headers=headers()).status_code == 409


def test_a_slightly_different_box_is_the_same_value(db: Connection, document: UUID) -> None:
    decide(invoices(document)[RECEIPT], "total", value="24.00")
    result = known()
    receipt = result.invoices[RECEIPT]
    place = getattr(receipt.total, "place", None)
    assert isinstance(place, PagePlace) and place.box
    box = place.box
    wider = Box(left=box.left - 0.003, top=box.top, right=box.right + 0.003, bottom=box.bottom)
    moved = receipt.total.model_copy(update={"place": PagePlace(page=5, box=wider)})
    changed = (*result.invoices[:RECEIPT], receipt.model_copy(update={"total": moved}))
    read(db, document, result.model_copy(update={"invoices": changed}))

    assert invoices(document)[RECEIPT]["total"]["value"] == "24.00"


def test_a_decision_made_while_a_worker_is_busy_is_kept(db: Connection, document: UUID) -> None:
    add(db, "ana", document, "build")
    job = jobs.claim()
    assert job
    # The worker has its result. Then the person decides, and only then is the result saved.
    result = known()
    decide(invoices(document)[RECEIPT], "total", value="24.00")
    jobs.finish(job, lambda db: corrections.save_result(db, "ana", document, result))

    assert invoices(document)[RECEIPT]["total"]["value"] == "24.00"


def test_a_page_keeps_its_decisions_when_the_file_is_put_together(db: Connection) -> None:
    document: UUID = add_document(db)
    whole = known()
    receipt = whole.model_copy(update={"invoices": whole.invoices[RECEIPT:]})
    corrections.save_page(db, "ana", document, 5, receipt)
    decide(invoices(document)[0], "total", value="24.00")
    corrections.save_page(db, "ana", document, 1, whole.model_copy(update={"invoices": ()}))
    assert get(f"/documents/{document}/results")["lost_corrections"] == []

    read(db, document, whole)

    assert invoices(document)[RECEIPT]["total"]["value"] == "24.00"


def test_a_corrected_cell_of_a_spreadsheet_is_found_again(db: Connection) -> None:
    document: UUID = add_document(db)
    read(db, document, known("sample.xlsx"))
    decide(invoices(document)[1], "total", value="372.60")
    decide(invoices(document)[0], "unit_price", line=2, value="3.33")
    read(db, document, known("sample.xlsx"))

    found = invoices(document)
    assert found[1]["total"]["value"] == "372.60"
    assert found[0]["line_items"][1]["unit_price"]["value"] == "3.33"


# --- The invoice as a whole ---------------------------------------------------------------------


def doubtful(*details: str) -> DocumentResult:
    checks = tuple(
        Check(name="pages_joined", result="fail", confirms=False, detail=one) for one in details
    )
    result = known()
    first = result.invoices[0].model_copy(update={"checks": checks})
    return result.model_copy(update={"invoices": (first, *result.invoices[1:])})


def test_accepted_doubts_stay_accepted_until_there_is_a_new_one(
    db: Connection, document: UUID
) -> None:
    read(db, document, doubtful("Not certain"))
    waiting = get(f"/documents/{document}")["to_review"]
    after = decide(invoices(document)[0], "checks", action="accept")
    assert after["decision"]["by"] == "ana"
    assert get(f"/documents/{document}")["to_review"] == waiting - 1

    read(db, document, doubtful("Not certain"))
    assert "decision" in invoices(document)[0]
    read(db, document, doubtful("Not certain", "A row is missing"))
    assert "decision" not in invoices(document)[0]
    assert get(f"/documents/{document}/results")["lost_corrections"] == []


def test_an_invoice_without_lines_can_be_accepted(db: Connection, document: UUID) -> None:
    nothing = EmptyValue(reason="not_printed", printed=None, label=None, place=None, checks=())
    result = known()
    bare = result.invoices[0].model_copy(update={"line_items": nothing})
    without_lines = result.model_copy(update={"invoices": (bare, *result.invoices[1:])})
    read(db, document, without_lines)
    decide(invoices(document)[0], "line_items", action="accept")

    read(db, document, without_lines)
    assert invoices(document)[0]["line_items"]["status"] == "confirmed"
    # Now there are lines after all, which nobody has looked at.
    read(db, document, known())
    assert [one["field"] for one in get(f"/documents/{document}/results")["lost_corrections"]] == [
        "line_items"
    ]


def test_sums_do_not_blame_the_document_once_they_come_out(db: Connection, document: UUID) -> None:
    wrong = Check(name="inconsistent", result="fail", confirms=False, detail="It doesn't add up")
    result = known()
    receipt = result.invoices[RECEIPT].model_copy(update={"checks": (wrong,)})
    read(
        db,
        document,
        result.model_copy(update={"invoices": (*result.invoices[:RECEIPT], receipt)}),
    )

    assert decide(invoices(document)[RECEIPT], "supplier", action="accept")["checks"]
    assert decide(invoices(document)[RECEIPT], "total", value="24.00")["checks"] == []


def test_a_charge_still_counts_when_the_sums_are_checked_again(
    db: Connection, document: UUID
) -> None:
    result = known()
    plain = DocumentResult.model_validate_json(
        (ROOT / "fixtures" / "sample.pdf.answers.json").read_bytes()
    ).invoices[RECEIPT]
    # With two for delivery, the total of 26.00 is right.
    receipt = sums.check(plain, [sums.Sum("charge", Decimal("2.00"))])
    read(
        db,
        document,
        result.model_copy(update={"invoices": (*result.invoices[:RECEIPT], receipt)}),
    )

    after = decide(invoices(document)[RECEIPT], "supplier", action="accept")
    assert failed(after["total"]) == []


def test_deleting_a_file_deletes_its_corrections(db: Connection, document: UUID) -> None:
    decide(invoices(document)[RECEIPT], "total", value="24.00")
    db.execute("DELETE FROM documents WHERE id = %s", [document])
    assert count(db, "corrections") == 0


# --- Several line values with one answer --------------------------------------------------------


def unheaded() -> DocumentResult:
    """The sample, whose receipt has no column headings, with what the layout says about it."""
    result = known()
    receipt = result.invoices[RECEIPT]
    assert isinstance(receipt.line_items, tuple)
    note = Check(name="layout", result="not_checked", confirms=True, detail="Nothing says so")
    lines = tuple(
        line.model_copy(
            update={
                name: getattr(line, name).model_copy(update={"checks": (note,)})
                for name in ("description", "quantity", "unit_price")
            }
        )
        for line in receipt.line_items
    )
    changed = sums.check(receipt.model_copy(update={"line_items": lines}))
    return result.model_copy(update={"invoices": (*result.invoices[:RECEIPT], changed)})


def accept(invoice: dict[str, Any], *values: tuple[int, str], status: int = 200) -> Any:
    body = {
        "revision": invoice["revision"],
        "values": [{"line": line, "field": field} for line, field in values],
    }
    path = f"/invoices/{invoice['id']}/accept"
    response = client.post(path, json=body, headers=headers())
    assert response.status_code == status, response.text
    return response.json()


ALL = [(line, name) for line in (1, 2) for name in ("description", "quantity", "unit_price")]


def test_lines_without_headings_are_one_question(db: Connection, document: UUID) -> None:
    read(db, document, unheaded())
    waiting = get(f"/documents/{document}")["to_review"]
    assert waiting == questions(get(f"/documents/{document}/results"))
    receipt = invoices(document)[RECEIPT]

    # One that is fixed on its own leaves the others in one question.
    fixed = decide(receipt, "quantity", line=2, value="4")
    assert get(f"/documents/{document}")["to_review"] == waiting
    after = accept(fixed, *(one for one in ALL if one != (2, "quantity")))

    assert get(f"/documents/{document}")["to_review"] == waiting - 1
    for line, name in ALL:
        value = after["line_items"][line - 1][name]
        assert value["status"] == "confirmed"
        assert value["decision"]["by"] == "ana"
    assert after["line_items"][1]["quantity"]["value"] == "4"
    # Each was decided on its own, so each survives another reading and can still be changed.
    assert count(db, "corrections") == len(ALL)
    read(db, document, unheaded())
    again = invoices(document)[RECEIPT]
    assert [again["line_items"][line - 1][name]["status"] for line, name in ALL] == [
        "confirmed"
    ] * len(ALL)
    assert decide(again, "quantity", line=1, value="5")["line_items"][0]["quantity"]["value"] == "5"


def test_only_values_that_lack_nothing_but_a_heading_are_accepted_together(
    db: Connection, document: UUID
) -> None:
    read(db, document, unheaded())
    receipt = invoices(document)[RECEIPT]

    # The amounts don't make the total, so each of them needs a look.
    accept(receipt, (1, "quantity"), (1, "amount"), status=422)
    accept(receipt, (9, "quantity"), status=422)
    accept(receipt, status=422)
    accept(receipt | {"revision": 7}, (1, "quantity"), status=409)
    # Nothing was saved by an answer that was refused.
    assert invoices(document)[RECEIPT] == receipt
    assert count(db, "corrections") == 0

    # What wasn't named stays open.
    after = accept(receipt, (1, "quantity"))
    assert after["line_items"][0]["description"]["status"] == "needs_review"
