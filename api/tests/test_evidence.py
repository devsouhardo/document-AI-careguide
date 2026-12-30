"""A value must stand where such a value belongs, with a label that fits it."""

from typing import Any

import pytest

from app.checks import labels, sums
from app.checks.sums import Sum
from app.extraction.interpret import interpret, read_page
from app.extraction.reply import PageReply
from app.files.page import Word
from app.schema.result import HEADER, LINE, Box, EmptyValue, Invoice, PagePlace, PrintedValue
from tests.test_route import cell

type Row = tuple[tuple[float, str], ...]

PAGE: tuple[Row, ...] = (
    ((0.1, "Northwind Paper Co."), (0.6, "Invoice no."), (0.8, "INV-7")),
    ((0.6, "PO number"), (0.8, "4417")),
    ((0.6, "Invoice date"), (0.8, "14 March 2026")),
    ((0.1, "Bill to"), (0.6, "Due date"), (0.8, "14 April 2026")),
    ((0.1, "Example Clinic"), (0.6, "Currency"), (0.8, "USD")),
    (),
    ((0.1, "Description"), (0.5, "Qty"), (0.6, "Unit price"), (0.8, "Amount")),
    ((0.1, "Copy paper"), (0.5, "20"), (0.6, "42.00"), (0.8, "840.00")),
    ((0.1, "Envelopes"), (0.5, "4"), (0.6, "80.00"), (0.8, "320.00")),
    (),
    ((0.6, "Subtotal"), (0.8, "1,160.00")),
    ((0.6, "Sales tax (8%)"), (0.8, "90.00")),
    ((0.6, "Total"), (0.8, "1,250.00")),
    ((0.6, "Balance due"), (0.8, "1,400.00")),
)
RIGHT = {
    "invoice_number": "INV-7",
    "invoice_date": "14 March 2026",
    "supplier": "Northwind Paper Co.",
    "customer": "Example Clinic",
    "currency": "USD",
    "subtotal": "1,160.00",
    "tax": "90.00",
    "total": "1,250.00",
}
ROWS = (("Copy paper", "20", "42.00", "840.00"), ("Envelopes", "4", "80.00", "320.00"))


def printed(page: tuple[Row, ...] = PAGE) -> list[Word]:
    words = []
    for number, row in enumerate(page):
        for left, text in row:
            for part in text.split():
                right = left + 0.008 * len(part)
                top = 0.05 + number * 0.03
                box = Box(left=left, top=top, right=right, bottom=top + 0.015)
                words.append(Word(text=part, box=box, confidence=None))
                left = right + 0.006
    return words


def without(*texts: str) -> tuple[Row, ...]:
    return tuple(tuple(one for one in row if one[1] not in texts) for row in PAGE)


def swapped(old: str, new: str) -> tuple[Row, ...]:
    return tuple(tuple((at, new if text == old else text) for at, text in row) for row in PAGE)


def copied(rows: Any, labelled: str | None, header: Any) -> PageReply:
    """The AI's reading. It claims a perfect label for each value, true or not."""
    claims = dict(zip(HEADER, map(str.title, HEADER), strict=True))
    whole = {
        name: cell(text, labelled or claims[name] if text else None)
        for name, text in header.items()
    }
    lines = [{name: cell(text) for name, text in zip(LINE, row, strict=True)} for row in rows]
    for line in lines:
        for one in line.values():
            del one["label"]
    columns = dict(zip(LINE, ("Description", "Qty", "Unit price", "Amount"), strict=True))
    return PageReply.model_validate({"invoices": [whole | {"columns": columns, "lines": lines}]})


def read(
    page: tuple[Row, ...] = PAGE, rows: Any = ROWS, labelled: str | None = None, **header: Any
) -> Invoice:
    (invoice,) = interpret(copied(rows, labelled, RIGHT | header), printed(page), 1)
    return invoice


def extras_of(page: tuple[Row, ...], rows: Any) -> tuple[Sum, ...]:
    """The charges and discounts found on the page."""
    (one,) = read_page(copied(rows, None, RIGHT), printed(page), 1)
    return one.extras


def problem(value: Any, name: str = "label") -> str | None:
    """What a failed check says. The value must also need review."""
    failed = [one.detail for one in value.checks if one.name == name and one.result == "fail"]
    assert value.status == "needs_review" or not failed
    return failed[0] if failed else None


def result_of(value: Any, name: str = "label") -> str:
    (check,) = [one for one in value.checks if one.name == name]
    return str(check.result)


