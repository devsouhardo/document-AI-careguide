"""Two files compared: what is matched, what differs, and what nobody can be sure of."""

import contextlib
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import permutations
from typing import Any
from uuid import UUID, uuid4

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation
from scripts import e2e_api

from app import worker
from app.comparisons import compare
from app.comparisons.model import Compared, ComparedInvoice
from app.comparisons.words import number, plain
from app.db import Connection
from app.extraction import gemini
from app.files import ocr
from app.files.sheets import XLSX
from app.files.steps import OPEN
from app.jobs import add
from app.main import app
from app.schema.result import (
    HEADER,
    LINE,
    Box,
    CalculatedValue,
    CellPlace,
    Check,
    Decision,
    DocumentResult,
    Invoice,
    LineItem,
    PagePlace,
)
from app.settings import ROOT
from tests.auth import headers
from tests.test_corrections import RECEIPT, accept, decide, invoices, unheaded
from tests.test_database import count
from tests.test_documents import done, known
from tests.test_reprocess import again
from tests.test_sums import nothing, shown

FIXTURES = ROOT / "fixtures"
client = TestClient(app)
GOOD = Check(name="label", result="pass", confirms=True, detail=None)
BAD = Check(name="label", result="fail", confirms=True, detail="Another label")


def with_checks(value: Any, check: Check = GOOD) -> Any:
    return value.model_copy(update={"checks": (check,)})


def sure(result: DocumentResult) -> DocumentResult:
    """The same result, with every value confirmed."""

    def one(invoice: Invoice) -> Invoice:
        lines = invoice.line_items
        update: dict[str, Any] = {name: with_checks(getattr(invoice, name)) for name in HEADER}
        update["line_items"] = (
            tuple(
                line.model_copy(update={name: with_checks(getattr(line, name)) for name in LINE})
                for line in lines
            )
            if isinstance(lines, tuple)
            else with_checks(lines)
        )
        return invoice.model_copy(update=update)

    return result.model_copy(update={"invoices": tuple(map(one, result.invoices))})


def on_page(value: Any) -> Any:
    """So that it isn't taken for a spreadsheet, which has columns."""
    if value is None:
        return with_checks(nothing())
    place = PagePlace(page=1, box=Box(left=0.1, top=0.1, right=0.2, bottom=0.2))
    return with_checks(shown(value).model_copy(update={"place": place}))


def item(what: str, quantity: str = "1", price: str = "5.00", amount: str = "5.00") -> LineItem:
    return LineItem(
        description=on_page(what),
        quantity=on_page(Decimal(quantity)),
        unit_price=on_page(Decimal(price)),
        amount=on_page(Decimal(amount)),
    )


def bill(name: str | None = "A-1", *lines: LineItem, **changes: Any) -> Invoice:
    values: dict[str, Any] = {
        "invoice_number": name,
        "invoice_date": date(2026, 3, 14),
        "supplier": "Acme Inc",
        "customer": "Example Clinic",
        "currency": "USD",
        "subtotal": Decimal("5.00"),
        "tax": None,
        "total": Decimal("5.00"),
    } | changes
    made = {key: on_page(value) for key, value in values.items()}
    return Invoice.model_validate(made | {"line_items": lines or (item("Paper"),)})


def sides(left: Any, right: Any, **unread: Any) -> Compared:
    def result(invoices: Any) -> DocumentResult:
        return DocumentResult(schema_version=1, invoices=tuple(invoices))

    return compare(result(left), result(right), **unread)


def pairs(answer: Compared) -> list[tuple[str, int | None, int | None]]:
    return [
        (
            one.status,
            one.left.position if one.left else None,
            one.right.position if one.right else None,
        )
        for one in answer.invoices
    ]


def differing(one: ComparedInvoice) -> list[str]:
    return [finding.field for finding in one.differences]


# --- Texts that say the same --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("INV-001", "1", True),
        ("Invoice no. 0042", "INV-42", True),
        ("NW-1042", "nw 1042", True),
        ("NW-1042", "1042", True),
        ("2026-0042", "20260042", True),
        ("A-1", "B-1", False),
        ("12-3", "1-23", False),
        ("INV-001", "CR-001", False),
        ("INV-001", "10", False),
        ("INV-001", "INV-010", False),
        ("2026-001", "1", False),
        ("---", "-", False),
    ],
)
def test_numbers_that_are_written_differently(one: str, other: str, same: bool) -> None:
    assert number(one).like(number(other)) is same
    assert number(other).like(number(one)) is same
    found = sides([bill(one)], [bill(other, supplier="Bolt", total=Decimal(7))])
    # The keys that find it say the same as the comparison itself.
    assert found.counts.compared == int(same)


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("Copy paper, A4", "copy  paper A4", True),
        ("Box (50)", "box 50", True),
        ("Pipe 1.5 m", "Pipe 15 m", False),
        ("Pipe 1 5", "Pipe 15", False),
        ("Pipe .5 m", "Pipe 5 m", False),
        ("Lens -.5", "Lens .5", False),
        ("Lens -5", "Lens 5", False),
        ("Discount 10%", "Discount 10", False),
        ("\u0995\u09bf", "\u0995\u09be", False),
    ],
)
def test_text_loses_nothing_that_matters(one: str, other: str, same: bool) -> None:
    assert (plain(one) == plain(other)) is same


