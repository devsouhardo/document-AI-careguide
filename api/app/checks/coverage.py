"""Accounts for every page and every row, so that nothing disappears without a word.

It counts rows that show an amount. What such a row means isn't decided here: one that no value
we returned stands on, and no label explains, is flagged for a person.
"""

import re
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.checks import labels
from app.checks.evidence import Evidence, is_number
from app.extraction.places import Places, around
from app.files.page import Word
from app.schema.result import (
    HEADER,
    LINE,
    Box,
    Check,
    DocumentResult,
    Invoice,
    PagePlace,
)

type State = Literal["used", "irrelevant", "flagged", "failed"]
NAME = "every_row_used"
ONE_OWNER = ("invoice_number", "invoice_date", "subtotal", "tax", "total")
# `1,250.00`, `€12,50` and `25.000`, but not `8%`, `14.03.2026` or an item number.
MONEY = re.compile(
    r"[^\w\s]{0,2}[A-Za-z]{0,3}[^\w\s%]{0,2}\d[\d.,']*(?:[.,]\d{2}|[.,]\d{3})[^\w%]?[A-Z]{0,3}"
)
# A sum brought along from another page, and the page's own number.
EXPLAINED = re.compile(
    r"\b(?:carried|brought)\s+(?:forward|over)\b|\b[cb]/f(?:wd)?\b"
    r"|\b(?:page|pg\.?)\s*\d+\s*(?:(?:of|/)\s*\d+)?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Outcome:
    """How one page ended."""

    page: int
    state: State
    detail: str | None = None


# --- Rows --------------------------------------------------------------------------------------


def rows(places: Places, invoices: Sequence[Invoice], page: int) -> list[Check]:
    """One check for each invoice on the page. A row nobody used counts against the invoice it
    stands in, or below."""
    if not invoices:
        return []
    boxes = [list(_boxes(invoice, page)) for invoice in invoices]
    left: list[list[str]] = [[] for _ in invoices]
    for row in _unused(
        Evidence(places), [box for some in boxes for box in some], _lines_of(invoices, page)
    ):
        shown = around([word.box for word in row])
        above = [
            index for index, some in enumerate(boxes)
            if some and min(box.top for box in some) <= shown.bottom
        ]  # fmt: skip
        target = max(above, key=lambda one: min(b.top for b in boxes[one])) if above else 0
        left[target].append(_text(row))
    return [_checked(texts, page, bool(places.words)) for texts in left]


def apart(invoices: Sequence[Invoice]) -> list[Invoice]:
    """One printed date, number or sum can't belong to two invoices on a page. Which of them it
    is, a person must say."""
    taken = Counter(
        (name, value.place.box)
        for invoice in invoices
        for name in ONE_OWNER
        if (value := getattr(invoice, name)).kind == "printed" and value.place.box
    )
    note = Check(
        name="position",
        result="fail",
        confirms=False,
        detail="Another invoice on this page has the very same one",
    )
    checked = []
    for invoice in invoices:
        double = {
            name: value.model_copy(update={"checks": (*value.checks, note)})
            for name in ONE_OWNER
            if (value := getattr(invoice, name)).kind == "printed"
            and value.place.box
            and taken[name, value.place.box] > 1
        }
        checked.append(invoice.model_copy(update=double))
    return checked


def _checked(texts: Sequence[str], page: int, readable: bool) -> Check:
    if not readable:
        return Check(
            name=NAME, result="not_checked", confirms=False, detail=f"Page {page} has no text"
        )
    if not texts:
        return Check(name=NAME, result="pass", confirms=False, detail=None)
    more = f", and {len(texts) - 1} more like it" if len(texts) > 1 else ""
    return Check(
        name=NAME,
        result="fail",
        confirms=False,
        detail=f'Page {page} has a row that isn\'t in the lines: "{texts[0]}"{more}',
    )


def _unused(page: Evidence, used: Sequence[Box], lines: Sequence[Box]) -> Iterator[list[Word]]:
    """Rows with an amount that nothing explains, between the headings and the sums."""
    column = around(lines) if lines else None
    seen: set[int] = set()
    for word in page.places.words:
        if id(word) in seen or not _is_amount(word, column):
            continue
        row = sorted(page.row(word.box), key=lambda one: one.box.left)
        seen |= {id(one) for one in row}
        if any(page.places.same_row(word.box, box) for box in used):
            continue
        if EXPLAINED.search(_text(row)) or _is_tax_rate(row):
            continue
        if _is_line(page, row) or not (_is_labelled(page, word) or _after_sums(page, word, lines)):
            yield row


def _is_amount(word: Word, column: Box | None) -> bool:
    if MONEY.fullmatch(word.text):
        return True
    # A whole number is an amount when it stands in the column of the amounts.
    return bool(
        column
        and is_number(word.text)
        and "%" not in word.text
        and word.box.left < column.right
        and column.left < word.box.right
        # The first line can be missing too, so begin a little above the ones we have.
        and word.box.top >= column.top - 4 * (word.box.bottom - word.box.top)
    )


def _is_line(page: Evidence, row: Sequence[Word]) -> bool:
    """Numbers in two columns of the lines. `Delivery` can be a line as well as a charge."""
    fields = set()
    for word in row:
        heading = page.heading(word.box) if is_number(word.text) else None
        fields |= labels.meanings(heading.text) & set(LINE) if heading else set()
    return bool(fields & {"quantity", "unit_price"}) and "amount" in fields


def _is_tax_rate(row: Sequence[Word]) -> bool:
    """A row of a table by tax rate, `19% 198.00 EUR 37.62 EUR`. It names nothing that was sold."""
    plain = [re.sub(r"[A-Z]{3}|[^\w%]", "", word.text) for word in row]
    return any("%" in text for text in plain) and not any(
        letter.isalpha() for text in plain for letter in text
    )


def _is_labelled(page: Evidence, word: Word) -> bool:
    return any(page.places.same_row(word.box, one.box) for one in page.known)


def _after_sums(page: Evidence, word: Word, lines: Sequence[Box]) -> bool:
    """Below the sums there are bank details and notes, unless more lines follow."""
    sums = [
        one for one in page.known
        if labels.meanings(one.text) & {"subtotal", "total"}
        and not page.is_heading(one) and page.places.drop(one.box, word.box) > 0
    ]  # fmt: skip
    return any(all(page.places.drop(one.box, line) <= 0 for line in lines) for one in sums)


# --- Pages -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SeenPage:
    """What is known about a page that was read."""

    # Empty when the page has no text, or got no answer from the AI.
    words: Sequence[Word]
    is_scan: bool
    has_text: bool


def pages(
    count: int,
    seen: Mapping[int, SeenPage],
    failed: Mapping[int, str],
    result: DocumentResult,
) -> list[Outcome]:
    """One outcome for each page of the file. There is no page without one."""
    return [_outcome(number, seen.get(number), failed, result) for number in range(1, count + 1)]


def _outcome(
    number: int, page: SeenPage | None, failed: Mapping[int, str], result: DocumentResult
) -> Outcome:
    if number in failed:
        return Outcome(number, "failed", failed[number])
    if page is None:
        return Outcome(number, "failed", "This page was not read")
    if page.has_text and not page.words:
        return Outcome(number, "failed", "The AI gave no answer for this page")
    if not page.words:
        if page.is_scan:
            return Outcome(number, "flagged", "Nothing could be read here. It may be a blank page")
        return Outcome(number, "irrelevant", "This page is empty")
    mine = [invoice for invoice in result.invoices if number in invoice.pages]
    if not mine:
        looks = Evidence(Places(page.words))
        amounts = any(MONEY.fullmatch(word.text) for word in page.words)
        if amounts and any(labels.meanings(one.text) & set(labels.SUMS) for one in looks.known):
            return Outcome(number, "flagged", "This page has a total, but no invoice was found")
        if _has_amounts_in_a_column(page.words):
            return Outcome(number, "flagged", "This page has amounts, but no invoice was found")
        return Outcome(number, "irrelevant", "This page has no invoice")
    wrong = next(
        (
            check.detail for invoice in mine for check in invoice.checks
            if check.result == "fail" and f"page {number}" in (check.detail or "").lower()
        ),
        None,
    )  # fmt: skip
    return Outcome(number, "flagged", wrong) if wrong else Outcome(number, "used")


def _has_amounts_in_a_column(words: Sequence[Word]) -> bool:
    """The middle of a long invoice can be rows alone, without a heading or a total."""
    amounts = [word.box for word in words if MONEY.fullmatch(word.text)]
    return any(
        one.left < other.right and other.left < one.right and one.bottom <= other.top
        for one in amounts
        for other in amounts
    )


def beside_failed(result: DocumentResult, failed: Collection[int]) -> DocumentResult:
    """A page that couldn't be read may go on with the invoice before it."""
    invoices = []
    for invoice in result.invoices:
        after = max(invoice.pages, default=0) + 1
        if after in failed and invoice.total.kind != "printed":
            check = Check(
                name="next_page",
                result="fail",
                confirms=False,
                detail=f"Page {after} couldn't be read, and may belong to this invoice",
            )
            invoice = invoice.model_copy(update={"checks": (*invoice.checks, check)})
        invoices.append(invoice)
    return result.model_copy(update={"invoices": tuple(invoices)})


# --- Small parts -------------------------------------------------------------------------------


def _boxes(invoice: Invoice, page: int) -> Iterator[Box]:
    # A currency stands beside many amounts, and explains none of them.
    values: list[Any] = [getattr(invoice, name) for name in HEADER if name != "currency"]
    if isinstance(invoice.line_items, tuple):
        values += [getattr(line, name) for line in invoice.line_items for name in LINE]
    for value in values:
        place = getattr(value, "place", None)
        if isinstance(place, PagePlace) and place.page == page and place.box:
            yield place.box


def _lines_of(invoices: Sequence[Invoice], page: int) -> list[Box]:
    """Where the amounts of the lines stand."""
    places = [
        getattr(line.amount, "place", None)
        for invoice in invoices
        if isinstance(invoice.line_items, tuple)
        for line in invoice.line_items
    ]
    return [
        place.box
        for place in places
        if isinstance(place, PagePlace) and place.page == page and place.box
    ]


def _text(row: Sequence[Word]) -> str:
    text = " ".join(word.text for word in row)
    return text if len(text) <= 60 else f"{text[:59]}…"