def test_a_right_reading_is_confirmed_where_it_has_a_label() -> None:
    invoice = read()

    for name in HEADER:
        value = getattr(invoice, name)
        assert value.status == "confirmed", name
    # Its name has no label. It is the supplier's because the customer is named elsewhere.
    assert result_of(invoice.supplier) == "not_checked"
    assert problem(invoice.supplier, "layout") is None
    assert isinstance(invoice.line_items, tuple)
    for line in invoice.line_items:
        assert {getattr(line, name).status for name in LINE} == {"confirmed"}


def test_every_confirmed_value_has_a_position() -> None:
    invoice = read()
    assert isinstance(invoice.line_items, tuple)
    every = [getattr(invoice, name) for name in HEADER]
    every += [getattr(line, name) for line in invoice.line_items for name in LINE]
    for value in every:
        assert isinstance(value, PrintedValue)
        if value.status == "confirmed":
            assert isinstance(value.place, PagePlace)
            assert value.place.box


@pytest.mark.parametrize(
    ("field", "wrong", "label"),
    [
        ("invoice_date", "14 April 2026", "Due date"),
        ("invoice_number", "4417", "PO number"),
        ("total", "1,160.00", "Subtotal"),
        ("tax", "1,250.00", "Total"),
        ("supplier", "Example Clinic", "Bill to"),
    ],
)
def test_a_value_beside_another_label_is_flagged(field: str, wrong: str, label: str) -> None:
    value = getattr(read(PAGE, ROWS, None, **{field: wrong}), field)

    assert problem(value) == f'It stands beside "{label}", which is something else'
    # Our own label is shown, not the one the AI claimed.
    assert value.label == label


def test_supplier_and_customer_swapped_are_never_confirmed() -> None:
    invoice = read(supplier="Example Clinic", customer="Northwind Paper Co.")

    assert "Bill to" in (problem(invoice.supplier) or "")
    assert (result_of(invoice.customer), invoice.customer.status) == ("not_checked", "needs_review")
    named = swapped("Northwind Paper Co.", "From: Northwind Paper Co.")
    assert "From" in (problem(read(named, customer="Northwind Paper Co.").customer) or "")
    assert read(named).supplier.status == "confirmed"


def test_quantity_and_price_swapped_are_flagged() -> None:
    invoice = read(rows=(("Copy paper", "42.00", "20", "840.00"), ROWS[1]))

    assert isinstance(invoice.line_items, tuple)
    line: Any = invoice.line_items[0]
    assert "Unit price" in (problem(line.quantity) or "")
    assert "Qty" in (problem(line.unit_price) or "")
    assert line.amount.status == "confirmed"


def test_a_part_of_a_number_is_not_that_number() -> None:
    # `50` stands in `1,250.00`, and nowhere on its own.
    total = read(total="50").total
    assert isinstance(total, EmptyValue)
    assert total.status == "needs_review"

    split = swapped("1,250.00", "1 250,00")
    assert "longer number" in (problem(read(split, total="250,00").total, "position") or "")
    negative = swapped("1,250.00", "(1,250.00)")
    assert "less than zero" in (problem(read(negative).total, "position") or "")


def test_without_a_label_nothing_is_confirmed() -> None:
    page = without("Total", "Invoice date", "Description", "Qty", "Unit price", "Amount")
    invoice = read(page)

    assert result_of(invoice.total) == result_of(invoice.invoice_date) == "not_checked"
    assert isinstance(invoice.line_items, tuple)
    for line in invoice.line_items:
        for name in LINE:
            value = getattr(line, name)
            assert (result_of(value), value.status) == ("not_checked", "needs_review")


@pytest.mark.parametrize("label", ["Zahlbetrag", "Grand sum of it all:"])
def test_an_unusual_label_is_flagged(label: str) -> None:
    total = read(swapped("Total", label), labelled=label).total
    assert "isn't a label we know" in (problem(total) or "")


def test_an_unusual_column_heading_is_flagged() -> None:
    invoice = read(swapped("Qty", "Stk"))
    assert isinstance(invoice.line_items, tuple)
    assert '"Stk"' in (problem(invoice.line_items[0].quantity) or "")


def test_several_possible_values_are_flagged() -> None:
    page = (*PAGE, ((0.6, "Grand total"), (0.8, "1,300.00")))
    assert problem(read(page).total, "one_value") == (
        'The page also shows 1,300.00 beside "Grand total"'
    )
    page = (*PAGE, ((0.6, "Date of issue"), (0.8, "15 March 2026")))
    assert "15 March 2026" in (problem(read(page).invoice_date, "one_value") or "")
    # The same value twice is no conflict.
    page = (*PAGE, ((0.6, "Grand total"), (0.8, "1,250.00")))
    assert read(page).total.status == "confirmed"


