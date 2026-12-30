"""Checks a value against the label the page itself prints beside it.

A value that stands somewhere on the page proves little, so what is asked is whether it stands
where such a value belongs. The label is looked up by its position. What the AI says the label is
counts for nothing here.
"""

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from itertools import pairwise, takewhile
from typing import Any

from app.checks import labels, required
from app.checks.sums import Sum
from app.extraction import values
from app.extraction.places import EDGES, Places, around, overlap
from app.files.page import Word
from app.schema.result import Box, Check

# Distances, in heights of the text. Words of one label stand closer than this.
WORD_GAP = 1.2
# A label above its value is on the next line, or has one empty line between at most.
LINE_GAP = 2.5
LONGEST = 6
# Only for these does a missing label say that the value is missing too. A supplier, a customer
# or a number is often printed without one.
ALWAYS_LABELLED = ("subtotal", "tax")
# On a receipt, a missing one of these is normal and no question.
ONLY_ON_INVOICES = ("invoice_number", "customer")
CURRENCY = {
    "KR",
    "KČ",
    "FT",
    "RS",
    "TK",
    "TAKA",
    "EUR",
    "EURO",
    "EUROS",
    "USD",
    "DOLLAR",
    "DOLLARS",
}
CURRENCY |= {
    "GBP",
    "POUNDS",
    "TL",
    "FR",
    "SFR",
    "KSH",
    "KSHS",
    "TSH",
    "TSHS",
    "USH",
    "USHS",
    "BIRR",
    "CEDI",
    "CEDIS",
    "KWACHA",
    "PULA",
    "円",
    "元",
    "원",
}
# Such as in an amount in words, `Rupees one hundred only`.
CURRENCY |= {
    name + end
    for name in (
        "RUPEE PESO FRANC RINGGIT DIRHAM RIYAL NAIRA SHILLING BAHT YEN YUAN RUPIAH LIRA RAND"
    ).split()
    for end in ("", "S")
}
_SUM = r"(?i:\b(?:sub ?total|amount|amt|price|total|value|cost|rate|tax|vat|gst|balance|due)s?\b)"
# `TOTAL (KSh)` or `Amount TZS`.
HEADED = re.compile(
    rf"{_SUM}(?:\s*[(\[]\s*(?i:in )?([^\W\d](?:[^\W\d]|\.(?=[^\W\d])){{0,5}})\.?\s*[)\]]"
    r"|\s([A-Z]{3})\b)"
)
# `TOTAL R 28.50`, `CASH KSh 30.00` or `Paid 30.00 KSh`.
_PAID = r"(?i:\b(?:payable|cash|change|paid|payment|tendered|received|card|visa)\b)"
_AMOUNT = r"[-(]?\d[\d.,]*(?![\d:%/])"
PAID = re.compile(
    rf"(?:{_SUM}|{_PAID})(?:.*?(?<![^\W\d])([^\W\d]{{1,5}})[.)/]*\s*{_AMOUNT}"
    rf"|.*?{_AMOUNT}\s+\(?([^\W\d]{{1,5}})\b)"
)
QUALIFIER = re.compile(
    r"incl?|excl?|net|gross|each|unit|per|amt|for|all|and|the|of|off|at|by|to|is|was|in|on|tend|back|debit|sales?|given|today|food|from|with|items?|no|a|x+|pm|am",
    re.IGNORECASE,
)
# `All prices in KSh` names one, whether we know it or not.
IN_CURRENCY = re.compile(r"\b(?:prices?|amounts?|figures|totals?|values)\b.*\bin\b", re.IGNORECASE)
# Our labels are English. A page with one of these titles is no receipt either.
INVOICE = re.compile(
    r"\b(?:credit note|rechnung|facture|factura|fattura|fatura|faktura?|factuur)\b", re.IGNORECASE
)
# Not a rate or a date.
DECIMALS = re.compile(r"(?<![\d.,])\d[\d.,]*[.,]\d{2}(?![\d.,]*[\d%])")
# What must be paid in the end is never a part of the total.
LAST = re.compile(r"\b(?:grand|final|due|payable|pay|owed)\b")
# Not `x4.50`, which is a price for one.
GLUED = re.compile(
    r"(?!x)[^\W\d_]\d[\d.,]*[.,]\d{2}(?!\d)|\d[.,]\d{2}(?!(?:kg|g|ml|cl|l|oz|lb|cm|mm|m)\b)[^\W\d_]",
    re.IGNORECASE,
)
# `Slip no. 87`, `Receipt:87`, `Ticket A-12` or `#87`.
A_NUMBER = re.compile(
    r"(?:\b(?:no|nr|number|receipt|rcpt|slip|ticket|chk|trans|trn|folio|sale|tkt|docket|memo)\b\W*|#\s?)"
    r"[a-z]{0,3}[-/]?\d",
    re.IGNORECASE,
)
A_CUSTOMER = re.compile(
    r"(?!(?:cashier|server|merchant|store|shop|item|product|business|trading) name)"
    r"(?:.* )?(?:client|customer|guest|member|name|patient|student|tenant|passenger|payer|"
    r"(?:sold|billed|bill|ship(?:ped)?|deliver(?:ed)?) to|(?:shipping|delivery) address|"
    r"received (?:with thanks )?from|issued to|m/s|attn|attention|mrs?|ms|miss)\b(?: name)?\W+"
    r"(?!copy|service|care|support|no\b|id\b|count|signature|receipt|check|savings|since|satisfaction|loyalty)[^\W\d]",
    re.IGNORECASE,
)
# A label with nothing behind it, so its value stands further away.
ALONE = re.compile(
    r"(?:\w+ )?(?:customer|client|guest|member|patient|student|tenant|passenger|payer|name|"
    r"(?:received|issued|sold|billed|ship(?:ped)?|deliver(?:ed)?) (?:with thanks )?(?:from|to)|"
    r"(?:shipping|delivery) address|attn|attention|m/s|no|nr|number)\W*",
    re.IGNORECASE,
)
# These stand above other things too, so only one number right below counts, as in `Check` / `42`.
ABOVE = re.compile(r"(?:receipt|rcpt|check|chk|bill|ref|doc|slip|ticket)\W*", re.IGNORECASE)
# Any other label with a full name behind it could name the customer too.
A_LABEL = re.compile(
    r"((?:[^\W\d]+ ){0,2}[^\W\d]+) ?: ?(?:[A-ZÀ-Þ][\w.'-]* ){1,3}[A-ZÀ-Þ][\w.'-]*$"
)
# Times, sizes and dates that no invoice number looks like.
PLAIN = re.compile(
    r"\d{1,2}:\d{2}(?::\d{2})?(?:[ap]m)?|\d+(?:[.,]\d+)?(?:kg|g|ml|l|%)",
    re.IGNORECASE,
)
ONLY_LINES = {"description", "quantity", "unit_price"}

