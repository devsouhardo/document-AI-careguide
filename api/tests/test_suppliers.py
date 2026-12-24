"""One answer settles the same supplier on every invoice of a file, and nothing more than that."""

import threading
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from evals.files import every_file
from evals.run import read as read_saved
from evals.run import results_of
from evals.score import score, summarize
from fastapi.testclient import TestClient

from app import results
from app.checks import suppliers
from app.checks.evidence import Evidence
from app.db import Connection
from app.extraction.assemble import ReadPage, assemble
from app.extraction.places import Places
from app.extraction.reply import PageReply
from app.files.page import Word
from app.main import app
from app.schema.result import Box, Check, DocumentResult, PagePlace, PrintedValue
from tests.auth import headers
from tests.test_corrections import decide, invoices, known, read
from tests.test_database import add_document, count
from tests.test_documents import get, questions

client = TestClient(app)
EXACT = Check(name="as_printed", result="pass", confirms=False, detail=None)
NO_LABEL = Check(name="label", result="not_checked", confirms=True, detail="There is no label")
WRONG = Check(name="two_readings", result="fail", confirms=False, detail="OCR read Acne")


# --- What the page shows ------------------------------------------------------------------------


def page(*rows: str) -> Evidence:
    """Words of the same height, each row below the one before."""
    words = []
    for number, row in enumerate(rows):
        left = 0.1
        for text in row.split(" "):
            # An empty text makes a wide gap.
            right = left + 0.01 * max(len(text), 4)
            top = 0.1 + 0.03 * number
            if text:
                box = Box(left=left, top=top, right=right, bottom=top + 0.02)
                words.append(Word(text=text, box=box))
            left = right + 0.005
    return Evidence(Places(words))


def exact(printed: str, *rows: str) -> str:
    shown = page(*rows)
    return suppliers.check(shown, printed, shown.places.find(printed)[0]).result


@pytest.mark.parametrize(
    ("copied", "rows"),
    [
        ("Acme Ltd", ["Acme Ltd"]),
        ("Acme Ltd.", ["Acme Ltd."]),
        # Where a line ends is no part of the name, however the AI copied it.
        ("Acme Paper Supplies", ["Acme Paper", "Supplies"]),
        ("Acme Paper\nSupplies", ["Acme Paper", "Supplies"]),
        ("Acme  Ltd", ["Acme Ltd"]),
        ("Acme Ltd", ["From: Acme Ltd", "1 Main Street"]),
        ("Acme Ltd", ["Acme Ltd    INVOICE"]),
        ("Acme Ltd", ["Acme Ltd", "accounts@acme.example"]),
        ("Acme Ltd", ["Acme Ltd", "", "Riverside"]),
        ("Acme Ltd", ["Acme Ltd", "        Riverside"]),
    ],
)
def test_the_name_is_exactly_what_is_printed(copied: str, rows: list[str]) -> None:
    assert exact(copied, *rows) == "pass"


@pytest.mark.parametrize(
    ("copied", "rows"),
    [
        # All of these are found on the page, because finding is less strict.
        ("Acme Ltd", ["ACME LTD"]),
        ("Acme Ltd", ["Acme Ltd."]),
        ("Acme Ltd.", ["Acme Ltd"]),
        ("AcmeLtd", ["Acme Ltd"]),
        ("Acme Ltd", ["Acme Ltd Holdings"]),
        ("Acme Ltd", ["The Acme Ltd"]),
        # The name may go on in the next line, or begin in the one before.
        ("Alder Stationery", ["Alder Stationery", "Holdings Ltd"]),
        ("Alder Stationery", ["Alder Stationery", "Beteiligungen"]),
        ("Alder Stationery", ["Northern", "Alder Stationery"]),
    ],
)
def test_any_other_letter_is_another_name(copied: str, rows: list[str]) -> None:
    assert exact(copied, *rows) == "not_checked"


def test_only_the_word_continued_may_follow_on_another_page() -> None:
    def repeated(*rows: str) -> bool:
        shown = page(*rows)
        return suppliers.repeats(shown, "Acme Ltd", shown.places.find("Acme Ltd")[0])

    assert repeated("Acme Ltd")
    assert repeated("Acme Ltd, continued")
    assert not repeated("ACME LTD, continued")
    assert not repeated("Acme Ltd, Holdings")
    assert not repeated("Acme Ltd.")
    assert not repeated("Acme Ltd", "Holdings")