def test_labels_can_stand_in_a_row_above_the_values() -> None:
    page: tuple[Row, ...] = (
        ((0.1, "Invoice no."), (0.3, "Invoice date"), (0.5, "Due date"), (0.7, "Total")),
        ((0.1, "INV-7"), (0.3, "14 March 2026"), (0.5, "14 April 2026"), (0.7, "1,250.00")),
    )
    alone = dict.fromkeys(RIGHT) | {
        name: RIGHT[name] for name in ("invoice_number", "invoice_date", "total")
    }
    invoice = read(page, rows=(), **alone)
    assert invoice.invoice_number.status == invoice.invoice_date.status == "confirmed"
    assert invoice.total.status == "confirmed"
    late = read(page, rows=(), **(alone | {"invoice_date": "14 April 2026"})).invoice_date
    assert "Due date" in (problem(late) or "")


def test_the_total_column_of_the_lines_is_not_the_invoice_total() -> None:
    page = (
        ((0.1, "Description"), (0.5, "Qty"), (0.6, "Unit price"), (0.8, "Total")),
        ((0.1, "Copy paper"), (0.5, "20"), (0.6, "42.00"), (0.8, "840.00")),
    )
    total = read(page, rows=ROWS[:1], total="840.00", subtotal=None, tax=None).total
    assert "column heading" in (problem(total) or "")


def test_a_missing_tax_is_confirmed_only_when_the_page_has_no_tax_label() -> None:
    page = without("Sales tax (8%)", "90.00")
    assert read(page, tax=None).tax.status == "confirmed"

    missed = read(tax=None).tax
    assert problem(missed, "label_absent") == 'The page has 90.00 beside "Sales tax (8%)"'
    # A number or a name is often printed without a label, so no label proves nothing.
    page = without("Invoice no.", "INV-7", "Bill to", "Example Clinic")
    invoice = read(page, invoice_number=None, customer=None)
    assert invoice.invoice_number.status == invoice.customer.status == "needs_review"


def test_an_empty_cell_is_compared_with_its_column() -> None:
    page = tuple(tuple(one for one in row if one != (0.6, "42.00")) for row in PAGE)
    rows = (("Copy paper", "20", None, "840.00"), ("Envelopes", "4", None, "320.00"))
    invoice = read(page, rows=rows)

    assert isinstance(invoice.line_items, tuple)
    first, second = (line.unit_price for line in invoice.line_items)
    assert first.status == "confirmed"
    assert "80.00" in (problem(second, "label_absent") or "")


def test_a_currency_is_confirmed_by_the_amount_beside_it() -> None:
    page = swapped("Currency", "Ref")
    assert read(page).currency.status == "needs_review"
    page = without("Currency", "USD")
    beside = tuple(
        tuple((at, "USD 1,250.00" if text == "1,250.00" else text) for at, text in row)
        for row in page
    )
    assert read(beside).currency.status == "confirmed"
    two = (*beside, ((0.6, "Paid"), (0.8, "EUR 1,100.00")))
    assert "EUR" in (problem(read(two).currency, "one_value") or "")


@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("invoice_date", "issued at"),
        ("invoice_number", "Receipt # No."),
        ("total", "Due payable:"),
    ],
)
def test_labels_added_after_they_were_flagged(field: str, label: str) -> None:
    assert labels.fit(field, label) == "yes"


# --- What is no question any more ---------------------------------------------------------------


@pytest.mark.parametrize(("paid", "status"), [(None, "confirmed"), ("50.00", "needs_review")])
def test_a_balance_is_the_total_when_nothing_was_paid(paid: str | None, status: str) -> None:
    left = "1,200.00" if paid else "1,250.00"
    page = (
        *without("Total", "1,250.00", "Balance due", "1,400.00"),
        ((0.6, "Retainer applied"), (0.8, paid)) if paid else (),
        ((0.6, "Balance due"), (0.8, left)),
    )
    assert sums.check(read(page, total=left)).total.status == status
    # The page has a total too.
    assert sums.check(read(total="1,400.00")).total.status == "needs_review"


