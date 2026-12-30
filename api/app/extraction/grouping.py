"""Joins what was read from single pages into whole invoices. docs/extraction.md has the rules.

Pages are joined on evidence, and a join or split without enough of it is flagged. Nothing here
asks an AI, and nothing is dropped except rows that only repeat a heading or carry a sum forward.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.checks import labels, required, sums, suppliers
from app.checks.sums import Sum
from app.extraction import reread, values
from app.extraction.reply import Columns
from app.schema.result import HEADER, LINE, Check, EmptyValue, Invoice, LineItem, PrintedValue

type Choice = Literal["join", "split"]
"""What a person decided about the place where one page ends and the next begins."""

PAGE_OF = re.compile(r"\b(?:page|pg\.?)\s*(\d{1,4})\s*(?:of|/)\s*(\d{1,4})\b", re.IGNORECASE)
# A sum brought along from one page to the next. The words stand alone, with no item beside them.
CARRIED = re.compile(
    r"\W*(?:(?:sub\s?total|total|balance|amount)\s+)?(?:carried|brought)\s+(?:forward|over)\W*"
    r"|\W*(?:c/f|b/f|c/fwd|b/fwd)\W*",
    re.IGNORECASE,
)
GOES_ON = re.compile(
    r"\bcarried\s+(?:forward|over)\b|\bcontinue[sd]?\s+(?:on|over)|\bc/f(?:wd)?\b", re.IGNORECASE
)
COMES_FROM = re.compile(
    r"\bbrought\s+(?:forward|over)\b|\bcontinued\b(?!\s+(?:on|over))|\bb/f(?:wd)?\b", re.IGNORECASE
)
# How much evidence makes a join certain. Less is still a join, but a flagged one.
SURE = 2


@dataclass(frozen=True)
class Part:
    """One invoice, or a piece of one, as a single page shows it."""

    page: int
    invoice: Invoice
    columns: Columns
    # The whole page's own text.
    text: str
    # Charges and discounts printed on it.
    extras: tuple[Sum, ...] = ()
    # What is known about the page's part of the invoice as a whole.
    checks: tuple[Check, ...] = ()
    # Whether two readings of the page agree on every number. None when there is only one.
    agreed: bool | None = None
    # Whether the page shows the supplier's name exactly as it was read.
    repeats_supplier: bool = False


def group(parts: Sequence[Part], choices: Mapping[int, Choice] | None = None) -> list[Invoice]:
    """`parts` in page order. `choices` holds a person's decision for the page a part begins."""
    choices = choices or {}
    groups: list[list[Part]] = []
    notes: list[list[Check]] = []
    before: Part | None = None
    for part in parts:
        note: Check | None = None
        joined = False
        # Two on one page are separate, or the AI would have returned them as one.
        if before and part.page != before.page:
            joined, note = _continues(groups[-1], part, choices.get(part.page))
        if joined:
            groups[-1].append(part)
        else:
            groups.append([part])
            notes.append([])
        if note:
            notes[-1].append(note)
        before = part
    return [
        _whole(pieces, tuple(note))
        for pieces, note in zip(groups, _torn(groups, notes), strict=True)
    ]


# --- Which pages belong together ----------------------------------------------------------------


def _continues(
    earlier: Sequence[Part], part: Part, choice: Choice | None
) -> tuple[bool, Check | None]:
    """Whether this page goes on with the invoice before it, and a note when that isn't certain."""
    last = earlier[-1]
    where = f"page {part.page} to page {last.page}"
    if choice == "join":
        return True, _note("pass", f"You joined {where}")
    if choice == "split":
        return False, None
    number, known = _shown(part, "invoice_number"), _any(earlier, "invoice_number")
    marker, marker_before = _marker(part), _marker(last)
    next_in_line = (
        marker is not None
        and marker[0] > 1
        and part.page == last.page + 1
        and (marker_before is None or marker_before == (marker[0] - 1, marker[1]))
    )
    if number and known and number != known:
        return False, None
    if marker and marker[0] == 1:
        return False, None
    if number and number == known:
        if _lines(part) and _lines(part) == _lines(earlier[0]):
            # A second copy, not a second page.
            return False, None
        if _differ(earlier, part, "supplier"):
            return False, _note(
                "fail", f"Pages {last.page} and {part.page} have the same number, but another name"
            )
        return True, None
    if part.page != last.page + 1:
        return False, _headless(part, number)
    finished = bool(_any(earlier, "total"))
    whole = bool(_shown(part, "total") and _shown(part, "supplier"))
    if finished and whole and not next_in_line:
        # Two receipts without a number, one after the other.
        return False, None
    evidence = (
        2 * next_in_line
        + 2 * bool(COMES_FROM.search(part.text) or GOES_ON.search(last.text))
        + bool(_shown(part, "supplier") and not _differ(earlier, part, "supplier"))
        + (not finished)
        + (part.columns == last.columns and part.columns.amount is not None)
    )
    if number and not known and evidence < SURE:
        return False, None
    if _differ(earlier, part, "supplier") and not next_in_line:
        return False, _headless(part, number)
    if evidence >= SURE:
        return True, None
    if evidence:
        return True, _note(
            "fail", f"Nothing on page {part.page} says that it belongs to page {last.page}"
        )
    return False, _headless(part, number)


