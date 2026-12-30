"""Whether the page shows exactly this supplier's name, so that one answer can settle the same name
on several invoices of a file.

A name is found on a page whatever its case and the marks around it, which is right for finding it
and too loose here. So this compares it with the page's own words, letter by letter. Only white
space doesn't count: where a line ends is the page's layout, and no part of the name.
"""

import re
from collections.abc import Sequence
from typing import Any

from app.checks import labels
from app.checks.evidence import INVOICE, WORD_GAP, Evidence, gap
from app.extraction import values
from app.extraction.places import overlap
from app.schema.result import Box, Check, Invoice, PagePlace, PrintedValue

NAME, PLACE = "as_printed", "layout"
# What a page calls itself. It is printed as large as a name, and is none.
TITLE = re.compile(
    r"\b(?:invoice|receipt|statement|quotation|estimate|welcome|credit note|pro ?forma|reprint|"
    r"duplicate|order confirmation|"
    r"delivery note|guest check|(?:customer|merchant) copy|"
    r"cash (?:sale|bill|memo)|bill of supply|sales order)\b",
    re.IGNORECASE,
)
# `Project Statement` or `Invoice #7` is only a title. `Acme Invoice` has a name too.
ONLY_TITLE = re.compile(
    r"(?:(?:tax|vat|sales|commercial|proforma|original|final|monthly|account|billing|project) )?"
    r"(?:invoice|receipt|statement|quotation)(?: (?:no\.? |# ?)?\S*\d\S*)?"
    r"|welcome(?: to)?|\W*(?:reprint|duplicate)\W*|(?:customer|merchant) copy"
    r"|page \d+(?: ?(?:of|/) ?\d+)?",
    re.IGNORECASE,
)
# The start of a line that names the supplier, with or without a mark behind the label.
NAMED = re.compile(
    r"\b(?:sold|shipped|supplied|provided|invoiced|fulfilled|issued|billed)(?: [\w&/]+){0,3} by\b"
    r"|\b(?:seller|vendor|merchant|supplier)\b(?! (?:copy|id|no|number|code)\b| ?#)"
    r"|\b(?:remit|pay|payable) to\b|\bpayee\b|\bon behalf of\b|\b(?:bill|invoice) from\b",
    re.IGNORECASE,
)
CONTACT = re.compile(r"\b(?:address|location|tel|phone|fax|e?-?mail|web(?:site)?)\b", re.IGNORECASE)
# An address, a phone number or a tax number can stand below a logo, which is a picture. Few names
# have digits, and those are asked about.
NO_NAME = re.compile(r"\d|@|https?:|\w\.[a-z]{2,}", re.IGNORECASE)
# Two lines of one name are printed in the same size. Boxes of words are a little less exact.
SAME_SIZE = 0.8


def check(page: Evidence, printed: str, box: Box) -> Check:
    """Whether what was read here is the whole name, exactly as the page shows it."""
    shown = _shown(page, box)
    if shown != values.words(printed):
        return _not_checked(f"The page shows {_quote(shown)}" if shown else "Nothing stands here")
    if other := _other_line(page, box):
        return _not_checked(f"The name may go on in the line {_quote(other)}")
    return Check(name=NAME, result="pass", confirms=False, detail=None)


def by_place(page: Evidence, invoice: Invoice) -> Invoice:
    """A supplier without a label, when nothing else on the page can be the supplier's name.

    It is the first name on the page, above every line and sum. And either the page says who the
    customer is, and that is somebody else, or it is a receipt, which names no customer."""
    supplier = invoice.supplier
    box = getattr(getattr(supplier, "place", None), "box", None)
    # The whole page, because a label can stand outside of what was read for this invoice.
    page = Evidence(page.places)
    if any("supplier" in labels.meanings(one.text) for one in page.known) or any(
        _names_another(text, supplier) for text in page.phrases()
    ):
        # The first name can be a marketplace or a brand.
        return invoice
    if not box or not asked_once(supplier) or not _has_other_customer(invoice):
        return invoice
    printed = supplier.printed or ""
    is_label = INVOICE.search(printed) or any(overlap(one.box, box) for one in page.known)
    if (
        TITLE.search(printed)
        or NO_NAME.search(printed)
        or is_label
        or page.is_apart(page.places.within(box))
    ):
        # Two rows may be two names.
        return invoice
    customer = _box(invoice.customer)
    if customer and customer.bottom <= box.top:
        # Below the customer's name comes the rest of the address.
        return invoice
    lines = invoice.line_items if isinstance(invoice.line_items, tuple) else ()
    amounts: list[Any] = [invoice.subtotal, invoice.tax, invoice.total]
    amounts += [value for line in lines for value in (line.description, line.amount)]
    if any(place.top < box.bottom for value in amounts if (place := _box(value))):
        return invoice
    if _other_name(page, invoice, box):
        return invoice
    note = Check(name=PLACE, result="pass", confirms=True, detail="It is the first name here")
    named = supplier.model_copy(update={"checks": (*supplier.checks, note)})
    return invoice.model_copy(update={"supplier": named})


def after_joining(invoice: Invoice, texts: Sequence[str]) -> Invoice:
    """Take back what one page proved when the others don't agree with it."""
    is_named = any(_names_another(text, invoice.supplier) for text in texts)
    if is_certain(invoice.supplier) and _has_other_customer(invoice) and not is_named:
        return invoice
    checks = getattr(invoice.supplier, "checks", ())
    kept = tuple(one for one in checks if one.name != PLACE)
    return invoice.model_copy(
        update={"supplier": invoice.supplier.model_copy(update={"checks": kept})}
    )


def _names_another(text: str, supplier: Any) -> bool:
    """Whether this says who sold it or is paid, and that isn't this supplier."""
    name = _letters(getattr(supplier, "value", ""))
    return any(not _letters(text[one.end() :]).startswith(name) for one in NAMED.finditer(text))