type Convert = Callable[[str], Any]


@dataclass(frozen=True)
class Label:
    text: str
    box: Box


@dataclass(frozen=True)
class Found:
    """The best place for a value, the label there, and what that says about the value."""

    box: Box | None
    label: str | None
    checks: tuple[Check, ...]


class Evidence:
    """The labels of one page, or of the part of it that one invoice takes up."""

    def __init__(self, places: Places, area: Box | None = None) -> None:
        self.places, self.area = places, area

    # --- Values with a label -------------------------------------------------------------------

    def header(
        self,
        field: str,
        printed: str,
        options: Sequence[Box],
        usual: Box | None,
        claimed: str | None,
        convert: Convert,
    ) -> Found:
        """Judge every place that shows the text. One with a fitting label is enough, because
        then the page does say so, wherever the AI looked."""
        if not options:
            return Found(None, claimed, ())
        if field == "currency":
            return self._currency(printed, options, usual, claimed)
        judged = [
            (box, *self._judge(field, box, claimed))
            for box in sorted(options, key=lambda box: box != usual)
        ]
        order = ("pass", "fail", "not_checked")
        box, label, check = min(judged, key=lambda one: order.index(one[2].result))
        checks = [self._position(printed, box), check]
        others = [one for one in self._values(field, convert) if one[1] != _try(convert, printed)]
        if others:
            ours = _try(convert, printed)
            apart = [one for one in others if not self._is_part(field, box, one, ours)]
            beside, _, shown = (apart or others)[0]
            # The sums can explain one that is a part of ours, see `sums`.
            name = "one_value" if apart else "smaller_value"
            checks.append(
                _fail(name, f"The page also shows {_short(shown)} beside {_quote(beside.text)}")
            )
        return Found(box, label or claimed, tuple(checks))

    def _is_part(self, field: str, box: Box, other: tuple[Label, Any, str], ours: Any) -> bool:
        """Whether another value can be a part of ours, as in a table by tax rate. A row of that
        table has several amounts. The total after a discount stands alone in its row, and the tax
        of one rate can too, but above the sum."""
        label, value, _ = other
        # Words there would say what the other amount is, such as a reward beside the last total.
        beside = [
            word
            for word in self.row(label.box)
            if word.box.left >= label.box.right - 0.002 and not is_sign(word.text)
        ]
        in_table = len(beside) > 1 and all(DECIMALS.search(word.text) for word in beside)
        is_above = field != "total" and self.places.drop(label.box, box) > 0
        if not _is_smaller(value, ours) or LAST.search(labels.tidy(label.text)):
            return False
        return in_table or is_above

    def absent(self, field: str, convert: Convert, elsewhere: bool = False) -> Check:
        """Whether the page agrees that a value isn't printed. `elsewhere` says that another
        invoice on the page has one, which could be this one's."""
        if found := self._values(field, convert):
            label, _, shown = found[0]
            return _fail(
                "label_absent", f"The page has {_short(shown)} beside {_quote(label.text)}"
            )
        if not self.places.words:
            return _not_checked("label_absent", "The page has no text")
        if field == "currency" and not Evidence(self.places)._may_show_currency():
            return _pass("label_absent", "The page shows no currency")
        is_normal = field in ONLY_ON_INVOICES and self._is_receipt and not elsewhere
        # On a page with several receipts, the number can stand below what was read from this one.
        if is_normal and not Evidence(self.places)._may_show(field):
            return _pass("label_absent", "A receipt often has none, and nothing here looks like it")
        if field not in ALWAYS_LABELLED:
            return _not_checked("label_absent", "It could be printed without a label")
        if named := [one for one in self.known if labels.fit(field, one.text) == "yes"]:
            return _not_checked(
                "label_absent", f"The page has the label {_quote(named[0].text)}, but no value"
            )
        return _pass("label_absent", "The page has no label for it")

    @cached_property
    def _is_receipt(self) -> bool:
        """Nothing on the whole page says that it is an invoice."""
        text = _text(self.places.words)
        return not required.SAYS_INVOICE.search(text) and not INVOICE.search(text)

    def _may_show(self, field: str) -> bool:
        """Whether something could be this value: a label for it, or a long number that no other
        label explains."""
        for one in self.known:
            # `RECEIPT` alone is the title.
            is_title = field == "invoice_number" and " " not in labels.tidy(one.text)
            if field in labels.meanings(one.text) and (not is_title or self._has_number(one)):
                return True
        if field == "invoice_number" and any(
            " " not in other.text and _is_own_number(other.text, other.text)
            for _, here in self._labelled
            if ABOVE.fullmatch(here.text)
            for _, other in self._next_to(here.box)
        ):
            return True
        for phrase in self._together():
            text = _text(phrase)
            named = A_LABEL.match(text)
            if field == "customer" and (
                A_CUSTOMER.match(text) or (named and not labels.is_known(named[1]))
            ):
                return True
            for found in A_NUMBER.finditer(text) if field == "invoice_number" else ():
                # Which words that is. `Table no. 5` has a label that we know.
                first, last = (text.count(" ", 0, at) for at in (found.start(), found.end()))
                here = _label(phrase[first : last + 1]).box
                number, more = phrase[last].text, _text(phrase[last : last + 3])
                if _is_own_number(number, more) and not any(
                    overlap(one.box, here) and "invoice_number" not in labels.meanings(one.text)
                    for one in self.known
                ):
                    return True
        return field == "invoice_number" and any(
            sum(letter.isdigit() for letter in word.text) >= 4
            and not _is_plain(word.text)
            and not self._is_explained(word)
            for word in self._words
        )

    def _has_number(self, label: Label) -> bool:
        """Whether a number stands right behind this, which is no date and no amount."""
        behind = [word for word in self.row(label.box) if word.box.left >= label.box.right - 0.002]
        behind.sort(key=lambda word: word.box.left)
        return _is_own_number(_text(behind[:1]), _text(behind[:3]))

    @cached_property
    def _labelled(self) -> list[tuple[list[Word], Label]]:
        return [(words, _label(words)) for words in self._phrases]

    def _next_to(self, here: Box) -> list[tuple[list[Word], Label]]:
        """What comes next in this row, and what stands right below. A value has no label of its
        own."""
        height = here.bottom - here.top
        others = [one for one in self._labelled if ":" not in one[1].text]
        right = [
            one
            for one in others
            if one[1].box.left >= here.right and self.places.same_row(here, one[1].box)
        ]
        below = [
            one
            for one in others
            if one[1].box.left < here.right
            and here.left < one[1].box.right
            and height / 2 < self.places.drop(here, one[1].box) <= LINE_GAP * height
        ]
        sides = [side for side in (right, below) if side]
        return [min(side, key=lambda one: (one[1].box.top, one[1].box.left)) for side in sides]

    def _together(self) -> list[list[Word]]:
        """Words that can be a label with its value: near each other, or a label that stands alone
        with what comes next in its row or right below it."""
        alone = [
            (words, here)
            for words, here in self._labelled
            if ALONE.fullmatch(here.text)
            or (here.text.endswith(":") and not labels.is_known(here.text))
        ]
        apart = [[*words, *value] for words, here in alone for value, _ in self._next_to(here.box)]
        return [*self._phrases, *apart]

    @cached_property
    def _row_texts(self) -> set[str]:
        return {
            _text(sorted(self.row(words[0].box), key=lambda word: word.box.left))
            for words in self._phrases
        }

    def _may_show_currency(self) -> bool:
        """Whether something is a currency, or could be one we don't know: letters in the row of a
        sum, or at an amount as in `28.50円`."""
        if any(_has_currency(word.text) or GLUED.search(word.text) for word in self._words):
            return True
        if any("currency" in labels.meanings(one.text) for one in self.known) or any(
            IN_CURRENCY.search(text)
            or any(map(_is_unknown, [*HEADED.findall(text), *PAID.findall(text)]))
            for text in {*self.phrases(), *self._row_texts}
        ):
            return True
        return any(
            any(map(str.isalpha, word.text))
            and not labels.is_known(word.text)
            and not any(overlap(word.box, at.box) for at in self.known)
            for one in self.known
            if labels.meanings(one.text) & {*labels.SUMS} or labels.tidy(one.text) == "balance due"
            for word in self.row(one.box)
        )

    def _is_explained(self, word: Word) -> bool:
        """Whether only digits stand between this number and a label, as in `Tel: 555 014 4417`."""
        for phrase in self._phrases:
            if not any(one is word for one in phrase):
                continue
            before = list(takewhile(lambda one: one is not word, phrase))
            while before and re.fullmatch(r"[\d()+]+", before[-1].text):
                before.pop()
            if re.fullmatch(r"\d{5}(?:-\d{4})?", word.text) and re.search(
                r", [A-Z]{2}$", _text(before)
            ):
                # The postcode in `Springfield, IL 62704`.
                return True
            return bool(before) and any(
                overlap(one.box, before[-1].box) and self.places.same_row(one.box, word.box)
                for one in self.known
            )
        return False

    def extras(self, convert: Convert, tax: str | None, lines: Sequence[Box]) -> tuple[Sum, ...]:
        """Charges, discounts and further taxes. `Delivery` as a line of its own isn't one."""
        found = []
        for label in self.known:
            kind = labels.extra_kind(label.text)
            if not kind or any(overlap(label.box, line) for line in lines):
                continue
            if beside := self._value_of(label, convert, needs_digit=True):
                found.append(Sum(kind, beside[0]))
        known = _try(convert, tax) if tax else None
        for _, value, _ in self._values("tax", convert):
            if known is not None and value != known:
                found.append(Sum("charge", value))
        return tuple(found)

    def _judge(self, field: str, box: Box, claimed: str | None) -> tuple[str | None, Check]:
        left, above = self._left(box), self._above(box)
        if left and above and labels.is_known(left.text) and not self._in_a_row(above):
            # Such as the page's title, above a date that has its own label.
            above = None
        known = [one for one in (left, above) if one and labels.is_known(one.text)]
        for one in known:
            in_table = one is above and self.is_heading(one) and field not in ONLY_LINES
            if not in_table and field == "total" and labels.tidy(one.text) == "balance due":
                # It is the total when nothing was paid, and then the sums come out.
                return one.text, _not_checked("label", "Some of the total may have been paid")
            if in_table or labels.fit(field, one.text) != "yes":
                where = "under the column heading" if in_table else "beside"
                return one.text, _fail(
                    "label", f"It stands {where} {_quote(one.text)}, which is something else"
                )
        if known:
            return known[0].text, _pass("label")
        for other in (left, above):
            # Only something that is clearly meant as a label, not any words that stand near.
            if other and (other.text.rstrip().endswith(":") or _same(other.text, claimed)):
                return other.text, _fail(
                    "label", f"{_quote(other.text)} isn't a label we know for this value"
                )
        return None, _not_checked("label", "There is no label beside this value")

    def _currency(
        self, printed: str, options: Sequence[Box], usual: Box | None, claimed: str | None
    ) -> Found:
        """A currency has its own label, or belongs to an amount it stands beside."""
        ours = _try(values.currency, printed)
        box, label, check = usual or options[0], claimed, None
        for option in options:
            left = self._left(option)
            if left and labels.fit("currency", left.text) == "yes":
                box, label, check = option, left.text, _pass("label")
                break
            if check is None and self._beside_amount(option):
                box, check = option, _pass("label", "It stands beside an amount")
        checks = [check or _not_checked("label", "It has no label, and no amount beside it")]
        for word in self._words:
            shown = re.sub(r"[\d.,'()\-:]", "", word.text)
            other = _try(values.currency, shown) if shown.isupper() or len(shown) == 1 else None
            if other and ours and other != ours and self._beside_amount(word.box):
                checks.append(_fail("one_value", f"The page also shows {_quote(shown)}"))
                break
        return Found(box, label, (self._position(printed, box), *checks))

    def _beside_amount(self, box: Box) -> bool:
        here = self.places.within(box)
        if any(is_number(word.text) for word in here):
            return True
        height = box.bottom - box.top
        row = [word for word in self.row(box) if word not in here]
        near = [word for word in row if gap(word.box, box) <= WORD_GAP * height]
        if any(is_number(word.text) for word in near):
            return True
        # `Total (USD)` says what the amount beside it is in.
        text = self.phrase(box).text
        return bool(labels.meanings(text) & {*labels.SUMS, "amount", "unit_price"})

    # --- Values in a column --------------------------------------------------------------------

    def cell(self, field: str, printed: str, options: Sequence[Box], usual: Box | None) -> Found:
        """`options` are the places in the line's own row that show the text."""
        if not options:
            return Found(None, None, ())
        judged = []
        for box in sorted(options, key=lambda box: box != usual):
            heading = self.heading(box)
            if heading is None:
                check = _not_checked("label", "There is no column heading above this value")
            elif (fits := labels.fit(field, heading.text)) == "yes" or (
                field == "quantity" and self._heads_quantities(box, heading)
            ):
                check = _pass("label")
            elif fits == "no":
                check = _fail(
                    "label", f"It stands under {_quote(heading.text)}, which is something else"
                )
            else:
                check = _fail("label", f"{_quote(heading.text)} isn't a column heading we know")
            judged.append((box, heading.text if heading else None, check))
        order = ("pass", "fail", "not_checked")
        box, label, check = min(judged, key=lambda one: order.index(one[2].result))
        return Found(box, label, (self._position(printed, box), check))

    def _heads_quantities(self, box: Box, heading: Label) -> bool:
        """`Amount` stands above the quantities in a table such as `Amount, Product, Price, Total`,
        where the price and another column of amounts come after it."""
        table = self._table(box) or ()
        after = [one for one in table if one.box.left > heading.box.right]
        prices = [one for one in after if "unit_price" in labels.meanings(one.text)]
        return (
            labels.tidy(heading.text) == "amount"
            and not any(labels.fit("quantity", one.text) == "yes" for one in table)
            and any(
                "amount" in labels.meanings(one.text) and one.box.left > price.box.right
                for one in after
                for price in prices
            )
        )

    def absent_cell(self, field: str, row: Box | None, used: Sequence[str] = ()) -> Check:
        """Whether the line really has nothing in this column. `used` is what was read from it."""
        table = self._table(row) if row else None
        if not row or not table:
            return _not_checked("label_absent", "The lines have no column headings")
        fitting = [one for one in table if labels.fit(field, one.text) == "yes"]
        for word in self.row(row):
            heading = self.heading(word.box)
            if heading in fitting and any(letter.isalnum() for letter in word.text):
                if field == "description" or is_number(word.text):
                    assert heading  # noqa: S101 - it is in the list
                    return _fail(
                        "label_absent",
                        f"The line has {_short(word.text)} under {_quote(heading.text)}",
                    )
            # `Amount` can head the quantities. Then a number stands there that nobody read.
            told = heading and labels.meanings(heading.text) & {*labels.LINE} - {"description"}
            if told and field != "description" and is_number(word.text) and "%" not in word.text:
                if not any(word.text.strip(EDGES) in text for text in used):
                    return _fail("label_absent", f"The line also shows {_short(word.text)}")
        # `Training Date` says enough about what stands below it.
        unknown = [
            one
            for one in table
            if not labels.is_known(one.text) and not labels.tidy(one.text).endswith(" date")
        ]
        if not fitting and unknown:
            return _not_checked(
                "label_absent", f"{_quote(unknown[0].text)} isn't a column heading we know"
            )
        return _pass(
            "label_absent",
            "The line has nothing in this column" if fitting else "There is no such column",
        )

    def heading(self, box: Box) -> Label | None:
        table = self._table(box)
        if not table:
            return None
        over = [one for one in table if one.box.left < box.right and box.left < one.box.right]

        def off(one: Label) -> float:
            left, right = one.box.left - box.left, one.box.right - box.right
            return min(abs(left), abs(right), abs(left + right) / 2)

        best = min(over or table, key=off)
        return best if over or off(best) < 0.06 else None

    def has_headings(self, box: Box) -> bool:
        """Whether any column headings stand above this row."""
        return self._table(box) is not None

    def _table(self, box: Box) -> Sequence[Label] | None:
        """The nearest row of headings above."""
        height = box.bottom - box.top
        far = [(min(self.places.drop(one.box, box) for one in row), row) for row in self._tables]
        above = [one for one in far if one[0] > height / 2]
        return min(above, key=lambda one: one[0])[1] if above else None

    @staticmethod
    def is_apart(words: Sequence[Word]) -> bool:
        """Whether these words stand on several rows, or too far from each other to be one text."""
        across = sorted(words, key=lambda word: word.box.left)
        return any(
            gap(one.box, other.box) > WORD_GAP * (one.box.bottom - one.box.top)
            or one.box.bottom <= other.box.top
            or other.box.bottom <= one.box.top
            for one, other in pairwise(across)
        )

    def _in_a_row(self, label: Label) -> bool:
        """Whether other labels stand beside this one, as they do above a row of values."""
        return any(one.box != label.box and self._level(label.box, one.box) for one in self.known)

    def is_heading(self, label: Label) -> bool:
        return any(overlap(one.box, label.box) for row in self._tables for one in row)

    # --- What the page shows -------------------------------------------------------------------

    @cached_property
    def _words(self) -> list[Word]:
        area = self.area
        return [word for word in self.places.words if not area or overlap(area, word.box)]

    @cached_property
    def _phrases(self) -> list[list[Word]]:
        """Words that stand together, as a reader would group them."""
        left = {id(word): word for word in self.places.words}
        phrases = []
        for word in sorted(self.places.words, key=lambda word: word.box.left):
            if id(word) not in left:
                continue
            phrase = [left.pop(id(word))]
            for other in sorted(self.row(word.box), key=lambda word: word.box.left):
                last = phrase[-1].box
                height = last.bottom - last.top
                if (
                    id(other) in left
                    and other.box.left >= last.left
                    and gap(last, other.box) <= WORD_GAP * height
                ):
                    phrase.append(left.pop(id(other)))
            phrases.append(phrase)
        return phrases

    @cached_property
    def known(self) -> list[Label]:
        """Every label we know that stands in this invoice's part of the page."""
        found = []
        for phrase in self._phrases:
            start = 0
            while start < len(phrase):
                size = self._label_at(phrase, start)
                if size:
                    found.append(_label(phrase[start : start + size]))
                start += size or 1
        return [one for one in found if not self.area or overlap(self.area, one.box)]

    @staticmethod
    def _label_at(phrase: Sequence[Word], start: int) -> int:
        """How many words from here on make a label. It can't begin in the middle of a sentence."""
        if start and not _ends(phrase[start - 1].text):
            return 0
        for size in range(min(LONGEST, len(phrase) - start), 0, -1):
            words = phrase[start : start + size]
            after = phrase[start + size : start + size + 1]
            closed = not after or _ends(words[-1].text) or _starts_value(after[0].text)
            if closed and labels.is_known(_text(words)):
                return size
        return 0

    @cached_property
    def _tables(self) -> list[list[Label]]:
        """Rows of column headings. One has two that only a table of lines has, or one of them
        and an amount."""
        phrases = [part for phrase in self._phrases for part in _split_headings(phrase)]
        known = [one for one in phrases if labels.meanings(one.text) & set(labels.LINE)]
        rows: list[list[Label]] = []
        for one in sorted(known, key=lambda one: one.box.left):
            if any(one in row for row in rows):
                continue
            row = [other for other in phrases if self._level(one.box, other.box)]
            fields = [labels.meanings(other.text) & set(labels.LINE) for other in row]
            if sum(map(bool, fields)) >= 2 and any(names & ONLY_LINES for names in fields):
                rows.append([self._whole_heading(other, phrases) for other in row])
        return rows

    def _level(self, one: Box, other: Box) -> bool:
        return self.places.same_row(one, other) or self.places.same_row(other, one)

    def _whole_heading(self, one: Label, phrases: Sequence[Label]) -> Label:
        """A heading over two lines, such as `Unit` above `price`."""
        height = one.box.bottom - one.box.top
        for other in phrases:
            across = other.box.left < one.box.right and one.box.left < other.box.right
            above = 0 <= one.box.top - other.box.bottom + height / 2 <= height
            below = 0 <= other.box.top - one.box.bottom + height / 2 <= height
            if other is one or not across or not (above or below):
                continue
            text = f"{other.text} {one.text}" if above else f"{one.text} {other.text}"
            if labels.is_known(text):
                return Label(text, around([one.box, other.box]))
        return one

    def row(self, box: Box) -> list[Word]:
        return [word for word in self.places.words if self.places.same_row(box, word.box)]

    def phrases(self) -> list[str]:
        return [_text(phrase) for phrase in self._phrases]

    def phrase(self, box: Box) -> Label:
        """The whole phrase that holds this box."""
        held = self.places.within(box)
        for phrase in self._phrases:
            if any(word is one for word in phrase for one in held):
                return _label(phrase)
        return Label("", box)

    def _left(self, box: Box) -> Label | None:
        """The label on the same row, directly before the value."""
        words = [word for word in self.row(box) if word.box.right <= box.left + 0.002]
        words.sort(key=lambda word: word.box.right)
        while words and is_sign(words[-1].text):
            words.pop()
        phrase: list[Word] = []
        for word in reversed(words):
            height = word.box.bottom - word.box.top
            if phrase and gap(word.box, phrase[0].box) > WORD_GAP * height:
                break
            phrase.insert(0, word)
        for start in range(len(phrase)):
            if start and not _ends(phrase[start - 1].text):
                continue
            if labels.is_known(_text(phrase[start:])):
                return _label(phrase[start:])
        return _label(phrase) if phrase else None

    def lines_beside(self, box: Box, within: float) -> list[tuple[str, Box]]:
        """The texts right below and above this box that are at most this far from it."""
        phrases = [
            (_text(phrase), around([word.box for word in phrase])) for phrase in self._phrases
        ]
        return [
            (text, line)
            for text, line in phrases
            if line.left < box.right
            and box.left < line.right
            # The rows of one text can overlap a little.
            and (
                -within / 4 <= line.top - box.bottom <= within
                or -within / 4 <= box.top - line.bottom <= within
            )
        ]

    def _above(self, box: Box) -> Label | None:
        """The label on the line above, over the value."""
        height = box.bottom - box.top
        near = [
            phrase
            for phrase in self._phrases
            if (place := around([word.box for word in phrase])).left < box.right
            and box.left < place.right
            and -height / 3 <= box.top - place.bottom <= LINE_GAP * height
        ]
        if not near:
            return None
        lowest = max(near, key=lambda phrase: max(word.box.bottom for word in phrase))
        parts = _split_headings(lowest)
        over = [one for one in parts if one.box.left < box.right and box.left < one.box.right]
        return over[0] if over else None

    def _values(self, field: str, convert: Convert) -> list[tuple[Label, Any, str]]:
        """Every value the page gives this field, with its label and its own text."""
        found = []
        for label in self.known:
            if labels.fit(field, label.text) != "yes" or self.is_heading(label):
                continue
            # `Invoice` and `No` alone are too common to say that a number follows.
            if field == "invoice_number" and len(labels.tidy(label.text).split()) < 2:
                continue
            if field in ("supplier", "customer", "currency"):
                continue
            if beside := self._value_of(label, convert, needs_digit=True):
                found.append((label, *beside))
        return found

    def _value_of(
        self, label: Label, convert: Convert, needs_digit: bool
    ) -> tuple[Any, str] | None:
        """What stands to the right of a label, or below it when nothing does."""
        right = [word for word in self.row(label.box) if word.box.left >= label.box.right - 0.002]
        right.sort(key=lambda word: word.box.left)
        height = label.box.bottom - label.box.top
        below = [
            word
            for word in self.places.words
            if word.box.left < label.box.right
            and label.box.left < word.box.right
            and -height / 3 <= word.box.top - label.box.bottom <= LINE_GAP * height
        ]
        below.sort(key=lambda word: (round(word.box.top, 2), word.box.left))
        for words in (right, below):
            while words and is_sign(words[0].text):
                words = words[1:]
            for size in range(min(4, len(words)), 0, -1):
                text = _text(words[:size])
                value = _try(convert, text)
                if value is not None and (
                    not needs_digit or ((size == 1 or convert != values.words) and _has_digit(text))
                ):
                    return value, text
        return None

    # --- The place itself ----------------------------------------------------------------------

    def _position(self, printed: str, box: Box) -> Check:
        """Whether the whole of what stands here was read, and not a part of a longer number."""
        words = self.places.within(box)
        text = _text(words)
        if is_number(printed):
            if text.strip().startswith("(") and text.strip().endswith(")") and "(" not in printed:
                return _fail("position", f"The page shows {_short(text)}, which is less than zero")
            for word in self.row(box):
                if word in words or not self._adjoins(word, box, printed):
                    continue
                return _fail("position", f"It is part of a longer number, with {word.text}")
        return _pass("position", confirms=False)

    @staticmethod
    def _adjoins(word: Word, box: Box, printed: str) -> bool:
        height = box.bottom - box.top
        if word.box.right <= box.left + 0.001:
            # `1 250,00` in two words.
            thousands = re.match(r"\d{3}(?!\d)", printed) and re.fullmatch(r"\D?\d{1,3}", word.text)
            return bool(thousands) and box.left - word.box.right < height / 2
        if word.box.left >= box.right - 0.001:
            return bool(re.match(r"[.,]\d", word.text)) and word.box.left - box.right < height / 10
        return False