def _headless(part: Part, number: str | None) -> Check | None:
    """A note for a page that stands alone although it names no invoice."""
    if number or _shown(part, "supplier"):
        return None
    return _note("fail", f"Page {part.page} has no heading, so it may belong to another invoice")


def _note(result: Literal["pass", "fail"], detail: str) -> Check:
    return Check(name="pages_joined", result=result, confirms=False, detail=detail)


def _torn(groups: Sequence[Sequence[Part]], notes: Sequence[list[Check]]) -> Sequence[list[Check]]:
    """Add a note to pieces of one invoice that other pages stand between. They aren't reordered."""
    places: dict[tuple[str, str], list[int]] = {}
    for index, pieces in enumerate(groups):
        number = _any(pieces, "invoice_number")
        if number:
            places.setdefault((number, _any(pieces, "supplier") or ""), []).append(index)
    for found in places.values():
        whole = [index for index in found if _any(groups[index], "total")]
        # Several that each have a total are copies, which another check looks for.
        if len(found) > 1 and len(whole) < len(found):
            pages = ", ".join(str(groups[index][0].page) for index in found)
            for index in found:
                notes[index].append(
                    _note("fail", f"Parts of the same invoice begin on pages {pages}")
                )
    return notes


def _marker(part: Part) -> tuple[int, int] | None:
    """`Page 2 of 3`, when it can be about this invoice."""
    found = {(int(this), int(of)) for this, of in PAGE_OF.findall(part.text)}
    if len(found) != 1:
        return None
    (this, of) = found.pop()
    return (this, of) if 1 <= this <= of else None


def _shown(part: Part, field: str) -> str | None:
    """What is printed for a field, in a form that can be compared."""
    printed = getattr(getattr(part.invoice, field), "printed", None)
    return re.sub(r"[\W_]+", "", printed.casefold()) or None if printed else None


def _any(parts: Sequence[Part], field: str) -> str | None:
    return next((found for part in parts if (found := _shown(part, field))), None)


def _differ(earlier: Sequence[Part], part: Part, field: str) -> bool:
    """Whether both show the field, and neither is a shorter form of the other."""
    one, other = _any(earlier, field), _shown(part, field)
    return bool(one and other and one not in other and other not in one)


def _lines(part: Part) -> list[tuple[Any, ...]]:
    items = part.invoice.line_items
    return [_same(line) for line in items] if isinstance(items, tuple) else []


def _same(line: LineItem) -> tuple[Any, ...]:
    return tuple(getattr(getattr(line, name), "printed", None) for name in LINE)


# --- Putting the pages together -----------------------------------------------------------------


def _whole(parts: Sequence[Part], notes: tuple[Check, ...]) -> Invoice:
    fields: dict[str, Any] = {name: _merged(parts, name) for name in HEADER}
    # An invoice's amounts are at its end. An earlier page may show a sum of its own.
    whole = Invoice.model_validate(
        fields
        | {
            "line_items": _all_lines(parts),
            "pages": tuple(dict.fromkeys(part.page for part in parts)),
            "checks": (*notes, *_combined([check for part in parts for check in part.checks])),
        }
    )
    whole = suppliers.after_joining(whole)
    kind = required.kind_of(whole, " ".join(part.text for part in parts))
    whole = sums.check(
        required.check(whole, kind), [extra for part in parts for extra in part.extras]
    )
    whole = _with_thousandths(whole)
    note = reread.inconsistent(whole, {part.page: part.agreed for part in parts})
    return whole.model_copy(update={"checks": (*whole.checks, note)}) if note else whole