def _letters(text: Any) -> str:
    return "".join(filter(str.isalnum, str(text or "").casefold()))


def _has_other_customer(invoice: Invoice) -> bool:
    """Whether it is certain that the customer is somebody else, or that none is printed."""
    names = [_letters(getattr(one, "value", "")) for one in (invoice.supplier, invoice.customer)]
    # `Example Clinic` and `Example Clinic Ltd` are one.
    is_same = bool(names[1]) and (names[0] in names[1] or names[1] in names[0])
    return invoice.customer.status == "confirmed" and not is_same


def _other_name(page: Evidence, invoice: Invoice, box: Box) -> bool:
    """Whether words that nothing explains stand above this one or in its row, such as the name
    above an address."""
    read = [
        place
        for name in ("supplier", "customer", "invoice_number", "invoice_date")
        if (place := _box(getattr(invoice, name)))
    ]
    known = [word for one in read for word in page.places.within(one)]
    return any(
        sum(map(str.isalpha, word.text)) > 1
        and page.places.drop(box, word.box) <= (box.bottom - box.top) / 2
        and not any(word is one for one in known)
        and not _is_explained(page, word.box, box)
        for word in page.places.words
    )


def _is_explained(page: Evidence, box: Box, name: Box) -> bool:
    """Whether these words are a title, a date, or have a label directly before them. A label
    further away in the row says nothing about them, and neither does `Invoice` before a name."""
    phrase = page.phrase(box)
    if CONTACT.search(phrase.text) and box.bottom <= name.top:
        # Below an address or a phone number comes more of it, and no name.
        return False
    if (
        ONLY_TITLE.fullmatch(phrase.text)
        or labels.is_known(phrase.text)
        or values.is_day(phrase.text)
    ):
        return True
    return any(
        label.box.left <= box.left
        and overlap(label.box, phrase.box)
        and not ONLY_TITLE.fullmatch(label.text.rstrip(": "))
        for label in page.known
    )


def _box(value: Any) -> Box | None:
    place = getattr(value, "place", None)
    return place.box if isinstance(place, PagePlace) else None


def repeats(page: Evidence, printed: str, box: Box) -> bool:
    """Whether a further page of an invoice shows exactly this name too. `Acme Ltd, continued` is
    the only addition that is known to be none of the name."""
    name, shown = values.words(printed), _shown(page, box)
    more = shown.removeprefix(name).lstrip(" ,;-(").casefold()
    return (
        shown.startswith(name)
        and (shown == name or more.startswith("continued"))
        and not _other_line(page, box)
    )


def _shown(page: Evidence, box: Box) -> str:
    """The words here, and those that stand so close that they may belong to the name."""
    here = page.places.within(box)
    # `Acme Ltd` in the row `Acme Ltd Holdings` is only a part of a name. A label isn't.
    words = [
        word
        for word in page.places.words
        if any(word is one for one in here)
        or (
            not word.text.endswith(":") and any(_is_beside(page, one.box, word.box) for one in here)
        )
    ]
    return values.words(" ".join(word.text for word in words))


def _other_line(page: Evidence, box: Box) -> str | None:
    """A line right below or above in about the same size, which may be the rest of the name.

    No list of words says what a name can end with, in any language. An address or a phone number
    has digits, or an e-mail address its sign. Any other line there is a doubt."""
    here = page.places.within(box)
    height = max((word.box.bottom - word.box.top for word in here), default=0.0)
    for text, line in page.lines_beside(box, WORD_GAP * height):
        size = line.bottom - line.top
        # `Date` or `Cashier: Ana` below a name begins with a label of its own.
        is_name = (
            not (ONLY_TITLE.fullmatch(text) or NO_NAME.search(text))
            and not any(letter.isdigit() or letter == "@" for letter in text)
            and not (
                labels.meanings(text) & {"invoice_number", "invoice_date"}
                or labels.is_known(text.partition(":")[0] if ":" in text else "")
            )
        )
        if is_name and min(size, height) >= SAME_SIZE * max(size, height):
            return text
    return None


def _is_beside(page: Evidence, one: Box, other: Box) -> bool:
    return page.places.same_row(one, other) and gap(one, other) <= WORD_GAP * (one.bottom - one.top)


def on_every_page(best: PrintedValue[Any], is_repeated: bool) -> Any:
    """The supplier of an invoice over several pages, as its first page prints it. A page that
    shows the name in another way, such as in capitals, is no doubt about it, but then it isn't one
    exact name either."""
    if is_repeated:
        return best
    note = _not_checked("Its pages don't all show this name in the same way")
    return best.model_copy(
        update={"checks": tuple(note if one.name == NAME else one for one in best.checks)}
    )


def is_certain(value: Any) -> bool:
    """Whether this name was read from the page exactly as it is printed, and nothing is wrong."""
    place = getattr(value, "place", None)
    return (
        isinstance(value, PrintedValue)
        and isinstance(place, PagePlace)
        and place.box is not None
        and _is_exact(value)
        and all(one.result != "fail" for one in value.checks)
    )


def asked_once(value: Any) -> bool:
    """Whether this supplier is only open because nothing confirms it. Those with the same name are
    one question in a file. The same rule is in `progress.to_review` and the website's
    questions.ts."""
    return value.status == "needs_review" and is_certain(value)


def _is_exact(value: PrintedValue[Any]) -> bool:
    return any(one.name == NAME and one.result == "pass" for one in value.checks)


def _not_checked(detail: str) -> Check:
    return Check(name=NAME, result="not_checked", confirms=False, detail=detail)


def _quote(text: str) -> str:
    return f'"{text if len(text) <= 60 else f"{text[:59]}…"}"'