# --- Which invoice belongs to which -------------------------------------------------------------


def test_the_same_twice_is_matched_in_any_order() -> None:
    left = sure(known())
    right = DocumentResult(schema_version=1, invoices=tuple(reversed(left.invoices)))
    answer = compare(left, right)
    # The receipt's `$` could be several currencies, so even the same receipt is a question.
    assert pairs(answer) == [
        ("matched", 1, 4),
        ("matched", 2, 3),
        ("matched", 3, 2),
        ("unsure", 4, 1),
    ]
    assert not any(one.differences or one.lines for one in answer.invoices)
    assert [doubt.field for doubt in answer.invoices[3].doubts] == ["currency"]
    assert (answer.counts.compared, answer.counts.matched) == (4, 3)


def test_every_invoice_is_in_one_place() -> None:
    left = [bill("A-1"), bill("A-2"), bill("A-3", total=Decimal(9))]
    right = [bill("A-3"), bill("A-9", supplier="Bolt"), bill("A-1")]
    answer = sides(left, right)
    assert pairs(answer) == [
        ("matched", 1, 3),
        ("missing_right", 2, None),
        ("different", 3, 1),
        ("missing_left", None, 2),
    ]
    assert answer.counts.model_dump() == {
        "left": 3,
        "right": 3,
        "compared": 2,
        "matched": 1,
        "different": 1,
        "missing_left": 1,
        "missing_right": 1,
        "unsure": 0,
    }


def test_one_invoice_cannot_match_two_rows() -> None:
    answer = sides([bill()], [bill(), bill()])
    assert pairs(answer) == [("unsure", 1, None), ("unsure", None, 1), ("unsure", None, 2)]
    assert [one.candidates for one in answer.invoices] == [(1, 2), (1,), (1,)]
    assert answer.counts.compared == 0
    assert answer.invoices[0].reasons == ("2 invoices on the right fit equally well",)


def test_the_better_fit_wins_and_the_other_is_extra() -> None:
    answer = sides([bill()], [bill(total=Decimal(9)), bill()])
    assert pairs(answer) == [("matched", 1, 2), ("missing_left", None, 1)]


def test_without_a_number_the_other_three_find_it() -> None:
    answer = sides([bill(None), bill(None, total=Decimal(8))], [bill(None, total=Decimal(8))])
    assert pairs(answer) == [("missing_right", 1, None), ("matched", 2, 1)]


def test_another_number_with_the_same_supplier_date_and_total_is_a_question() -> None:
    [one] = sides([bill("A-1")], [bill("A-2")]).invoices
    assert (one.status, differing(one)) == ("unsure", ["invoice_number"])
    assert one.reasons == ("Supplier, date and total agree, but the numbers don't",)


def test_a_looser_number_needs_other_fields() -> None:
    [one] = sides([bill("INV-001")], [bill("1")]).invoices
    assert (one.status, one.differences) == ("matched", ())
    [one] = sides(
        [bill("INV-001")], [bill("1", supplier="Bolt", invoice_date=date(2026, 5, 1))]
    ).invoices
    assert one.status == "unsure"
    assert differing(one) == ["invoice_date", "supplier"]
    [one] = sides([bill("INV-001")], [bill("1", total=Decimal(6))]).invoices
    assert (one.status, differing(one)) == ("different", ["total"])


@pytest.mark.parametrize("field", ["supplier", "invoice_date"])
def test_what_nobody_confirmed_does_not_prove_that_it_is_the_same_invoice(field: str) -> None:
    other = bill("1", total=Decimal(6))
    other = other.model_copy(update={field: with_checks(getattr(other, field), BAD)})
    [one] = sides([bill("INV-001")], [other]).invoices
    # The total surely differs, but maybe because these are two invoices.
    assert (one.status, differing(one)) == ("unsure", ["total"])


@pytest.mark.parametrize(
    ("left", "right"), [("INV-001", "CR-001"), ("INV-001", "Invoice 1"), ("NW-7", "BL-7")]
)
def test_numbers_with_other_letters_are_never_matched(left: str, right: str) -> None:
    for one, other in ((left, right), (right, left)):
        [found] = sides([bill(one)], [bill(other)]).invoices
        assert found.status == "unsure"
        assert "numbers" in found.reasons[0]


@pytest.mark.parametrize("other", ["1", "inv 1"])
def test_a_match_says_when_the_numbers_are_written_differently(other: str) -> None:
    [one] = sides([bill("INV-001")], [bill(other)]).invoices
    assert one.status == "matched"
    assert one.notes == (f"The numbers are written differently: INV-001 and {other}",)
    [one] = sides([bill("INV-001")], [bill("inv-001")]).invoices
    assert (one.status, one.notes) == ("matched", ())


@pytest.mark.parametrize("field", ["supplier", "invoice_date"])
def test_a_looser_number_is_only_matched_when_all_three_agree(field: str) -> None:
    # The sheet has no such column, so nothing says that it is the same.
    [one] = sides([bill("INV-001")], [row("1", **{field: nothing()})]).invoices
    assert one.status == "unsure"
    assert "written differently" in one.reasons[0]


def test_a_shorter_number_that_fits_two_is_not_guessed() -> None:
    answer = sides([bill("A-1"), bill("B-1")], [bill("1")])
    assert {one.status for one in answer.invoices} == {"unsure"}