def _with_thousandths(whole: Invoice) -> Invoice:
    """`3.250` was read as 3,250 on a page that names no currency. When another page names one with
    three decimals, it can also be a bit over 3."""
    currency = getattr(whole.currency, "value", None)
    if currency not in values.THOUSANDTHS:
        return whole
    note = Check(
        name="thousandths",
        result="fail",
        confirms=False,
        detail=f"{currency} has three decimals, so this can also be a much smaller amount",
    )

    def noted(value: Any) -> Any:
        if not isinstance(value, PrintedValue) or not values.is_thousands(value.printed or ""):
            return value
        return value.model_copy(update={"checks": (*value.checks, note)})

    changed: dict[str, Any] = {name: noted(getattr(whole, name)) for name in labels.SUMS}
    if isinstance(whole.line_items, tuple):
        changed["line_items"] = tuple(
            line.model_copy(
                update={name: noted(getattr(line, name)) for name in ("unit_price", "amount")}
            )
            for line in whole.line_items
        )
    return whole.model_copy(update=changed)


def _combined(checks: Sequence[Check]) -> list[Check]:
    """Every page's doubts, or one check when all of them passed."""
    return [check for check in checks if check.result != "pass"] or list(checks[:1])


def _merged(parts: Sequence[Part], name: str) -> Any:
    amounts = name in ("subtotal", "tax", "total")
    ordered = parts[::-1] if amounts else parts
    found = [getattr(part.invoice, name) for part in ordered]
    printed = [value for value in found if isinstance(value, PrintedValue)]
    if not printed:
        # An unclear or unreadable value says more than a page that doesn't have it.
        # And one page that isn't sure stands against another that is.
        return min(
            found, key=lambda value: (value.reason == "not_printed", value.status == "confirmed")
        )
    best = printed[0]
    others = [
        value
        for value in printed[1:]
        if value.value != best.value and not (isinstance(best.value, str) and _alike(value, best))
    ]
    if not others:
        return _exact_supplier(best, parts) if name == "supplier" else best
    other = others[0]
    check = Check(
        name="same_on_every_page",
        result="fail",
        confirms=False,
        detail=f"Page {_page(best)} says {best.printed}, but page {_page(other)} "
        f"says {other.printed}",
    )
    return best.model_copy(update={"checks": (*best.checks, check)})


def _exact_supplier(best: PrintedValue[Any], parts: Sequence[Part]) -> Any:
    others = [part for part in parts if part.page != _page(best)]
    return suppliers.on_every_page(
        best,
        all(
            getattr(part.invoice.supplier, "value", best.value) == best.value
            and (part.repeats_supplier or not isinstance(part.invoice.supplier, PrintedValue))
            for part in others
        ),
    )


def _page(value: PrintedValue[Any]) -> int | None:
    return getattr(value.place, "page", None)


def _alike(one: PrintedValue[Any], other: PrintedValue[Any]) -> bool:
    first, second = (re.sub(r"[\W_]+", "", value.printed.casefold()) for value in (one, other))
    return first in second or second in first


def _all_lines(parts: Sequence[Part]) -> tuple[LineItem, ...] | EmptyValue:
    lines: list[LineItem] = []
    for part in parts:
        items = part.invoice.line_items
        kept = [
            line
            for line in (items if isinstance(items, tuple) else ())
            if not _only_repeats(line, part.columns)
        ]
        if lines and kept and _same(lines[-1]) == _same(kept[0]):
            # A page break can repeat the last row, and someone can also buy the same thing twice.
            kept[0] = _doubtful(kept[0], part.page)
        lines += kept
    if lines:
        return tuple(lines)
    empty = [part.invoice.line_items for part in parts]
    return next(
        (value for value in empty if isinstance(value, EmptyValue)),
        EmptyValue(reason="not_printed", printed=None, label=None, place=None, checks=()),
    )


def _only_repeats(line: LineItem, columns: Columns) -> bool:
    """A sum carried to the next page, or the column headings themselves."""
    text = getattr(line.description, "printed", None)
    if not text:
        return False
    if CARRIED.fullmatch(text):
        return True
    amount = getattr(line.amount, "printed", None)
    return bool(columns.amount) and (text, amount) == (columns.description, columns.amount)


def _doubtful(line: LineItem, page: int) -> LineItem:
    check = Check(
        name="repeated_line",
        result="fail",
        confirms=False,
        detail=f"The page before ends with the same line that page {page} begins with",
    )
    value = line.amount if isinstance(line.amount, PrintedValue) else line.description
    name = "amount" if value is line.amount else "description"
    if not isinstance(value, PrintedValue | EmptyValue):
        return line
    changed = value.model_copy(update={"checks": (*value.checks, check)})
    return line.model_copy(update={name: changed})
