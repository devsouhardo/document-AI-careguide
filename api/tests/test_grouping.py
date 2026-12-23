"""Which pages belong to one invoice, and what becomes of their values."""

from decimal import Decimal
from typing import Any

import pytest

from app.extraction.grouping import Choice, Part, group
from app.extraction.reply import Columns
from app.schema.result import (
    HEADER,
    Box,
    EmptyValue,
    Invoice,
    LineItem,
    PagePlace,
    PrintedValue,
)
from app.settings import ROOT

FIXTURES = ROOT / "fixtures"
BOX = Box(left=0.1, top=0.1, right=0.2, bottom=0.2)
COLUMNS = Columns(description="Item", quantity="Qty", unit_price="Price", amount="Amount")
NONE = Columns(description=None, quantity=None, unit_price=None, amount=None)


def value(text: str | None, page: int) -> Any:
    if text is None:
        return EmptyValue(reason="not_printed", printed=None, label=None, place=None, checks=())
    return PrintedValue[Any](
        printed=text,
        value=Decimal(text) if text.isdecimal() else text,
        label=None,
        place=PagePlace(page=page, box=BOX),
        checks=(),
    )


def part(
    page: int,
    *lines: tuple[str | None, str],
    text: str = "",
    columns: Columns = COLUMNS,
    **header: str,
) -> Part:
    """One page with these lines and header values."""
    fields = {name: value(header.get(name), page) for name in HEADER}
    items = tuple(
        {
            "description": value(description, page),
            "quantity": value(None, page),
            "unit_price": value(None, page),
            "amount": value(amount, page),
        }
        for description, amount in lines
    )
    invoice = Invoice.model_construct(
        **fields,
        line_items=tuple(LineItem.model_construct(**item) for item in items)
        if items
        else value(None, page),
    )
    return Part(page, invoice, columns, text)


@pytest.fixture(autouse=True)
def plain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the format's own rules, so that the made-up parts can stay this simple."""
    monkeypatch.setattr(Invoice, "model_validate", lambda fields: Invoice.model_construct(**fields))


def pages(found: list[Invoice]) -> list[tuple[int, ...]]:
    return [invoice.pages for invoice in found]


def doubts(invoice: Invoice) -> list[str | None]:
    return [check.detail for check in invoice.checks if check.result == "fail"]


def descriptions(invoice: Invoice) -> list[str]:
    assert isinstance(invoice.line_items, tuple)
    return [getattr(line.description, "printed", "") for line in invoice.line_items]


FIRST = part(1, ("Lamp", "10"), invoice_number="A-1", supplier="Acme Ltd")


@pytest.mark.parametrize(
    "second",
    [
        part(2, ("Desk", "20"), invoice_number="A-1", total="30"),
        part(2, ("Desk", "20"), invoice_number="a 1", supplier="ACME", total="30"),
        part(2, ("Desk", "20"), text="Page 2 of 2", columns=NONE, total="30"),
        part(2, ("Desk", "20"), text="Acme Ltd, continued", columns=NONE, total="30"),
        part(2, ("Desk", "20"), text="Brought forward 10.00", columns=NONE, total="30"),
        part(2, ("Desk", "20"), supplier="Acme Ltd", columns=NONE, total="30"),
        part(2, ("Desk", "20"), total="30"),
    ],
)
def test_a_second_page_is_joined_with_certainty(second: Part) -> None:
    (invoice,) = group([FIRST, second])

    assert pages([invoice]) == [(1, 2)]
    assert doubts(invoice) == []
    assert descriptions(invoice) == ["Lamp", "Desk"]
    assert getattr(invoice.invoice_number, "printed", None) == "A-1"
    assert getattr(invoice.total, "printed", None) == "30"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # The same supplier, with a number of its own.
        (FIRST, part(2, ("Desk", "20"), invoice_number="A-2", supplier="Acme Ltd")),
        (FIRST, part(2, ("Desk", "20"), text="Page 1 of 2", supplier="Acme Ltd")),
        # Two receipts, which never have numbers.
        (
            part(1, ("Tea", "3"), supplier="Cafe", total="3"),
            part(2, ("Cake", "4"), supplier="Cafe", total="4"),
        ),
        (
            part(1, ("Tea", "3"), supplier="Cafe", total="3"),
            part(1, ("Cake", "4"), supplier="Cafe", total="4"),
        ),
        # A second copy of the same invoice.
        (FIRST, part(2, ("Lamp", "10"), invoice_number="A-1", supplier="Acme Ltd")),
    ],
)
def test_others_stay_separate(first: Part, second: Part) -> None:
    found = group([first, second])

    assert pages(found) == [(first.page,), (second.page,)]