def test_two_suppliers_can_use_one_number() -> None:
    other = bill("7", supplier="Bolt", invoice_date=date(2026, 5, 1), total=Decimal(8))
    [one] = sides([bill("7")], [other]).invoices
    assert one.status == "unsure"
    assert pairs(sides([bill("7"), other], [other, bill("7")])) == [
        ("matched", 1, 2),
        ("matched", 2, 1),
    ]


# --- Values nobody has confirmed ----------------------------------------------------------------


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("field", HEADER)
def test_an_unconfirmed_value_is_never_matched(field: str, side: int) -> None:
    both = [bill(), bill()]
    doubtful = with_checks(getattr(both[side], field), BAD)
    both[side] = both[side].model_copy(update={field: doubtful})
    [one] = sides(both[:1], both[1:]).invoices
    assert one.status == "unsure"
    [doubt] = one.doubts
    where = ("left", "right")[side]
    assert doubt.field == field
    assert doubt.why == f"Not confirmed on the {where}: Another label"


@pytest.mark.parametrize("field", LINE)
def test_an_unconfirmed_value_of_a_line_is_never_matched(field: str) -> None:
    line = item("Paper")
    doubtful = line.model_copy(update={field: with_checks(getattr(line, field), BAD)})
    [one] = sides([bill("A-1", line)], [bill("A-1", doubtful)]).invoices
    assert one.status == "unsure"
    assert [doubt.field for doubt in one.lines[0].doubts] == [field]


def test_every_kind_of_value_without_proof_is_a_doubt() -> None:
    lost = nothing("unreadable")
    made_up = CalculatedValue(value=Decimal("5.00"), reason="not_printed")
    decision = Decision(id=uuid4(), before=None, by="ana", at=datetime.now(UTC))
    accepted = made_up.model_copy(update={"decision": decision})
    for value in (lost, made_up, accepted):
        other = bill().model_copy(update={"subtotal": value})
        [one] = sides([bill()], [other]).invoices
        assert (one.status, [each.field for each in one.doubts]) == ("unsure", ["subtotal"])
        assert not one.differences


def test_a_difference_between_confirmed_values_outweighs_a_doubt() -> None:
    other = bill(total=Decimal(9))
    other = other.model_copy(update={"customer": with_checks(other.customer, BAD)})
    [one] = sides([bill()], [other]).invoices
    assert (one.status, differing(one)) == ("different", ["total"])
    assert [doubt.field for doubt in one.doubts] == ["customer"]


def test_an_unconfirmed_difference_is_shown_and_unsure() -> None:
    other = bill()
    other = other.model_copy(update={"total": with_checks(on_page(Decimal(9)), BAD)})
    [one] = sides([bill()], [other]).invoices
    assert (one.status, differing(one)) == ("unsure", ["total"])
    assert one.differences[0].why == "Not confirmed on the right: Another label"


def test_doubts_about_the_whole_invoice_count_until_they_are_accepted() -> None:
    doubtful = bill().model_copy(update={"checks": (BAD,)})
    [one] = sides([doubtful], [bill()]).invoices
    assert (one.status, one.reasons) == ("unsure", ("On the left: Another label",))
    decision = Decision(id=uuid4(), before=None, by="ana", at=datetime.now(UTC))
    accepted = doubtful.model_copy(update={"decision": decision})
    assert pairs(sides([accepted], [bill()])) == [("matched", 1, 1)]


def test_a_value_that_only_one_side_prints_is_a_difference() -> None:
    [one] = sides([bill(tax=Decimal(0))], [bill()]).invoices
    assert (one.status, differing(one)) == ("different", ["tax"])
    [tax] = one.differences
    assert tax.left and tax.left.value == "0"
    assert tax.right and (tax.right.value, tax.right.reason) == (None, "not_printed")


# --- Missing ------------------------------------------------------------------------------------


def test_missing_is_only_said_when_it_cannot_be_there_unnoticed() -> None:
    [one] = sides([bill()], [], unread_right=["Page 2: It couldn't be read"]).invoices
    assert one.status == "unsure"
    assert "Page 2" in one.reasons[0]

    doubtful = bill()
    number_unsure = with_checks(doubtful.invoice_number, BAD)
    doubtful = doubtful.model_copy(update={"invoice_number": number_unsure})
    [one] = sides([], [doubtful]).invoices
    assert (one.status, [doubt.field for doubt in one.doubts]) == ("unsure", ["invoice_number"])

    # Its number may have been misread, so it may be the one that is missing.
    misread = bill("A-7", total=Decimal(9))
    misread = misread.model_copy(update={"invoice_number": with_checks(on_page("A-7"), BAD)})
    assert pairs(sides([bill()], [misread])) == [("unsure", 1, None), ("unsure", None, 1)]
    elsewhere = misread.model_copy(update={"supplier": on_page("Bolt")})
    assert pairs(sides([bill()], [elsewhere]))[0] == ("missing_right", 1, None)


