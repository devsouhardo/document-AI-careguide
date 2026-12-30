"""Plain maths over printed numbers. Random invoices use a fixed seed, so a failure repeats."""

import random
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pytest

from app.checks import required, sums
from app.checks.labels import extra_kind
from app.checks.sums import Sum
from app.extraction import values
from app.extraction.assemble import ReadPage, assemble
from app.schema.result import (
    CalculatedValue,
    CellPlace,
    EmptyValue,
    Invoice,
    LineItem,
    PrintedValue,
)
from tests.test_evidence import (
    PAGE,
    RIGHT,
    ROWS,
    copied,
    extras_of,
    printed,
    problem,
    read,
    result_of,
)

CENT = Decimal("0.01")
MANY = 3000


def shown(value: Any, cell: str = "A1") -> PrintedValue[Any]:
    return PrintedValue[Any](
        printed=str(value),
        value=value,
        label=None,
        place=CellPlace(sheet=None, cell=cell),
        checks=(),
    )


def nothing(reason: Any = "not_printed") -> EmptyValue:
    return EmptyValue(reason=reason, printed=None, label=None, place=None, checks=())


def invoice(lines: Any = (), **numbers: Any) -> Invoice:
    """`lines` holds quantity, unit price and amount. None is a value that isn't printed."""

    def one(value: Any, cell: str) -> Any:
        return nothing() if value is None else shown(Decimal(str(value)), cell)

    items = tuple(
        LineItem(
            description=shown("Paper", f"A{row}"),
            quantity=one(quantity, f"B{row}"),
            unit_price=one(price, f"C{row}"),
            amount=one(amount, f"D{row}"),
        )
        for row, (quantity, price, amount) in enumerate(lines, start=2)
    )
    names = ("subtotal", "tax", "total")
    return Invoice(
        invoice_number=shown("A-1"),
        invoice_date=shown(date(2026, 3, 14)),
        supplier=shown("Acme"),
        customer=shown("Example Clinic"),
        currency=shown("USD"),
        line_items=items or nothing(),
        **{name: one(numbers.get(name), f"F{at}") for at, name in enumerate(names, start=100)},
    )


def faults(checked: Invoice) -> set[str]:
    values: list[Any] = [checked.subtotal, checked.tax, checked.total]
    if isinstance(checked.line_items, tuple):
        for line in checked.line_items:
            values += [line.quantity, line.unit_price, line.amount]
    return {
        check.name for value in values for check in getattr(value, "checks", ())
        if check.result == "fail"
    }  # fmt: skip


def named(value: Any) -> dict[str, tuple[str, bool]]:
    return {check.name: (check.result, check.confirms) for check in value.checks}


# --- Random invoices ---------------------------------------------------------------------------


def money(low: int, high: int, chance: random.Random) -> Decimal:
    return Decimal(chance.randint(low, high)) / 100


def random_invoice(chance: random.Random) -> tuple[dict[str, Any], list[Sum]]:
    """Correct by construction: with or without tax, in or on top of the prices, and extras."""
    lines = []
    for _ in range(chance.randint(1, 12)):
        quantity = Decimal(chance.choice([1, 2, 3, 7, 12, 40, 250])) / chance.choice([1, 1, 1, 2])
        price = money(5, 90000, chance)
        lines.append([quantity, price, (quantity * price).quantize(CENT, ROUND_HALF_UP)])
    subtotal = sum((line[2] for line in lines), Decimal(0))
    extras = []
    if chance.random() < 0.3:
        extras.append(Sum("discount", chance.choice([1, -1]) * money(100, 5000, chance)))
    if chance.random() < 0.3:
        extras.append(Sum("charge", money(100, 5000, chance)))
    rate = Decimal(chance.choice([0, 5, 8, 19, 25])) / 100
    tax = (subtotal * rate).quantize(CENT, ROUND_HALF_UP) if rate else None
    total = subtotal + (tax or 0) + sum((one.change for one in extras), Decimal(0))
    whole = {"lines": lines, "subtotal": subtotal, "tax": tax, "total": total}
    if chance.random() < 0.2:
        whole["subtotal"] = None
    return whole, extras