def heading(field: str, text: str | None) -> Check:
    """The same question for a spreadsheet, where the cell's own heading is certain."""
    if text is None:
        return _not_checked("label", "There is no heading for this value")
    fits = labels.fit(field, text)
    if fits == "yes":
        return _pass("label")
    if fits == "no":
        return _not_checked("label", f"{_quote(text)} can also mean something else")
    return _fail("label", f"{_quote(text)} isn't a heading we know for this value")


# --- Small parts -------------------------------------------------------------------------------


def _split_headings(phrase: Sequence[Word]) -> list[Label]:
    """One phrase, or several headings of a table that stand close together."""
    whole = _label(phrase)
    if labels.is_known(whole.text) or len(phrase) < 2 or len(phrase) > 16:
        return [whole]
    best: list[list[Label] | None] = [[]] + [None] * len(phrase)
    for end in range(1, len(phrase) + 1):
        for start in range(max(0, end - LONGEST), end):
            before, one = best[start], _label(phrase[start:end])
            if before is None or not labels.meanings(one.text) & set(labels.LINE):
                continue
            now = best[end]
            if now is None or len(before) + 1 < len(now):
                best[end] = [*before, one]
    return best[-1] or [whole]


def _label(words: Sequence[Word]) -> Label:
    return Label(_text(words), around([word.box for word in words]))


