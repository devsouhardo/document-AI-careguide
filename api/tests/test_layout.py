"""What the layout of a receipt proves about lines without column headings, and what it can't."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.checks.layout import NAME, asked_together
from app.corrections.decide import with_value
from app.extraction.grouping import Part, group
from app.extraction.interpret import read_page
from app.extraction.reply import Columns, PageReply
from app.schema.result import LINE, Decision, Invoice, LineItem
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
    # A receipt often has none of these, and its first line is the shop.
    assert found.invoice_number.status == found.customer.status == "confirmed"
    assert found.supplier.status == "confirmed"
    # Which dollar it is, a person must still say.
    assert found.currency.status == "needs_review"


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
        (
            (*rows(SOLD[:1]), ((0.35, "oat milk"),), *rows(SOLD[1:])),
            '"oat milk" may belong to a line',
        ),
        ((*rows(), ((0.35, "to go"),)), '"to go" may belong to a line'),
        ((((0.35, "Large"),), *rows()), '"Large" may belong to a line'),
    ],
)
def test_something_left_over_proves_nothing(page: Page, why: str) -> None:
    found = read(SHOP + page + END)

    for field in ("description", "quantity", "unit_price"):
        assert confirmed(found, field) == {False}, field
    result, detail = layout(lines(found)[0].unit_price)
    assert result == "not_checked"
    assert why in (detail or "")


def test_lines_that_do_not_make_the_total_are_not_proven() -> None:
    page = (*SHOP, *rows(), (), ((0.3, "TOTAL"), (0.7, "29.50")))
    found = read(page, total="29.50")

    assert confirmed(found, "description") == confirmed(found, "unit_price") == {False}


@pytest.mark.parametrize(
    "name",
    ["7 Up", "Leaflets, 500", "Delivery", "VISA", "Coffee 2@4.50", "2pcs Coffee", "Coffee 4.50ea"],
)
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


def test_a_name_copied_from_two_rows_is_asked_about() -> None:
    page = (SHOP[0], ((0.3, "Ana Example"),), *SHOP[1:], *rows(), *END)
    assert read(page, supplier="Corner Cafe Ana Example").supplier.status == "needs_review"


def one_line(*between: Row, name: str = "Coffee", before: tuple[Row, ...] = ()) -> Page:
    line = ((0.35, name), (0.7, "3.00"))
    return (*SHOP, *before, line, *between, ((0.3, "TOTAL"), (0.7, "3.00")))


@pytest.mark.parametrize(
    "page",
    [
        one_line((), (), ((0.35, "oat milk"),), ()),
        one_line((), before=(((0.35, "Large"),), (), ())),
        # As far as it may be, nothing says that it isn't part of the line.
        (*SHOP, *rows(), (), (), ((0.35, "oat milk"),), *END),
    ],
)
def test_words_on_the_way_to_the_sum_leave_the_lines_open(page: Page) -> None:
    if page[-1] == END[-1]:
        found = read(page)
    else:
        found = read(page, (("Coffee", None, None, "3.00"),), total="3.00", currency=None)
    assert confirmed(found, "description") == {False}


def test_a_line_alone_is_proven_when_the_sum_comes_next() -> None:
    sold = (("Coffee", None, None, "3.00"),)
    assert confirmed(read(one_line((), ()), sold, total="3.00", currency=None), "description") == {
        True
    }


def test_two_names_far_apart_on_one_row_are_asked_about() -> None:
    page = (((0.3, "Corner Cafe"), (0.7, "Ana Example")), *SHOP[1:], *rows(), *END)
    assert read(page, supplier="Corner Cafe Ana Example").supplier.status == "needs_review"


def test_two_texts_far_apart_are_not_one_description() -> None:
    page = (*SHOP, ((0.3, "Coffee"), (0.5, "Takeaway"), (0.7, "3.00")), one_line()[-1])
    sold = (("Coffee Takeaway", None, None, "3.00"),)
    assert confirmed(read(page, sold, total="3.00", currency=None), "description") == {False}


@pytest.mark.parametrize(
    ("line", "proven"),
    [
        (((0.3, "CAD drawing"), (0.7, "3.00")), False),
        # Beside a quantity it isn't beside an amount.
        (((0.3, "3 CAD drawing"), (0.7, "3.00")), False),
        (((0.3, "drawing"), (0.67, "CAD 3.00")), True),
    ],
)
def test_a_currency_counts_as_a_sign_only_beside_an_amount(line: Row, proven: bool) -> None:
    page = (*SHOP, line, (), ((0.3, "TOTAL"), (0.67, "CAD 3.00")))
    count = "3" if line[0][1].startswith("3") else None
    sold = (("drawing", count, None, "3.00"),)
    found = read(page, sold, total="3.00", currency="CAD")

    assert confirmed(found, "description") == {proven}


def test_sizes_of_a_pack_are_not_quantities() -> None:
    sold = (("Olive oil", "250", None, "4.50"), ("Olive oil", "500", None, "9.00"))
    page = (*SHOP, *rows(sold), (), ((0.3, "TOTAL"), (0.7, "13.50")))
    found = read(page, sold, total="13.50", currency=None)

    assert confirmed(found, "description") == {True}
    assert confirmed(found, "quantity") == {False}


def test_a_customer_of_the_other_receipt_leaves_this_one_open() -> None:
    """It could be this one's. When a person then moves it, nothing here would change."""
    sold = (("Green salad", None, None, "9.00"), ("Lentil soup", None, None, "6.00"))
    other: Page = (
        ((0.3, "Dune Deli"),),
        ((0.3, "Date"), (0.4, "2 May 2026")),
        (),
        *rows(sold),
        (),
        ((0.3, "TOTAL"), (0.65, "$"), (0.7, "15.00")),
    )
    named = {"supplier": "Dune Deli", "invoice_date": "2 May 2026", "total": "15.00"}

    def second(*between: Row, customer: str | None) -> Invoice:
        words = printed((*SHOP, *rows(), *END, (), (), *between, *other))
        both = (reply(customer=customer).invoices[0], reply(sold, **named).invoices[0])
        return read_page(PageReply(invoices=both), words, 1)[1].invoice

    assert second(customer=None).customer.status == "confirmed"
    found = second(((0.3, "Ana Example"),), customer="Ana Example")
    assert confirmed(found, "description") == {True}
    assert found.customer.status == "needs_review"