@pytest.mark.parametrize(
    ("second", "certain"),
    [("Alder Ltd", True), ("Alder Ltd, continued", True), ("ALDER LTD", False)],
)
def test_every_page_must_show_the_name_in_the_same_way(second: str, certain: bool) -> None:
    """The AI wrote the same name for both pages, whatever the second one shows."""
    cell = {"printed": None, "label": None, "why_empty": "not_printed"}
    fields = ("invoice_number", "invoice_date", "supplier", "customer", "currency")
    invoice = {name: cell for name in (*fields, "subtotal", "tax", "total")}
    invoice["supplier"] = cell | {"printed": "Alder Ltd", "why_empty": None}
    invoice["invoice_number"] = cell | {"printed": "A-1001", "why_empty": None}
    columns = dict.fromkeys(("description", "quantity", "unit_price", "amount"))
    whole = {"invoices": [invoice | {"columns": columns, "lines": []}]}
    reply = PageReply.model_validate(whole)
    pages = [
        ReadPage(number, " ".join(rows), page(*rows).places.words, reply)
        for number, rows in enumerate(
            (["Alder Ltd", "", "Invoice A-1001"], [second, "", "Invoice A-1001"]), start=1
        )
    ]
    (found,) = assemble(pages, {2: "join"}).invoices
    assert found.pages == (1, 2)
    assert suppliers.is_certain(found.supplier) is certain


# --- One answer --------------------------------------------------------------------------------


def named(*names: str, checks: Sequence[Check] = (NO_LABEL, EXACT)) -> DocumentResult:
    """Invoices that differ in nothing but their page and the supplier printed on it."""
    first = known().invoices[0]
    found = []
    for number, name in enumerate(names, start=1):
        place = PagePlace(page=number, box=Box(left=0.1, top=0.1, right=0.3, bottom=0.2))
        supplier = PrintedValue[str](
            printed=name, value=name, label=None, place=place, checks=tuple(checks)
        )
        found.append(first.model_copy(update={"supplier": supplier, "pages": (number,)}))
    return DocumentResult(schema_version=1, invoices=tuple(found))


def with_checks(result: DocumentResult, at: int, *checks: Check) -> DocumentResult:
    changed = list(result.invoices)
    supplier = changed[at].supplier.model_copy(update={"checks": checks})
    changed[at] = changed[at].model_copy(update={"supplier": supplier})
    return result.model_copy(update={"invoices": tuple(changed)})


@pytest.fixture
def document(db: Connection) -> UUID:
    made: UUID = add_document(db)
    db.execute("UPDATE documents SET status = 'done', page_count = 5 WHERE id = %s", [made])
    return made


def accept(document: UUID, *seen: dict[str, Any], status: int = 200) -> Any:
    body = {"invoices": [{"id": one["id"], "revision": one["revision"]} for one in seen]}
    path = f"/documents/{document}/accept-supplier"
    response = client.post(path, json=body, headers=headers())
    assert response.status_code == status, response.text
    return response.json()


def waiting(document: UUID) -> int:
    """What the API counts, which must be what its own results say."""
    left: int = get(f"/documents/{document}")["to_review"]
    assert left == questions(get(f"/documents/{document}/results"))
    return left


def open_suppliers(document: UUID) -> list[int]:
    return [
        at
        for at, one in enumerate(invoices(document))
        if one["supplier"]["status"] == "needs_review"
    ]


def test_one_answer_settles_every_invoice_with_the_same_name(
    db: Connection, document: UUID
) -> None:
    read(db, document, named("Acme Ltd", "Bee", "Acme Ltd", "Acme Ltd"))
    before = invoices(document)
    others = waiting(document) - 2

    # The one that the person looked at doesn't have to be the first of the file.
    after = accept(document, before[2], before[0], before[3])

    assert waiting(document) == others + 1
    assert open_suppliers(document) == [1]
    now = invoices(document)
    assert after == [now[2], now[0], now[3]]
    assert [one["revision"] for one in now] == [2, 1, 2, 2]
    own, *covered = [one["supplier"]["decision"] for one in after]
    assert "because_of" not in own
    for one in covered:
        assert one["because_of"] == own["id"]
        assert (one["by"], one["before"]) == ("ana", "Acme Ltd")
        assert one["at"] >= own["at"]
    # Nothing looks as if a check had confirmed it.
    assert now[0]["supplier"]["checks"] == before[0]["supplier"]["checks"]
    assert count(db, "corrections") == 3


@pytest.mark.parametrize("other", ["ACME LTD", "Acme Ltd.", "Acme Limited", "AcmeLtd", "Acme"])
def test_another_name_is_still_asked_about(db: Connection, document: UUID, other: str) -> None:
    read(db, document, named("Acme Ltd", other))
    first, second = invoices(document)
    both = waiting(document)

    assert "answer of its own" in accept(document, first, second, status=422)["detail"]
    accept(document, first)

    assert open_suppliers(document) == [1]
    assert waiting(document) == both - 1