def _text(words: Sequence[Word]) -> str:
    return " ".join(word.text for word in words)


def gap(one: Box, other: Box) -> float:
    return max(0.0, other.left - one.right, one.left - other.right)


def _ends(text: str) -> bool:
    """Whether a new label can begin after this word."""
    return text.endswith((":", "|", ";")) or _has_digit(text)


def _has_currency(text: str) -> bool:
    # `PEN` and `TRY` are currencies, `pen` and `Try` aren't.
    is_sign = any(unicodedata.category(letter) == "Sc" for letter in text)
    return (is_sign or values.names_thousandths([text])) or any(
        part in values.CODES
        # `10 ft` and `Rm 204` are something else.
        or (part.upper() in {*values.SIGNS, *CURRENCY} and part not in ("ft", "rm", "Rm"))
        for part in values.letters(text)
    )


def _is_own_number(first: str, more: str) -> bool:
    """Whether this has digits and is no date, no time and no amount. `more` also has the words
    behind it."""
    is_other = DECIMALS.search(first) or PLAIN.fullmatch(first.strip(EDGES))
    return _has_digit(first) and not is_other and not any(map(values.is_day, (first, more)))


def _is_unknown(found: Sequence[str]) -> bool:
    """Whether the word after `Total` isn't a part of the label, as in `Total (net)`."""
    word = "".join(found)
    return not QUALIFIER.fullmatch(word) and not labels.is_known(word)