def test_a_paired_invoice_can_be_the_missing_one_too() -> None:
    read = bill("A-1")
    read = read.model_copy(update={"invoice_number": with_checks(read.invoice_number, BAD)})
    both = [bill("A-1"), bill("A-2")]
    assert pairs(sides(both, [read])) == [("unsure", 1, 1), ("unsure", 2, None)]
    assert pairs(sides([read], both)) == [("unsure", 1, 1), ("unsure", None, 2)]
    assert "could be this one" in sides(both, [read]).invoices[1].reasons[0]
    # Its total fits the first and not the second, or its supplier is another: it can't be that one.
    for other in (bill("A-2", total=Decimal(9)), bill("A-2", supplier="Bolt")):
        assert pairs(sides([both[0], other], [read]))[1] == ("missing_right", 2, None)
    # Here it fits neither, so it may be either.
    strange = read.model_copy(update={"total": on_page(Decimal(7))})
    unlike = bill("A-2", total=Decimal(9))
    assert pairs(sides([both[0], unlike], [strange]))[1] == ("unsure", 2, None)


def test_a_file_without_invoices_can_be_compared() -> None:
    assert sides([], []).invoices == ()
    assert pairs(sides([bill()], [])) == [("missing_right", 1, None)]


# --- Lines --------------------------------------------------------------------------------------


def line_changes(left: list[LineItem], right: list[LineItem]) -> list[Any]:
    [one] = sides([bill("A-1", *left)], [bill("A-1", *right)]).invoices
    assert (one.status == "matched") is (not one.lines)
    return [
        (
            line.status,
            line.left.line if line.left else None,
            line.right.line if line.right else None,
            [finding.field for finding in line.differences],
        )
        for line in one.lines
    ]


def test_the_order_of_lines_does_not_matter() -> None:
    lines = [item("Paper"), item("Ink", "2", "4.00", "8.00"), item("Paper"), item("Paper A3")]
    assert line_changes(lines, lines[::-1]) == []


def test_lines_are_added_missing_and_changed() -> None:
    left = [item("Paper"), item("Ink", "2", "4.00", "8.00"), item("Delivery", amount="1.00")]
    right = [item("Ink", "3", "4.00", "12.00"), item("Stamps", "9", "1.00", "9.00"), item("Paper")]
    assert line_changes(left, right) == [
        ("different", 2, 1, ["quantity", "amount"]),
        ("missing_right", 3, None, []),
        ("missing_left", None, 2, []),
    ]


def test_a_repeated_line_counts_each_time() -> None:
    assert line_changes([item("Paper")], [item("Paper")] * 2) == [("missing_left", None, 2, [])]


def test_equal_lines_give_the_same_answer_in_any_order() -> None:
    paper = item("Paper")
    unsure = paper.model_copy(update={"amount": with_checks(paper.amount, BAD)})
    other = paper.model_copy(update={"quantity": with_checks(paper.quantity, BAD)})
    changed = [item("Paper", "2", "5.00", "10.00"), item("Paper", "3", "5.00", "15.00")]

    def answer(left: Any, right: Any) -> Any:
        [one] = sides([bill("A-1", *left)], [bill("A-1", *right)]).invoices
        lines = [
            (
                line.status,
                [(each.field, each.why) for each in (*line.differences, *line.doubts)],
                [
                    [getattr(seen, name).model_dump() for name in LINE] if seen else None
                    for seen in (line.left, line.right)
                ],
            )
            for line in one.lines
        ]
        return one.status, sorted(lines, key=str)

    for left, right in (
        ([paper, unsure], [paper]),
        ([paper, unsure, other], [paper, unsure]),
        ([paper, unsure], changed),
        ([unsure, other], changed),
    ):
        answers = [answer(one, two) for one in permutations(left) for two in permutations(right)]
        assert all(one == answers[0] for one in answers)
        backwards = [answer(two, one) for one in permutations(left) for two in permutations(right)]
        assert all(one == backwards[0] for one in backwards)
    # The two confirmed lines belong together. What is left over isn't confirmed.
    status, [line] = answer([unsure, paper], [paper])
    assert (status, line[0]) == ("unsure", "unsure")


def test_rows_that_are_nearly_the_same_find_their_own() -> None:
    left = [item("Labour", "2", "64", "128"), item("Labour", "3", "64", "192")]
    right = [item("Labour", "3", "64", "192"), item("Labour", "4", "64", "256")]
    assert line_changes(left, right) == [("different", 1, 2, ["quantity", "amount"])]


def test_another_description_with_the_same_numbers_is_a_change() -> None:
    left, right = item("Paper A4", "3", "2.00", "6.00"), item("Paper A5", "3", "2.00", "6.00")
    assert line_changes([left], [right]) == [("different", 1, 1, ["description"])]


def test_a_line_that_fits_two_is_not_guessed() -> None:
    left = [item("Labour", "2", "64", "128")]
    right = [item("Labour", "3", "64", "192"), item("Labour", "4", "64", "256")]
    [one] = sides([bill("A-1", *left)], [bill("A-1", *right)]).invoices
    assert one.status == "unsure"
    assert one.lines[0].candidates == (1, 2)


def test_an_invoice_without_lines_misses_them() -> None:
    bare = bill().model_copy(update={"line_items": with_checks(nothing())})
    [one] = sides([bill()], [bare]).invoices
    assert (one.status, one.lines[0].status) == ("different", "missing_right")
    bare = bare.model_copy(update={"line_items": nothing()})
    [one] = sides([bill()], [bare]).invoices
    assert (one.status, one.lines[0].status) == ("unsure", "unsure")
    assert [doubt.field for doubt in one.doubts] == ["line_items"]