@pytest.mark.parametrize("checks", [(EXACT, WRONG), (NO_LABEL,)])
def test_a_supplier_with_any_other_doubt_keeps_its_own_question(
    db: Connection, document: UUID, checks: tuple[Check, ...]
) -> None:
    read(db, document, with_checks(named("Acme Ltd", "Acme Ltd", "Acme Ltd"), 1, *checks))
    first, doubtful, third = invoices(document)
    before = waiting(document)

    accept(document, first, doubtful, third, status=422)
    assert count(db, "corrections") == 0
    accept(document, first, third)

    assert open_suppliers(document) == [1]
    assert waiting(document) == before - 1


def test_the_answer_covers_exactly_what_was_shown(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    first, second, third = invoices(document)
    decide(second, "total", action="accept")

    # One of them was changed since, so nothing at all is saved.
    accept(document, first, second, third, status=409)
    accept(document, first, third | {"id": str(uuid4())}, status=409)
    accept(document, first, first, status=422)
    accept(document, status=422)
    accept(uuid4(), first, status=404)
    stranger = client.post(
        f"/documents/{document}/accept-supplier",
        json={"invoices": [{"id": first["id"], "revision": 1}]},
        headers=headers("ben"),
    )
    assert stranger.status_code == 404
    assert open_suppliers(document) == [0, 1, 2]
    assert count(db, "corrections") == 1

    # One that isn't named stays open, and is asked about again.
    accept(document, first, third)
    assert open_suppliers(document) == [1]


def test_an_invoice_of_another_file_is_never_covered(db: Connection, document: UUID) -> None:
    other: UUID = add_document(db)
    for one in (document, other):
        read(db, one, named("Acme Ltd"))

    accept(document, invoices(document)[0], invoices(other)[0], status=409)
    accept(document, invoices(document)[0])
    assert open_suppliers(other) == [0]


def test_two_answers_at_the_same_moment_give_one_conflict(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd"))
    seen = [{"id": one["id"], "revision": one["revision"]} for one in invoices(document)]
    ready = threading.Barrier(2)
    codes = []

    def answer(order: list[dict[str, Any]]) -> None:
        ready.wait()
        path = f"/documents/{document}/accept-supplier"
        response = client.post(path, json={"invoices": order}, headers=headers())
        codes.append(response.status_code)

    both = [threading.Thread(target=answer, args=[order]) for order in (seen, seen[::-1])]
    for one in both:
        one.start()
    for one in both:
        one.join()

    assert sorted(codes) == [200, 409]
    assert count(db, "corrections") == 2


def test_nothing_is_searched_or_compared_with_old_values(db: Connection, document: UUID) -> None:
    other: UUID = add_document(db)
    db.execute("UPDATE documents SET status = 'done' WHERE id = %s", [other])
    for one in (document, other):
        read(db, one, named("Acme Ltd", "Acme Ltd"))
    db.execute("UPDATE invoices SET embedding = array_fill(0.1, ARRAY[768])::vector")
    body = {"left_document_id": str(document), "right_document_id": str(other)}
    made = client.post("/comparisons", json=body, headers=headers()).json()
    jobs = count(db, "jobs")

    accept(document, *invoices(document))

    assert "corrected since" in get(f"/comparisons/{made['id']}")["outdated"]
    # The names are the same, so their vectors still are too.
    assert count(db, "jobs") == jobs
    row = db.execute("SELECT count(*) AS n FROM invoices WHERE embedding IS NULL").fetchone()
    assert row == {"n": 0}


# --- Another answer later ----------------------------------------------------------------------


def test_changing_the_answer_asks_about_the_others_again(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd", "Acme Ltd"))
    first, *others = accept(document, *invoices(document))
    # This one is the person's own by now.
    decide(others[0], "supplier", value="Acme Paper")

    changed = decide(first, "supplier", value="Acme Inc")

    assert changed["supplier"]["decision"]["before"] == "Acme Ltd"
    now = invoices(document)
    assert [one["supplier"]["value"] for one in now] == [
        "Acme Inc",
        "Acme Paper",
        "Acme Ltd",
        "Acme Ltd",
    ]
    assert open_suppliers(document) == [2, 3]
    # Whoever had them open sees that they changed.
    assert [one["revision"] for one in now] == [3, 3, 3, 3]
    # The history still says what was settled, by which answer, and that it was taken back.
    rows = db.execute(
        "SELECT because_of IS NOT NULL AS covered, dismissed_at IS NOT NULL AS taken_back "
        "FROM corrections ORDER BY created_at, id"
    ).fetchall()
    assert [row["covered"] for row in rows] == [False, True, True, True, False, False]
    assert not any(row["taken_back"] for row in rows if not row["covered"])
    assert all(row["taken_back"] for row in rows if row["covered"])

    # Reading the file again doesn't bring the old answer back.
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd", "Acme Ltd"))
    assert open_suppliers(document) == [2, 3]
    accept(document, *invoices(document)[2:])
    assert open_suppliers(document) == []


def test_changing_a_covered_one_changes_nothing_else(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    first, second, third = accept(document, *invoices(document))

    changed = decide(second, "supplier", value="Bee")

    assert "because_of" not in changed["supplier"]["decision"]
    now = invoices(document)
    assert (now[0], now[2]) == (first, third)


def test_the_same_answer_again_changes_nothing(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd"))
    first, second = accept(document, *invoices(document))

    assert decide(first, "supplier", value="Acme Ltd") == first
    assert decide(first, "supplier", action="accept") == first
    assert count(db, "corrections") == 2
    # Said about a covered one, it is an answer of its own, and outlives the other.
    own = decide(second, "supplier", action="accept")
    assert "because_of" not in own["supplier"]["decision"]
    decide(first, "supplier", value="Bee")
    assert open_suppliers(document) == []


# --- When the file is read again ----------------------------------------------------------------


def test_reading_again_keeps_what_an_answer_covered(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    before = [one["supplier"] for one in accept(document, *invoices(document))]

    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))

    assert [one["supplier"] for one in invoices(document)] == before


def test_a_covered_name_that_changed_is_asked_about_again(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd", "Acme Ltd"))
    accept(document, *invoices(document))

    # The second has another name now, the third a fault, and the fourth is gone.
    read(db, document, with_checks(named("Acme Ltd", "Acme Ltd.", "Acme Ltd"), 2, EXACT, WRONG))

    assert open_suppliers(document) == [1, 2]
    assert invoices(document)[1]["supplier"]["value"] == "Acme Ltd."
    # Nobody decided about these themselves, so there is no correction to look for.
    assert get(f"/documents/{document}/results")["lost_corrections"] == []
    assert invoices(document)[0]["supplier"]["decision"]["by"] == "ana"


def test_a_covered_one_never_outlives_the_answer(db: Connection, document: UUID) -> None:
    read(db, document, named("Acme Ltd", "Acme Ltd", "Acme Ltd"))
    accept(document, *invoices(document))

    # The first page, with the answer, has no invoice any more.
    whole = named("Acme Ltd", "Acme Ltd", "Acme Ltd")
    without_answer = whole.model_copy(update={"invoices": whole.invoices[1:]})
    read(db, document, without_answer)

    assert open_suppliers(document) == [0, 1]
    [lost] = get(f"/documents/{document}/results")["lost_corrections"]
    assert lost["field"] == "supplier"

    # The answer comes back with its value, and so does what rests on it.
    read(db, document, whole)
    assert open_suppliers(document) == []
    # Once the lost answer is dismissed, nothing brings the others back.
    read(db, document, without_answer)
    path = f"/corrections/{lost['id']}"
    assert client.delete(path, headers=headers()).status_code == 204
    read(db, document, whole)
    assert open_suppliers(document) == [0, 1, 2]


# --- What it saves ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "suppliers_open", "names", "after"),
    [("mixed-10.pdf", 9, 5, 9), ("mixed-15.pdf", 11, 4, 14)],
)
def test_the_mixed_files_ask_once_for_each_name(
    db: Connection, document: UUID, name: str, suppliers_open: int, names: int, after: int
) -> None:
    """With what the AI and OCR really said about these files. Before, every supplier was a
    question of its own: 13 in all for mixed-10.pdf, and 21 for mixed-15.pdf."""
    (file,) = [one for one in every_file() if one.file == f"fixtures/{name}"]
    (result,) = results_of(read_saved([file])).values()
    read(db, document, result)

    assert len(open_suppliers(document)) == suppliers_open
    assert waiting(document) == after
    same: dict[str, list[dict[str, Any]]] = {}
    for one in invoices(document):
        same.setdefault(one["supplier"]["value"], []).append(one)
    for group_of_one_name in same.values():
        accept(document, *group_of_one_name)
    assert len(same) == names
    assert waiting(document) == after - names
    # With every answer in it, no wrong value looks right. Every settled name is the one printed.
    settled = results.load(db, document)
    assert all(one.supplier.status == "confirmed" for one in settled.invoices)
    assert summarize({name: score(file.label(), settled)}).silent.part == 0
    right = [one.supplier for one in file.label().invoices]
    assert [one["supplier"]["value"] for one in invoices(document)] == right