def _is_smaller(one: Any, other: Any) -> bool:
    return isinstance(one, Decimal) and isinstance(other, Decimal) and abs(one) < abs(other)


def _is_plain(text: str) -> bool:
    """An amount, a date, a year, a time or a size, which no invoice number looks like."""
    core = text.strip(EDGES + "-")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})?|\d+[.,]\d{2}|(?:19|20)\d{2}", core):
        return True
    return bool(PLAIN.fullmatch(core)) or values.is_day(core)


def _starts_value(text: str) -> bool:
    return _has_digit(text) or text in ("-", "|", ":") or is_sign(text)


def _has_digit(text: str) -> bool:
    return any(letter.isdigit() for letter in text)


def is_sign(text: str) -> bool:
    """A currency or a mark between a label and its value."""
    core = text.strip(EDGES + "-|")
    return not core or core in values.CODES or core.upper() in values.SIGNS


def is_number(text: str) -> bool:
    return bool(re.fullmatch(rf"{values.SIGN}?[-(]*[$€£¥₹]?\s*\d[\d.,' ]*[)\-]*\D?", text.strip()))


def _same(text: str, claimed: str | None) -> bool:
    return bool(claimed) and labels.tidy(text) == labels.tidy(claimed or "") != ""


def _try(convert: Convert, text: str) -> Any:
    try:
        return convert(text)
    except values.Unclear:
        return None


def _quote(text: str) -> str:
    return f'"{_short(text.rstrip(": "))}"'


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else f"{text[:59]}…"


def _pass(name: str, detail: str | None = None, *, confirms: bool = True) -> Check:
    return Check(name=name, result="pass", confirms=confirms, detail=detail)


def _fail(name: str, detail: str) -> Check:
    return Check(name=name, result="fail", confirms=True, detail=detail)


def _not_checked(name: str, detail: str) -> Check:
    return Check(name=name, result="not_checked", confirms=True, detail=detail)
