"""What the layout of a receipt proves about lines without column headings, and what it can't."""

from typing import Any

import pytest

from app.checks.layout import NAME, asked_together
from app.extraction.interpret import read_page
from app.extraction.reply import PageReply
from app.schema.result import LINE, Invoice, LineItem
from tests.test_evidence import Row, copied, printed

type Page = tuple[Row, ...]

SHOP: Page = (((0.3, "Corner Cafe"),), ((0.3, "Date"), (0.4, "30 Mar 2026")), ())
# An item that was sold twice shows that the first number is the quantity.
SOLD = (("Flat white", "3", None, "13.50"), ("Banana bread", "2", None, "10.50"),
        ("Flat white", "1", None, "4.50"))  # fmt: skip
END: Page = ((), ((0.3, "TOTAL"), (0.65, "$"), (0.7, "28.50")))
HEADER = {
    "invoice_number": None,
    "invoice_date": "30 Mar 2026",
    "supplier": "Corner Cafe",
    "customer": None,
    "currency": "$",
    "subtotal": None,
    "tax": None,
    "total": "28.50",
}
NONE = dict.fromkeys(LINE)


def rows(sold: Any = SOLD) -> Page:
    return tuple(
        tuple(
            (at, text)
            for at, text in ((0.3, count), (0.35, name), (0.6, price), (0.7, amount))
            if text
        )
        for name, count, price, amount in sold
    )


def reply(sold: Any = SOLD, **header: Any) -> PageReply:
    whole = copied(sold, None, HEADER | header).model_dump()
    whole["invoices"][0]["columns"] = NONE
    return PageReply.model_validate(whole)


def read(page: Page | None = None, sold: Any = SOLD, scan: bool = False, **header: Any) -> Invoice:
    words = printed(page or SHOP + rows(sold) + END)
    if scan:
        words = [word.model_copy(update={"confidence": 0.99}) for word in words]
    (found,) = read_page(reply(sold, **header), words, 1)
    return found.invoice


def lines(invoice: Invoice) -> tuple[LineItem, ...]:
    assert isinstance(invoice.line_items, tuple)
    return invoice.line_items


def layout(value: Any) -> tuple[str, str | None]:
    (check,) = [one for one in value.checks if one.name == NAME]
    return check.result, check.detail


def confirmed(invoice: Invoice, field: str) -> set[bool]:
    return {getattr(line, field).status == "confirmed" for line in lines(invoice)}


def test_a_receipt_that_is_accounted_for_confirms_its_lines() -> None:
    found = read()

    for field in ("description", "quantity", "unit_price"):
        assert confirmed(found, field) == {True}, field
    # Every word on the page is something else.
    assert found.invoice_number.status == found.customer.status == "confirmed"
    # Whose name it is, and which dollar, a person must still say.
    assert found.supplier.status == found.currency.status == "needs_review"


def test_a_number_that_nothing_explains_is_not_a_quantity() -> None:
    """They could be the numbers of the items on the menu."""
    sold = (SOLD[0], SOLD[1], ("Green tea", "1", None, "4.50"))
    found = read(sold=sold)

    assert confirmed(found, "quantity") == {False}
    assert layout(lines(found)[0].quantity)[0] == "not_checked"
    assert confirmed(found, "description") == confirmed(found, "unit_price") == {True}


@pytest.mark.parametrize("numbers", ["123", "777"])
def test_the_number_of_a_line_or_an_item_is_not_a_quantity(numbers: str) -> None:
    sold = [(name, n, None, amount) for n, (name, _, _, amount) in zip(numbers, SOLD, strict=True)]
    assert confirmed(read(sold=sold), "quantity") == {False}


@pytest.mark.parametrize(
    ("page", "why"),
    [
        # A price that the AI said isn't there.
        (rows((*SOLD[:2], ("Flat white", "1", "4.40", "4.50"))), 'also shows "4.40"'),
        # A part of the description that it left out.
        (rows((SOLD[0], ("Banana bread toasted", *SOLD[1][1:]), SOLD[2])), 'shows "toasted"'),
        ((*rows(SOLD[:1]), ((0.35, "oat milk"),), *rows(SOLD[1:])), '"oat" stands so near'),
        ((*rows(), ((0.35, "to go"),)), '"to" stands so near'),
        ((((0.35, "Large"),), *rows()), '"Large" stands so near'),
    ],
)
def test_something_left_over_proves_nothing(page: Page, why: str) -> None:
    found = read(SHOP + page + END)

    for field in ("description", "quantity", "unit_price"):
        assert confirmed(found, field) == {False}, field
    result, detail = layout(lines(found)[0].unit_price)
    assert result == "not_checked"
    assert why in (detail or "")
    assert found.customer.status == "needs_review"