def test_a_page_without_a_heading_is_joined_or_flagged_and_never_dropped() -> None:
    unfinished = part(1, ("Lamp", "10"), invoice_number="A-1")
    finished = part(1, ("Lamp", "10"), invoice_number="A-1", total="10")
    bare = part(2, ("Desk", "20"), columns=NONE)

    (joined,) = group([unfinished, bare])
    assert descriptions(joined) == ["Lamp", "Desk"]
    assert doubts(joined) == ["Nothing on page 2 says that it belongs to page 1"]

    (_, alone) = group([finished, bare])
    assert descriptions(alone) == ["Desk"]
    assert doubts(alone) == ["Page 2 has no heading, so it may belong to another invoice"]


def test_page_numbers_of_the_whole_file_join_nothing() -> None:
    both = [part(n, ("Lamp", "10"), text=f"Page {n} of 9", invoice_number=f"A-{n}") for n in (1, 2)]
    assert pages(group(both)) == [(1,), (2,)]


def test_pieces_with_other_pages_between_them_are_flagged() -> None:
    other = part(2, ("Desk", "20"), invoice_number="B-9", supplier="Bee Ltd", total="20")
    last = part(3, ("Sofa", "5"), invoice_number="A-1", supplier="Acme Ltd", total="15")

    found = group([FIRST, other, last])

    assert pages(found) == [(1,), (2,), (3,)]
    note = "Parts of the same invoice begin on pages 1, 3"
    assert [doubts(invoice) for invoice in found] == [[note], [], [note]]


@pytest.mark.parametrize(
    ("field", "first", "second"),
    [("total", "10", "30"), ("customer", "Example Clinic", "Another Clinic")],
)
def test_pages_that_disagree_are_flagged(field: str, first: str, second: str) -> None:
    one: dict[str, Any] = {"invoice_number": "A-1", field: first}
    other: dict[str, Any] = {"invoice_number": "A-1", field: second}
    (invoice,) = group([part(1, ("Lamp", "10"), **one), part(2, ("Desk", "20"), **other)])
    (check,) = [one for one in getattr(invoice, field).checks if one.name == "same_on_every_page"]
    assert check.result == "fail"
    assert first in check.detail
    assert second in check.detail


def test_the_same_number_under_another_name_is_not_joined() -> None:
    (one, other) = group([FIRST, part(2, ("Desk", "20"), invoice_number="A-1", supplier="Bee")])
    assert doubts(other) == ["Pages 1 and 2 have the same number, but another name"]
    assert "Lamp" in descriptions(one)


def test_repeated_headings_and_sums_carried_forward_are_not_lines() -> None:
    (invoice,) = group(
        [
            part(1, ("Lamp", "10"), ("Carried forward", "10"), invoice_number="A-1"),
            part(
                2,
                ("Balance brought forward", "10"),
                ("Item", "Amount"),
                ("Forward planning", "20"),
                invoice_number="A-1",
            ),
        ]
    )
    assert descriptions(invoice) == ["Lamp", "Forward planning"]


def test_a_line_repeated_across_the_break_is_kept_and_flagged() -> None:
    (invoice,) = group(
        [
            part(1, ("Lamp", "10"), ("Desk", "20"), invoice_number="A-1"),
            part(2, ("Desk", "20"), ("Sofa", "5"), invoice_number="A-1"),
        ]
    )
    assert descriptions(invoice) == ["Lamp", "Desk", "Desk", "Sofa"]
    assert isinstance(invoice.line_items, tuple)
    flagged = [
        any(check.name == "repeated_line" for check in getattr(line.amount, "checks", ()))
        for line in invoice.line_items
    ]
    assert flagged == [False, False, True, False]


@pytest.mark.parametrize(
    ("choice", "second", "expected"),
    [
        ("split", part(2, ("Desk", "20"), invoice_number="A-1"), [(1,), (2,)]),
        ("join", part(2, ("Desk", "20"), invoice_number="B-2"), [(1, 2)]),
    ],
)
def test_a_person_decides_last(
    choice: Choice, second: Part, expected: list[tuple[int, ...]]
) -> None:
    found = group([FIRST, second], {2: choice})
    assert pages(found) == expected
    assert doubts(found[0]) == []