# --- Spreadsheets with fewer columns ------------------------------------------------------------


def row(name: str, **changes: Any) -> Invoice:
    """An invoice in a sheet that has no lines, no customer and no tax."""
    blank = dict.fromkeys(("customer", "tax", "subtotal", "currency", "line_items"), nothing())
    cells = {
        key: with_checks(shown(getattr(bill(name), key).value))
        for key in ("invoice_number", "invoice_date", "supplier", "total")
    }
    return bill().model_copy(update=blank | cells | changes)


def test_what_a_sheet_has_no_column_for_is_not_compared_and_said() -> None:
    [one, two] = sides([bill("A-1"), bill("A-2")], [row("A-1"), row("A-2")]).invoices
    assert one.status == two.status == "matched"
    assert one.not_compared == ("customer", "currency", "subtotal", "line_items")


def test_an_empty_cell_in_a_column_is_a_difference() -> None:
    names = row("A-1", customer=with_checks(shown("Example Clinic")))
    [_, two] = sides([bill("A-1"), bill("A-2")], [names, row("A-2")]).invoices
    assert two.status == "unsure"
    assert [doubt.field for doubt in two.doubts] == ["customer"]


def test_a_column_that_is_empty_in_every_row_is_still_compared() -> None:
    empty = with_checks(nothing().model_copy(update={"place": CellPlace(sheet=None, cell="E2")}))
    [one] = sides([bill(tax=Decimal(0))], [row("A-1", tax=empty)]).invoices
    assert (one.status, differing(one)) == ("different", ["tax"])
    assert "tax" not in one.not_compared


def test_nothing_is_matched_without_a_total() -> None:
    [one] = sides([bill()], [row("A-1", total=nothing())]).invoices
    assert one.status == "unsure"
    assert one.reasons == ("There aren't two totals to compare",)


# --- What a person says about a match -------------------------------------------------------------


def test_a_confirmed_match_is_only_about_the_pairing() -> None:
    # The numbers differ, and that is certain once these are one invoice.
    [one] = sides([bill("A-1")], [bill("A-2")], said={(0, 0): True}).invoices
    assert (one.status, differing(one), one.reasons) == ("different", ["invoice_number"], ())

    # What nobody confirmed stays open, and is still named.
    left = bill("INV-001", supplier=None, invoice_date=None)
    left = left.model_copy(update={"total": with_checks(left.total, BAD)})
    right = bill("1", supplier=None, invoice_date=None)
    [asked] = sides([left], [right]).invoices
    [one] = sides([left], [right], said={(0, 0): True}).invoices
    assert asked.status == one.status == "unsure"
    assert [finding.field for finding in one.doubts] == ["total"]
    assert asked.reasons != one.reasons


def test_a_confirmed_match_without_enough_proof_is_never_matched() -> None:
    blank = {"supplier": None, "invoice_date": None}
    left, right = bill("INV-001", **blank), bill("1", **blank)
    [one] = sides([left], [right], said={(0, 0): True}).invoices
    assert (one.status, one.differences, one.doubts) == ("unsure", (), ())
    assert one.reasons == sides([left], [right]).invoices[0].reasons != ()

    [one] = sides([bill("INV-1")], [bill("Invoice 1")], said={(0, 0): True}).invoices
    assert (one.status, one.reasons) == ("unsure", ("The numbers have different letters",))


def test_a_rejected_match_is_two_invoices_without_a_partner() -> None:
    left, right = [bill("A-1"), bill("B-5")], [bill("A-2"), bill("B-5")]
    answer = sides(left, right, said={(0, 0): False})
    assert pairs(answer) == [
        ("missing_right", 1, None),
        ("matched", 2, 2),
        ("missing_left", None, 1),
    ]
    assert answer.counts.compared == 1
    # Without a number it might be anywhere on the other side, but not where a person ruled it out.
    [one, other] = sides([bill(None)], [bill("A-1")], said={(0, 0): False}).invoices
    assert (one.status, other.status) == ("missing_right", "missing_left")


def test_what_was_given_to_another_one_is_not_the_missing_one() -> None:
    unsure = bill("A-1")
    unsure = unsure.model_copy(update={"invoice_number": with_checks(unsure.invoice_number, BAD)})
    left = [bill("A-1"), bill("A-7")]
    assert pairs(sides(left, [unsure])) == [("unsure", 1, 1), ("unsure", 2, None)]
    assert pairs(sides(left, [unsure], said={(0, 0): True})) == [
        ("unsure", 1, 1),
        ("missing_right", 2, None),
    ]


def test_choosing_one_of_several() -> None:
    left, right = [bill()], [bill(), bill()]
    answer = sides(left, right, said={(0, 1): True})
    assert pairs(answer) == [("matched", 1, 2), ("missing_left", None, 1)]

    # The last one that is left isn't chosen for the person.
    answer = sides(left, right, said={(0, 0): False})
    assert pairs(answer) == [("unsure", 1, None), ("missing_left", None, 1), ("unsure", None, 2)]
    assert answer.invoices[0].candidates == (2,)
    assert answer.invoices[0].reasons == ("One invoice on the right is left that fits",)
    assert answer.invoices[2].candidates == (1,)

    answer = sides(left, right, said={(0, 0): False, (0, 1): False})
    assert [one.status for one in answer.invoices] == [
        "missing_right",
        "missing_left",
        "missing_left",
    ]