def test_lines_that_do_not_make_the_total_are_not_proven() -> None:
    page = (*SHOP, *rows(), (), ((0.3, "TOTAL"), (0.7, "29.50")))
    found = read(page, total="29.50")

    assert confirmed(found, "description") == confirmed(found, "unit_price") == {False}


@pytest.mark.parametrize("name", ["7 Up", "Leaflets, 500", "Delivery", "VISA"])
def test_a_description_that_may_be_something_else_is_not_proven(name: str) -> None:
    sold = (SOLD[0], (name, *SOLD[1][1:]), SOLD[2])
    assert confirmed(read(sold=sold), "description") == {False}


@pytest.mark.parametrize(
    "sold",
    [
        ("Coffee", "Large", None, "3.00"),
        ("Coffee", None, "decaf", "3.00"),
    ],
)
def test_a_word_read_as_a_number_leaves_the_line_open(sold: Any) -> None:
    word = sold[1] or sold[2]
    page = (
        *SHOP,
        ((0.3, word), (0.4, "Coffee"), (0.7, "3.00")),
        (),
        ((0.3, "TOTAL"), (0.7, "3.00")),
    )
    found = read(page, (sold,), total="3.00", currency=None)

    assert confirmed(found, "description") == {False}


def test_a_word_that_is_also_a_currency_is_not_a_mark() -> None:
    page = (
        *SHOP,
        ((0.3, "PEN"), (0.35, "drawing"), (0.7, "3.00")),
        (),
        ((0.3, "TOTAL"), (0.7, "3.00")),
    )
    found = read(page, (("drawing", None, None, "3.00"),), total="3.00", currency=None)

    assert confirmed(found, "description") == {False}


def test_a_name_copied_from_two_rows_leaves_the_customer_open() -> None:
    page = (SHOP[0], ((0.3, "Ana Example"),), *SHOP[1:], *rows(), *END)
    found = read(page, supplier="Corner Cafe Ana Example")

    assert found.invoice_number.status == found.customer.status == "needs_review"


def test_a_number_that_could_be_the_price_leaves_the_price_open() -> None:
    sold = (("Flat white", "4.50", None, "13.50"), ("Banana bread", "5.25", None, "10.50"))
    page = (*SHOP, *rows(sold), (), ((0.3, "TOTAL"), (0.7, "24.00")))
    found = read(page, sold, total="24.00")

    assert confirmed(found, "description") == {True}
    assert confirmed(found, "quantity") == confirmed(found, "unit_price") == {False}


def test_without_any_other_number_quantity_and_price_are_not_printed() -> None:
    sold = [(name, None, None, amount) for name, _, _, amount in SOLD]
    found = read(sold=sold)
    assert confirmed(found, "quantity") == confirmed(found, "unit_price") == {True}


def test_a_scan_proves_nothing_by_layout() -> None:
    found = read(scan=True)

    for field in ("description", "quantity", "unit_price"):
        assert confirmed(found, field) == {False}, field
        assert all(asked_together(getattr(line, field)) for line in lines(found))
    assert found.customer.status == "needs_review"


@pytest.mark.parametrize("text", ["No 4417", "Ana Example"])
def test_an_unread_word_leaves_open_what_is_not_printed(text: str) -> None:
    found = read((*SHOP, *rows(), *END, (), (), ((0.3, text),)))

    assert confirmed(found, "description") == {True}
    assert found.invoice_number.status == found.customer.status == "needs_review"


def test_a_line_of_the_other_receipt_proves_neither() -> None:
    page = SHOP + rows() + END
    words = printed(page + ((),) * 3 + page)
    first, second = reply().invoices[0], reply().invoices[0]
    stolen = first.model_copy(update={"lines": (*first.lines, second.lines[0])})
    robbed = second.model_copy(update={"lines": second.lines[1:]})

    found = read_page(PageReply(invoices=(stolen, robbed)), words, 1)

    for one in found:
        assert confirmed(one.invoice, "description") == {False}
        assert one.invoice.customer.status == "needs_review"


def test_a_value_with_a_fault_is_asked_about_alone() -> None:
    wrong = (("Flat white", "9", None, "13.50"), *SOLD[1:])
    found = read(SHOP + rows() + END, wrong)

    # `9` isn't printed anywhere, so it was dropped with a failed check.
    assert not asked_together(lines(found)[0].quantity)
    assert asked_together(lines(found)[1].quantity)
    assert not asked_together(replace_reason(lines(found)[1].unit_price))


def replace_reason(value: Any) -> Any:
    return value.model_copy(update={"reason": "unreadable"})