# --- After a person changed something -----------------------------------------------------------


def change(invoice: Invoice, line: int | None, field: str, text: str | None) -> Invoice:
    decision = Decision(id=uuid4(), before=None, by="ana", at=datetime.now(UTC))
    return with_value(invoice, line, field, text, decision)


@pytest.mark.parametrize(
    ("line", "field", "text"),
    [
        (0, "amount", "13.60"),
        (0, "description", "Flat white, large"),
        (0, "quantity", "4"),
        (0, "unit_price", "4.50"),
        (None, "total", "28.60"),
        (None, "tax", "1.00"),
    ],
)
def test_a_change_takes_back_what_rested_on_it(line: int | None, field: str, text: str) -> None:
    found = change(read(), line, field, text)

    assert getattr(lines(found)[0] if line == 0 else found, field).status == "confirmed"
    for name in ("description", "quantity", "unit_price"):
        value = getattr(lines(found)[1], name)
        assert value.status == "needs_review", name
        assert layout(value)[0] == "not_checked"


def test_accepting_a_value_takes_nothing_back() -> None:
    found = change(read(), 0, "amount", "13.50")
    assert confirmed(found, "description") == {True}
    assert found.customer.status == "confirmed"


def test_naming_a_customer_takes_back_the_shop_and_nothing_else() -> None:
    found = change(read(), None, "customer", "Corner Cafe")
    assert confirmed(found, "description") == {True}
    assert found.supplier.status == "needs_review"


def test_naming_the_currency_takes_nothing_back() -> None:
    found = change(read(), None, "currency", "USD")
    assert confirmed(found, "description") == {True}
    assert found.customer.status == "confirmed"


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


def test_two_readings_of_a_scan_prove_its_lines_too() -> None:
    """The AI said that no price is printed. OCR sees one, so somebody must look."""
    price = SHOP + rows((*SOLD[:2], ("Flat white", "1", "4.40", "4.50"))) + END
    right, found = read(scan=True), read(price, scan=True)
    for field in ("description", "quantity", "unit_price"):
        assert confirmed(right, field) == {True}, field
        assert confirmed(found, field) == {False}, field
        assert all(asked_together(getattr(line, field)) for line in lines(found))