# --- The planted difference ---------------------------------------------------------------------


def test_the_planted_difference_is_the_only_one() -> None:
    answer = compare(sure(known()), sure(known("sample.xlsx")))
    assert pairs(answer) == [
        ("matched", 1, 1),
        ("matched", 2, 2),
        ("different", 3, 3),
        # The spreadsheet holds three of the four, so the receipt really isn't there.
        ("missing_right", 4, None),
    ]
    [total] = answer.invoices[2].differences
    assert total.left and total.right
    assert (total.field, total.left.value, total.right.value) == ("total", "372.60", "327.60")
    assert not answer.invoices[2].lines
    assert answer.invoices[1].lines_compared == 15


@pytest.fixture
def reads(db: Connection, monkeypatch: pytest.MonkeyPatch) -> Callable[..., UUID]:
    """Upload a file and read it with the real steps, and the saved replies of the AI and OCR."""
    for module, name in ((gemini, "ask"), (ocr, "ask"), (ocr, "understand")):
        # So that it is put back after the test.
        monkeypatch.setattr(module, name, getattr(module, name))
    e2e_api.use_saved_replies()
    monkeypatch.setattr("app.documents.start_worker", lambda: None)

    def read(content: bytes, kind: str = "application/pdf") -> UUID:
        from app.storage import bucket

        document = done(db)
        db.execute(
            "UPDATE documents SET status = 'processing', content_type = %s, storage_key = %s "
            "WHERE id = %s",
            [kind, str(document), document],
        )
        bucket().blob(str(document)).upload_from_string(content)
        add(db, "ana", document, OPEN)
        worker.run(worker.STEPS)
        return document

    return read


def asked(left: UUID, right: UUID, status: int = 201, person: str = "ana") -> Any:
    body = {"left_document_id": str(left), "right_document_id": str(right)}
    response = client.post("/comparisons", json=body, headers=headers(person))
    assert response.status_code == status, response.text
    return response.json()


def shown_again(comparison: str, status: int = 200, person: str = "ana") -> Any:
    response = client.get(f"/comparisons/{comparison}", headers=headers(person))
    assert response.status_code == status, response.text
    return response.json()


def approve(document: UUID) -> None:
    """What a person does who finds every value right."""
    for at in range(len(invoices(document))):
        invoice = invoices(document)[at]
        lines = invoice["line_items"] if isinstance(invoice["line_items"], list) else []
        spots = [(None, name) for name in HEADER] + [
            (number, name) for number in range(1, len(lines) + 1) for name in LINE
        ]
        for line, name in spots:
            value = invoice[name] if line is None else invoice["line_items"][line - 1][name]
            if value["status"] != "confirmed":
                invoice = decide(invoice, name, action="accept", line=line)
        if any(check["result"] == "fail" for check in invoice["checks"]):
            decide(invoice, "checks", action="accept")


def found(answer: Any) -> list[tuple[str, list[str]]]:
    return [
        (one["status"], [finding["field"] for finding in one["differences"]])
        for one in answer["invoices"]
    ]


def test_a_pdf_and_a_spreadsheet_from_file_to_answer(reads: Callable[..., UUID]) -> None:
    pdf = reads((FIXTURES / "sample.pdf").read_bytes())
    sheet = reads((FIXTURES / "sample.xlsx").read_bytes(), XLSX)

    first = asked(pdf, sheet)
    assert [differences for _, differences in found(first)] == [[], [], ["total"], []]
    assert not any(line["differences"] for one in first["invoices"] for line in one["lines"])
    [total] = first["invoices"][2]["differences"]
    assert (total["left"]["value"], total["right"]["value"]) == ("372.60", "327.6")
    assert total["left"]["place"]["page"] == 4
    assert total["left"]["place"]["box"]
    assert total["right"]["place"]["sheet"] and total["right"]["place"]["cell"]
    # The sheet's own sum gives it away, so nobody has confirmed it yet.
    assert first["invoices"][2]["status"] == "unsure"
    assert "345.00 + 27.60 is 372.60, not 327.6" in total["why"]
    # The checks alone confirmed the two that are the same.
    assert first["counts"]["matched"] == 2

    approve(pdf)
    approve(sheet)
    second = asked(pdf, sheet)
    assert found(second) == [
        ("matched", []),
        ("matched", []),
        ("different", ["total"]),
        ("missing_right", []),
    ]
    assert not any(one["lines"] for one in second["invoices"])
    assert second["counts"]["compared"] == 3


def test_two_pdfs_from_file_to_answer(reads: Callable[..., UUID]) -> None:
    whole = (FIXTURES / "sample.pdf").read_bytes()
    left, right = reads(whole), reads(_only(whole, 4, 0, 1, 2))

    for document in (left, right):
        approve(document)
    answer = asked(left, right)
    assert found(answer) == [
        ("matched", []),
        ("matched", []),
        ("missing_right", []),
        ("matched", []),
    ]
    places = [
        (one["left"]["total"]["place"]["page"], one["right"]["total"]["place"]["page"])
        for one in answer["invoices"]
        if one["right"]
    ]
    assert places == [(1, 2), (3, 4), (5, 1)]