def test_a_table_by_tax_rate_is_no_doubt_when_the_sums_come_out() -> None:
    rate = ((0.1, "VAT amount"), (0.3, "40.00"))
    table = ((0.1, "Total"), (0.3, "1,160.00"), (0.45, "90.00"))
    page = (*PAGE[:10], rate, *PAGE[10:], table)
    found = sums.check(read(page))
    assert found.tax.status == found.total.status == "confirmed"

    # The larger one can be the real total, with a tip or the shipping.
    tip = (*PAGE, ((0.6, "Tip"), (0.8, "50.00")), ((0.6, "Grand total"), (0.8, "1,300.00")))
    assert sums.check(read(tip)).total.status == "needs_review"
    # And after a discount, so can the smaller one.
    rewards = ((0.6, "Rewards redeemed"), (0.8, "50.00"))
    for last in (
        (((0.6, "Discount"), (0.8, "50.00")), ((0.6, "Total"), (0.8, "1,200.00"))),
        (rewards, ((0.6, "Total"), (0.8, "1,200.00"))),
        (rewards, ((0.1, "Due 14.04.2026"), (0.6, "Total"), (0.8, "1,200.00"))),
        (((0.1, "Total"), (0.2, "1,200.00"), (0.6, "Rewards"), (0.8, "50.00")),),
    ):
        less = (*PAGE, *last)
        (one,) = read_page(copied(ROWS, None, RIGHT), printed(less), 1)
        assert sums.check(one.invoice, one.extras).total.status == "needs_review", last
    # A cent more isn't exactly the total.
    cent = (*without("Balance due", "1,400.00"), ((0.6, "Total"), (0.8, "1,250.01")))
    assert sums.check(read(cent, total="1,250.01")).total.status == "needs_review"

    # Two taxes that only together make the total are each a part of the tax.
    parts = (*without("90.00"), ((0.6, "VAT"), (0.8, "50.00")), ((0.6, "GST"), (0.8, "40.00")))
    (one,) = read_page(copied(ROWS, None, RIGHT | {"tax": "50.00"}), printed(parts), 1)
    assert sums.check(one.invoice, one.extras).tax.status == "needs_review"

    # Without the subtotal, nothing says which of them it is.
    again = sums.check_again(found.model_copy(update={"subtotal": read(subtotal=None).subtotal}))
    assert again.tax.status == again.total.status == "needs_review"


def test_amount_heads_the_quantities_only_before_a_price_and_a_total() -> None:
    columns = {"Qty": "Amount", "Unit price": "Price", "Amount": "Total"}
    page = tuple(tuple((at, columns.get(text, text)) for at, text in row) for row in PAGE)
    found = read(page)
    assert isinstance(found.line_items, tuple)
    assert {line.quantity.status for line in found.line_items} == {"confirmed"}

    # Read the other way round, the numbers still make each other. The columns don't fit.
    turned = read(page, rows=(("Copy paper", "840.00", "42.00", "20"), ROWS[1]))
    assert isinstance(turned.line_items, tuple)
    assert problem(turned.line_items[0].quantity)


@pytest.mark.parametrize(
    "page",
    [
        # Nobody says who the customer is, so it could be either name.
        without("Bill to"),
        # A letterhead doesn't stand below the lines.
        (*without("Northwind Paper Co."), ((0.1, "Northwind Paper Co."),)),
        # Another part of the name may follow.
        (((0.1, "Northwind Paper Co."),), ((0.1, "Holdings"),), *PAGE[1:]),
        # The city of an address, and one of two names in a row.
        (((0.1, "Acme Ltd"),), (), ((0.1, "Northwind Paper Co."),), *PAGE[1:]),
        (((0.1, "Northwind Paper Co."), (0.7, "Acme Ltd")), *PAGE[1:]),
        (((0.1, "Welcome to Acme"),), (), ((0.1, "Northwind Paper Co."),), *PAGE[1:]),
        # `Tax invoice` and the date say nothing about a name further away in the row.
        (((0.1, "Tax invoice"), (0.7, "Acme")), (), ((0.1, "Northwind Paper Co."),), *PAGE[1:]),
        (((0.1, "Northwind Paper Co."), (0.4, "Date 1 May"), (0.7, "Acme")), *PAGE[1:]),
        # A marketplace, with the seller below.
        (*PAGE, ((0.1, "Sold by"), (0.3, "Acme"))),
        (*PAGE, ((0.1, "Items sold & shipped by Acme Ltd"),)),
        # The logo is a picture, and this is the rest of an address.
        (((0.1, "Address: 1 High Street"),), ((0.1, "Northwind Paper Co."),), *PAGE[1:]),
        (((0.1, "Bill to"), (0.3, "Example Clinic")), (), *PAGE[:3], *PAGE[5:]),
        (((0.1, "Acme Invoice"),), (), ((0.1, "Northwind Paper Co."),), *PAGE[1:]),
    ],
)
def test_a_supplier_that_its_place_does_not_prove_is_asked_about(page: tuple[Row, ...]) -> None:
    assert read(page).supplier.status == "needs_review"


@pytest.mark.parametrize("title", ["TAX INVOICE", "CREDIT NOTE", "cafe.example", "1 High Street"])
def test_the_title_of_the_page_is_no_supplier(title: str) -> None:
    page = (((0.1, title),), *PAGE[1:])
    assert read(page, supplier=title).supplier.status == "needs_review"