@pytest.mark.parametrize(
    ("text", "number", "customer"),
    [
        ("No 4417", "needs_review", "confirmed"),
        ("4417-02", "needs_review", "confirmed"),
        # The label belongs to something else in the row.
        ("Date 30 Mar 2026 #87", "needs_review", "confirmed"),
        ("Rec:98421", "needs_review", "confirmed"),
        ("Customer: Ana Example", "confirmed", "needs_review"),
        ("Patient: Ana Example", "confirmed", "needs_review"),
        ("Received from Ana Example", "confirmed", "needs_review"),
        ("Patient: | Ana Example", "confirmed", "needs_review"),
        ("Patient: / Ana Example", "confirmed", "needs_review"),
        ("Shipping address / Ana Example", "confirmed", "needs_review"),
        ("Slip no: | A87", "needs_review", "confirmed"),
        ("Check / 42", "needs_review", "confirmed"),
        ("RECEIPT / 30 Mar 2026", "confirmed", "confirmed"),
        ("Cashier: Ana Example", "confirmed", "confirmed"),
        ("Table no. 5", "confirmed", "confirmed"),
        # Two lines that don't belong together.
        ("Date 30 Mar 2026 / Cashier: Ana Example", "confirmed", "confirmed"),
        ("Become a member / Visit our website", "confirmed", "confirmed"),
        ("Keep your receipt / 3 items sold", "confirmed", "confirmed"),
        ("Store: Main Street", "confirmed", "confirmed"),
        ("RECEIPT", "confirmed", "confirmed"),
        # Neither is a number of the receipt.
        ("Tel: 555 014 4417", "confirmed", "confirmed"),
        ("Cash 1,100.00", "confirmed", "confirmed"),
        # It calls itself an invoice, and those have both.
        ("Tax invoice", "needs_review", "needs_review"),
    ],
)
def test_what_a_receipt_does_not_print_is_asked_about_only_when_something_looks_like_it(
    text: str, number: str, customer: str
) -> None:
    """`|` stands for a value further to the right, and `/` for one below."""
    last = [tuple(zip((0.3, 0.6), row.split(" | "), strict=False)) for row in text.split(" / ")]
    found = read((*SHOP, *rows(), *END, (), (), *last))

    assert confirmed(found, "description") == {True}
    assert (found.invoice_number.status, found.customer.status) == (number, customer)


def test_a_currency_that_is_nowhere_on_the_page_is_not_asked_about() -> None:
    plain = (*SHOP, *rows(), (), ((0.3, "TOTAL"), (0.7, "28.50")))
    assert read(plain, currency=None).currency.status == "confirmed"
    assert read(currency=None).currency.status == "needs_review"
    for label, sign in (
        ("TOTAL", "₱"),
        ("TOTAL", "zł"),
        ("Total(USD)", ""),
        ("TOTAL", "IQD"),
        ("TOTAL (KSh)", ""),
        ("TOTAL (K.Sh.)", ""),
        ("Subtotal (KSh)", ""),
        ("TOTAL", "R"),
    ):
        other = (*plain[:-1], ((0.3, label), (0.65, sign), (0.7, "28.50")))
        assert read(other, currency=None).currency.status == "needs_review", (label, sign)
    for text in (
        "All prices in Bds",
        "Rupees twenty eight only",
        "Amount TZS",
        "CASH KSh 30.00",
        "Cash Bds 100",
    ):
        found = read((*plain, ((0.3, text),)), currency=None)
        assert found.currency.status == "needs_review", text
    for text in ("Prices may vary", "Cash tendered 30.00", "VISA 28.50", "Total due 28.50"):
        found = read((*plain, ((0.3, text),)), currency=None)
        assert found.currency.status == "confirmed", text


def test_a_scan_with_a_value_that_ocr_did_not_find_proves_nothing() -> None:
    sold = (("Flat white", "1", None, "4.50"),)
    page = (*SHOP, *rows([("Flat white", None, None, "4.50")]), (), ((0.3, "TOTAL"), (0.7, "4.50")))
    found = read(page, sold, scan=True, total="4.50", currency=None)
    assert confirmed(found, "description") == confirmed(found, "quantity") == {False}


def test_a_line_that_was_taken_for_the_customer_leaves_the_lines_open() -> None:
    page = one_line(((0.35, "oat milk"),))
    sold = (("Coffee", None, None, "3.00"),)
    found = read(page, sold, total="3.00", currency=None, customer="oat milk")
    assert confirmed(found, "description") == {False}


@pytest.mark.parametrize(
    ("line", "count", "price"),
    [
        # `5` is the price here, or two whole numbers can be either way round.
        (((0.3, "Flat white"), (0.5, "5"), (0.7, "10.00")), "5", None),
        (((0.3, "Flat white"), (0.5, "1"), (0.6, "10"), (0.7, "10.00")), "1", "10"),
    ],
)
def test_a_whole_number_after_the_name_can_be_a_price(
    line: Row, count: str, price: str | None
) -> None:
    page = (*SHOP, line, (), ((0.3, "TOTAL"), (0.7, "10.00")))
    found = read(page, (("Flat white", count, price, "10.00"),), total="10.00", currency=None)
    assert confirmed(found, "quantity") == {False}
    assert price or confirmed(found, "unit_price") == {False}


def test_the_number_of_one_receipt_can_stand_below_its_total() -> None:
    whole = reply(currency=None)
    other = reply((("Tea", None, None, "2.00"),), supplier="Other Shop", total="2.00")
    whole = whole.model_copy(update={"invoices": [*whole.invoices, *other.invoices]})
    page = (*SHOP, *rows(), *END, ((0.3, "Receipt #4417"),), (), ((0.3, "Other Shop"),))
    page = (*page, ((0.3, "Tea"), (0.7, "2.00")), ((0.3, "TOTAL"), (0.7, "2.00")))
    first, _ = read_page(whole, printed(page), 1)
    assert first.invoice.invoice_number.status == "needs_review"