def test_thousands_of_random_correct_invoices_pass() -> None:
    chance = random.Random(28)  # noqa: S311 - only test data
    for _ in range(MANY):
        numbers, extras = random_invoice(chance)
        checked = sums.check(invoice(**numbers), extras)

        assert faults(checked) == set(), numbers
        assert checked.total.status == "confirmed" or numbers["subtotal"] is None, numbers


def test_the_same_invoices_with_one_changed_amount_fail() -> None:
    chance = random.Random(28)  # noqa: S311 - only test data
    missed = 0
    for _ in range(MANY):
        numbers, extras = random_invoice(chance)
        names = [name for name in ("subtotal", "tax", "total") if numbers[name] is not None]
        which = chance.choice([*names, "line"])
        # Every size of mistake, from two cents to a slipped decimal point.
        off = chance.choice([Decimal("0.02"), Decimal("0.90"), Decimal(9), Decimal(90)])
        off *= chance.choice([1, -1])
        if which == "line":
            line = chance.choice(numbers["lines"])
            line[chance.choice([1, 2]) if line[0] >= 1 else 2] += off
        else:
            numbers[which] += off
        missed += not faults(sums.check(invoice(**numbers), extras))

    # A tax that isn't in the sum can't be checked, when prices already include it.
    assert missed == 0


# --- Single rules ------------------------------------------------------------------------------


def test_a_line_that_is_wrong_flags_every_number_in_it() -> None:
    checked = sums.check(invoice([(3, "1050.00", "3510.00")], total="3510.00"))

    assert isinstance(checked.line_items, tuple)
    line: Any = checked.line_items[0]
    for name in ("quantity", "unit_price", "amount"):
        assert problem(getattr(line, name), "line_adds_up") == (
            "3 times 1050.00 is 3150.00, not 3510.00"
        )


def test_a_line_that_is_right_confirms_only_its_amount() -> None:
    checked = sums.check(invoice([(2, "4.50", "9.00")]))

    assert isinstance(checked.line_items, tuple)
    line: Any = checked.line_items[0]
    assert named(line.amount)["line_adds_up"] == ("pass", True)
    # Swapped, they would give the same amount.
    assert named(line.quantity) == named(line.unit_price) == {}


@pytest.mark.parametrize(
    ("price", "amount", "right"),
    [
        ("0.333", "1.00", True),
        ("0.334", "1.01", True),
        ("0.333", "1.02", False),
        ("100000.00", "300000.02", False),
    ],
)
def test_a_cent_is_allowed_and_never_a_share(price: str, amount: str, right: bool) -> None:
    assert (faults(sums.check(invoice([(3, price, amount)]))) == set()) is right


def test_a_receipt_with_only_a_total_is_not_checked() -> None:
    checked = sums.check(invoice(total="26.00"))

    assert named(checked.total) == {"total_adds_up": ("not_checked", True)}
    assert checked.total.status == "needs_review"


def test_a_line_without_an_amount_leaves_nothing_to_add_up() -> None:
    lines = [(1, "5.00", "5.00"), (1, None, None)]
    assert named(sums.check(invoice(lines, subtotal="9.00")).subtotal)["lines_add_up"] == (
        "not_checked", True,
    )  # fmt: skip
    # But when the rest comes out exactly, the other line cost nothing.
    assert named(sums.check(invoice(lines, subtotal="5.00")).subtotal)["lines_add_up"] == (
        "pass", True,
    )  # fmt: skip


def test_a_number_that_could_not_be_read_is_no_mistake() -> None:
    whole = invoice([(1, "5.00", "5.00")], total="6.00")
    lost = whole.model_copy(update={"subtotal": nothing("unreadable")})
    assert faults(sums.check(lost)) == set()
    lost = invoice(subtotal="5.00", total="6.00")
    lost_tax = sums.check(lost.model_copy(update={"tax": nothing("unreadable")}))
    assert named(lost_tax.total) == {"total_adds_up": ("not_checked", True)}


def test_a_value_we_worked_out_proves_nothing() -> None:
    worked_out = CalculatedValue(value=Decimal("5.00"), reason="not_printed")
    whole = invoice(tax="1.00", total="6.00").model_copy(update={"subtotal": worked_out})
    assert named(sums.check(whole).total) == {"total_adds_up": ("not_checked", True)}