def _only(content: bytes, *pages: int) -> bytes:
    """These pages, in this order."""
    import io

    source, chosen = pypdfium2.PdfDocument(content), pypdfium2.PdfDocument.new()
    chosen.import_pages(source, list(pages))
    out = io.BytesIO()
    chosen.save(out)
    return out.getvalue()


# --- Through the API ----------------------------------------------------------------------------


@pytest.fixture
def two(db: Connection) -> tuple[UUID, UUID]:
    return done(db, result=sure(known())), done(db, result=sure(known("sample.xlsx")))


def test_the_answer_is_kept_and_not_made_twice(db: Connection, two: tuple[UUID, UUID]) -> None:
    made = asked(*two)
    assert (made["current"], made["outdated"]) == (True, None)
    assert made["left"]["document_id"] == str(two[0])
    assert shown_again(made["id"]) == made
    assert asked(*two, status=200) == made
    assert count(db, "comparisons") == 1
    assert asked(two[1], two[0])["counts"]["missing_left"] == 1


def test_two_requests_at_once_give_one_answer(
    db: Connection, two: tuple[UUID, UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    both = threading.Barrier(2)

    def slowly(*given: Any) -> Compared:
        """Goes on when the other request is here too, or can't be."""
        with contextlib.suppress(threading.BrokenBarrierError):
            both.wait(timeout=2)
        return compare(*given)

    monkeypatch.setattr("app.comparisons.store.compare", slowly)
    body = {"left_document_id": str(two[0]), "right_document_id": str(two[1])}
    with ThreadPoolExecutor(2) as pool:
        asking = [
            pool.submit(client.post, "/comparisons", json=body, headers=headers()) for _ in "ab"
        ]
        answers = [one.result() for one in asking]
    assert sorted(one.status_code for one in answers) == [200, 201]
    assert answers[0].json() == answers[1].json()
    assert count(db, "comparisons") == 1


def test_only_your_own_files_and_answers(db: Connection, two: tuple[UUID, UUID]) -> None:
    theirs = done(db, "ben", sure(known()))
    for left, right in ((two[0], theirs), (theirs, two[0]), (two[0], uuid4())):
        assert asked(left, right, 404) == {"detail": "Not found"}
    made = asked(*two)
    assert shown_again(made["id"], 404, "ben") == {"detail": "Not found"}
    shown_again(str(uuid4()), 404)
    asked(two[0], two[0], 422)


@pytest.mark.parametrize("status", ["uploading", "processing", "failed"])
def test_half_a_file_is_refused(db: Connection, two: tuple[UUID, UUID], status: str) -> None:
    db.execute("UPDATE documents SET status = %s WHERE id = %s", [status, two[1]])
    assert "a.pdf" in asked(*two, status=409)["detail"]
    assert count(db, "comparisons") == 0


def test_a_correction_makes_the_answer_outdated(two: tuple[UUID, UUID]) -> None:
    made = asked(*two)
    decide(invoices(two[1])[2], "total", value="372.60")
    old = shown_again(made["id"])
    assert (old["current"], old["outdated"]) == (
        False,
        "The right file was read again or corrected since",
    )
    # What was found then is still there to see.
    assert old["counts"] == made["counts"]
    new = asked(*two)
    assert new["id"] != made["id"]
    assert new["counts"]["different"] == 0


def test_accepting_lines_together_makes_the_answer_outdated(
    db: Connection, two: tuple[UUID, UUID]
) -> None:
    receipts = done(db, result=unheaded())
    made = asked(receipts, two[1])
    receipt = invoices(receipts)[RECEIPT]
    accept(receipt, (1, "quantity"), (2, "quantity"))
    old = shown_again(made["id"])
    assert (old["current"], old["outdated"]) == (
        False,
        "The left file was read again or corrected since",
    )
    decided(made["id"], 1, 1, same=False, status=409)
    assert asked(receipts, two[1])["id"] != made["id"]


def test_reading_a_file_again_makes_the_answer_outdated(reads: Callable[..., UUID]) -> None:
    sheet = (FIXTURES / "sample.xlsx").read_bytes()
    left, right = reads(sheet, XLSX), reads(sheet, XLSX)
    made = asked(left, right)
    again(left, what="all")
    assert shown_again(made["id"])["outdated"] == "The left file is being read again"
    asked(left, right, 409)
    worker.run(worker.STEPS)
    assert not shown_again(made["id"])["current"]
    assert asked(left, right)["current"]


def test_a_page_that_failed_is_named(db: Connection, two: tuple[UUID, UUID]) -> None:
    db.execute(
        "INSERT INTO page_outcomes (owner_id, document_id, page_number, outcome, detail) VALUES "
        "('ana', %s, 1, 'used', NULL), ('ana', %s, 7, 'failed', 'The AI did not answer')",
        [two[1], two[1]],
    )
    answer = asked(*two)
    assert answer["right"]["unread"] == ["Page 7: The AI did not answer"]
    assert answer["counts"]["missing_right"] == 0
    assert answer["invoices"][3]["status"] == "unsure"


def test_rows_that_were_left_out_are_named(db: Connection, two: tuple[UUID, UUID]) -> None:
    db.execute(
        "INSERT INTO sheets (owner_id, document_id, position, name, state, why, rows_used, "
        "rows_skipped) VALUES "
        "('ana', %(id)s, 1, 'March', 'used', NULL, 3, "
        """'[{"row": 7, "why": "The row is hidden"}, {"row": 8, "why": "The headings are """
        """repeated"}]'), """
        "('ana', %(id)s, 2, 'Old', 'hidden', 'This sheet is hidden', 0, '[]'), "
        "('ana', %(id)s, 3, 'Blank', 'skipped', 'This sheet is empty', 0, '[]')",
        {"id": two[1]},
    )
    assert asked(*two)["right"]["unread"] == [
        "Sheet March, 1 row: The row is hidden",
        "Sheet Old: This sheet is hidden",
    ]


def test_deleting_a_file_deletes_its_comparisons(db: Connection, two: tuple[UUID, UUID]) -> None:
    made = asked(*two)
    db.execute("DELETE FROM documents WHERE id = %s", [two[0]])
    shown_again(made["id"], 404)


# --- Decisions through the API ------------------------------------------------------------------


def decided(
    comparison: str, left: int, right: int, same: bool | None, status: int = 200
) -> dict[str, Any]:
    response = client.put(
        f"/comparisons/{comparison}/decisions",
        json={"left": left, "right": right, "same": same},
        headers=headers("ana"),
    )
    assert response.status_code == status, response.text
    answer: dict[str, Any] = response.json()
    return answer


def compared_bills(db: Connection, left: list[Invoice], right: list[Invoice]) -> Any:
    files = [
        done(db, result=DocumentResult(schema_version=1, invoices=tuple(one)))
        for one in (left, right)
    ]
    return asked(files[0], files[1])


def statuses(answer: Any) -> list[str]:
    return [one["status"] for one in answer["invoices"]]


def test_a_decision_is_kept_and_can_be_taken_back(db: Connection) -> None:
    made = compared_bills(db, [bill("A-1")], [bill("A-2")])
    assert statuses(made) == ["unsure"]

    yes = decided(made["id"], 1, 1, same=True)
    assert statuses(yes) == ["different"]
    [said] = yes["decisions"]
    assert (said["left"], said["right"], said["same"]) == (1, 1, True)
    assert decided(made["id"], 1, 1, same=True) == yes
    # To say something else, it has to be taken back first.
    decided(made["id"], 1, 1, same=False, status=409)
    assert shown_again(made["id"]) == yes

    assert decided(made["id"], 1, 1, same=None) == made
    no = decided(made["id"], 1, 1, same=False)
    assert statuses(no) == ["missing_right", "missing_left"]
    assert shown_again(made["id"]) == no
    # The answer itself never changed, and who said what and when is still there.
    row = db.execute("SELECT result FROM comparisons").fetchone()
    assert row and row["result"]["compared"]["counts"]["unsure"] == 1
    kept = db.execute(
        "SELECT same, created_by, undone_at IS NULL AS holds FROM match_decisions "
        "ORDER BY created_at"
    ).fetchall()
    assert kept == [
        {"same": True, "created_by": "ana", "holds": False},
        {"same": False, "created_by": "ana", "holds": True},
    ]


def test_only_a_question_can_be_decided(db: Connection, two: tuple[UUID, UUID]) -> None:
    made = asked(*two)
    for left, right in ((1, 1), (3, 3), (1, 2), (99, 1)):
        decided(made["id"], left, right, same=True, status=409)
        decided(made["id"], left, right, same=False, status=409)
    decided(made["id"], 0, 1, same=True, status=422)
    assert count(db, "match_decisions") == 0


def test_one_invoice_is_never_confirmed_twice(db: Connection) -> None:
    made = compared_bills(db, [bill()], [bill(), bill(), bill()])

    def say(right: int) -> int:
        body = {"left": 1, "right": right, "same": True}
        path = f"/comparisons/{made['id']}/decisions"
        return client.put(path, json=body, headers=headers("ana")).status_code

    with ThreadPoolExecutor(3) as pool:
        assert sorted(pool.map(say, (1, 2, 3))) == [200, 409, 409]
    answer = shown_again(made["id"])
    assert sorted(statuses(answer)) == ["matched", "missing_left", "missing_left"]
    assert count(db, "match_decisions") == 1


@pytest.mark.parametrize(("left", "right"), [(1, 2), (2, 1), (1, 1)])
def test_the_database_refuses_a_second_partner(db: Connection, left: int, right: int) -> None:
    made = compared_bills(db, [bill()], [bill(), bill()])
    decided(made["id"], 1, 1, same=True)
    with pytest.raises(UniqueViolation), db.transaction():
        db.execute(
            "INSERT INTO match_decisions (owner_id, comparison_id, left_position, "
            "right_position, same, created_by) VALUES ('ana', %s, %s, %s, true, 'ana')",
            [made["id"], left, right],
        )


def test_an_outdated_answer_takes_no_decision(db: Connection) -> None:
    made = compared_bills(db, [bill("A-1"), bill("B-1")], [bill("A-2"), bill("B-2")])
    before = decided(made["id"], 1, 1, same=False)
    decide(invoices(UUID(made["right"]["document_id"]))[1], "total", value="9.00")
    for left, same in ((2, True), (1, None)):
        refused = decided(made["id"], left, left, same=same, status=409)
        assert refused["detail"].startswith("The right file was read again or corrected since")
    # What was decided then is still there to see.
    after = shown_again(made["id"])
    assert (after["invoices"], after["decisions"]) == (before["invoices"], before["decisions"])