def test_a_quantity_on_a_row_of_its_own_is_not_the_number_of_items() -> None:
    sold = [(name, None, None, amount) for name, _, _, amount in SOLD]
    page = (*SHOP, *rows(sold[:1]), ((0.35, "Qty 3"),), *rows(sold[1:]), *END)
    assert confirmed(read(page, sold), "quantity") == {False}


def test_a_receipt_without_decimals_prints_thousands() -> None:
    """`38.000` alone could be 38. Money that all ends in three digits can't."""
    sold = (("Lemon tea (L)", "1", None, "25.000"), ("Caramel 500ml", "1", None, "38.000"))
    page = (*SHOP, *rows(sold), ((0.3, "2 items"),), (), ((0.3, "TOTAL"), (0.7, "63.000")))
    found = read(page, sold, scan=True, total="63.000", currency=None)

    assert (getattr(found.total, "value", None), found.total.status) == (63000, "confirmed")
    # Two different items share the number 1, so it can't be the number of either.
    for field in ("description", "quantity", "unit_price"):
        assert confirmed(found, field) == {True}, field


def test_a_line_of_the_other_receipt_proves_neither() -> None:
    page = SHOP + rows() + END
    words = printed(page + ((),) * 3 + page)
    first, second = reply().invoices[0], reply().invoices[0]
    stolen = first.model_copy(update={"lines": (*first.lines, second.lines[0])})
    robbed = second.model_copy(update={"lines": second.lines[1:]})

    found = read_page(PageReply(invoices=(stolen, robbed)), words, 1)

    for one in found:
        assert confirmed(one.invoice, "description") == {False}


def test_a_value_with_a_fault_is_asked_about_alone() -> None:
    wrong = (("Flat white", "9", None, "13.50"), *SOLD[1:])
    found = read(SHOP + rows() + END, wrong)

    # `9` isn't printed anywhere, so it was dropped with a failed check.
    assert not asked_together(lines(found)[0].quantity)
    assert asked_together(lines(found)[1].quantity)
    assert not asked_together(replace_reason(lines(found)[1].unit_price))


def replace_reason(value: Any) -> Any:
    return value.model_copy(update={"reason": "unreadable"})


def test_a_currency_with_three_decimals_on_another_page_leaves_the_amounts_open() -> None:
    sold = (("Lemon tea", None, None, "3.250"), ("Shawarma", None, None, "2.500"))
    texts: tuple[tuple[str | None, Page], ...] = (
        ("K.D.", (*SHOP, ((0.3, "Currency"), (0.5, "K.D.")), ((0.3, "Page 1 of 2"),))),
        (None, (*rows(sold), (), ((0.3, "TOTAL"), (0.7, "5.750")), ((0.3, "Page 2 of 2"),))),
    )
    parts = []
    for number, (currency, page) in enumerate(texts, start=1):
        header = {"currency": currency, "total": None if currency else "5.750"}
        copy = reply(() if currency else sold, **header)
        (found,) = read_page(copy, printed(page), number)
        text = f"{currency or ''} Page {number} of 2"
        parts.append(Part(number, found.invoice, Columns.model_validate(NONE), text, found.extras))
    (whole,) = group(parts, {2: "join"})
    assert whole.total.status == "needs_review"
    # A person can also be the one who says it, and then says it was wrong.
    dinar = change(whole, None, "currency", "KWD")
    assert dinar.total.status == lines(dinar)[0].amount.status == "needs_review"
    assert change(dinar, None, "currency", "IDR").total.status == "confirmed"


def test_an_amount_with_a_sure_decimal_mark_is_no_doubt_in_dinars() -> None:
    sold = (("Tea", None, None, "0.500"), ("Shawarma", None, None, "3.250"))
    page = (*SHOP, *rows(sold), (), ((0.3, "TOTAL"), (0.6, "KWD"), (0.7, "3.750")))
    text = " ".join(word.text for word in printed(page))
    (found,) = read_page(reply(sold, currency="KWD", total="3.750"), printed(page), 1)
    (whole,) = group([Part(1, found.invoice, Columns.model_validate(NONE), text, found.extras)])
    assert whole.total.status == "confirmed"


def test_a_line_that_does_not_come_out_proves_no_other() -> None:
    sold = (("Coffee", "5", "1.00", "5.00"), ("Tea", "5", "3.00", "3.00"))
    page = (*SHOP, *rows(sold), (), ((0.3, "TOTAL"), (0.7, "8.00")))
    assert confirmed(read(page, sold, total="8.00", currency=None), "quantity") == {False}