def test_tax_in_the_prices_passes_but_confirms_nothing() -> None:
    checked = sums.check(invoice(subtotal="120.00", tax="20.00", total="120.00"))
    assert named(checked.total) == {"total_adds_up": ("pass", False)}
    assert checked.total.status == "needs_review"


def test_an_amount_cannot_prove_itself() -> None:
    whole = invoice([(None, None, "26.00")], total="26.00")
    assert named(sums.check(whole).total)["lines_add_up"] == ("pass", True)
    # The AI gave the one printed number twice, as the line and as the total.
    same = whole.model_copy(update={"total": shown(Decimal("26.00"), "D2")})
    assert named(sums.check(same).total)["lines_add_up"] == ("pass", False)


@pytest.mark.parametrize(
    ("label", "amount", "total"),
    [
        ("Shipping", "15.00", "1,265.00"),
        ("Discount (10%)", "-50.00", "1,200.00"),
        ("Discount", "50.00", "1,200.00"),
        ("Rounding", "-0.05", "1,249.95"),
    ],
)
def test_charges_and_discounts_on_the_page_count(label: str, amount: str, total: str) -> None:
    rows = [tuple((at, total if text == "1,250.00" else text) for at, text in row) for row in PAGE]

    def total_of(page: Any) -> Any:
        words = printed(page)
        text = " ".join(word.text for word in words)
        reply = copied(ROWS, None, RIGHT | {"total": total})
        (whole,) = assemble([ReadPage(1, text, words, reply)]).invoices
        return whole.total

    assert problem(total_of(tuple(rows)), "total_adds_up")
    found = total_of((*rows, ((0.6, label), (0.8, amount))))
    assert named(found)["total_adds_up"] == ("pass", True)


def test_a_line_called_delivery_is_not_a_charge_on_top() -> None:
    assert extra_kind("Delivery") == "charge"
    assert extra_kind("Member discount") == "discount"
    assert extra_kind("Total before discount") is None
    extras = (Sum("charge", Decimal(15)),)
    whole = invoice([(1, "15.00", "15.00")], subtotal="15.00", total="30.00")
    # With it the total comes out, so the one who collects the charges leaves such a line away.
    assert faults(sums.check(whole, extras)) == set()
    assert "total_adds_up" in faults(sums.check(whole))
    page = tuple(
        tuple((at, "Delivery" if text == "Envelopes" else text) for at, text in row) for row in PAGE
    )
    assert extras_of(page, (ROWS[0], ("Delivery", *ROWS[1][1:]))) == ()


# --- Formats and required values ---------------------------------------------------------------


def test_both_ways_to_write_a_number() -> None:
    assert values.amount("1.234,56") == values.amount("1,234.56") == Decimal("1234.56")


@pytest.mark.parametrize(
    ("field", "text"),
    [("invoice_date", "03/04/2026"), ("total", "1.234"), ("currency", "$")],
)
def test_what_has_two_meanings_is_never_guessed(field: str, text: str) -> None:
    old = RIGHT[field]
    page = tuple(tuple((at, text if one == old else one) for at, one in row) for row in PAGE)
    alone = dict.fromkeys(RIGHT) | {field: text}
    value = getattr(read(page, (), None, **alone), field)
    assert (value.kind, value.reason, value.printed) == ("empty", "unclear", text)
    assert value.status == "needs_review"


def test_a_receipt_needs_less_than_an_invoice() -> None:
    bare = invoice(total="5.00").model_copy(
        update=dict.fromkeys(("invoice_number", "invoice_date", "customer"), nothing())
    )
    assert required.kind_of(bare, "Corner Cafe 2 x Tea 5.00") == "receipt"
    assert required.kind_of(bare, "INVOICE 5.00") == "invoice"
    assert required.kind_of(invoice(), "Corner Cafe") == "invoice"

    receipt = required.check(bare, "receipt")
    assert problem(receipt.invoice_date, "required") == "A receipt should have a date"
    assert receipt.invoice_number.checks == ()
    whole = required.check(bare, "invoice")
    assert problem(whole.invoice_number, "required") == "An invoice should have a number"


def test_the_label_and_the_sum_are_both_kept() -> None:
    total = sums.check(read()).total
    assert result_of(total) == result_of(total, "total_adds_up") == "pass"
    assert replace(Sum("charge", CENT), kind="discount").change == -CENT
