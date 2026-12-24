"""Compares two results. Nothing here reads a database, so known values can be compared too."""

from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import combinations
from typing import Any

from app.checks import suppliers
from app.comparisons import words
from app.comparisons.model import (
    Compared,
    ComparedInvoice,
    ComparedLine,
    Counts,
    Finding,
    InvoiceSeen,
    LineSeen,
    Seen,
    Side,
)
from app.comparisons.pairing import Levels, Pairs, pair
from app.schema.result import (
    HEADER,
    LINE,
    CellPlace,
    DocumentResult,
    EmptyValue,
    Invoice,
    LineItem,
    PrintedValue,
)

# The fields that say which invoice it is when its number doesn't.
KEYS = ("supplier", "invoice_date", "total")
# A longer list helps nobody choose.
MOST_CANDIDATES = 20
WRITTEN = (
    "The numbers are written differently, and supplier, date and total "
    "aren't all confirmed to agree"
)
MISSING = {
    "not_printed": "Nothing was found, and nobody has confirmed that nothing is there",
    "unreadable": "Something is there, but it can't be made out",
    "unclear": "The text has more than one meaning",
    "not_read": "The page or sheet that may hold it couldn't be read",
}


def compare(
    left: DocumentResult,
    right: DocumentResult,
    unread_left: Sequence[str] = (),
    unread_right: Sequence[str] = (),
    said: Mapping[tuple[int, int], bool] | None = None,
) -> Compared:
    """Match every invoice with at most one of the other side, and say what differs.

    `unread` names the parts of a file that couldn't be read. Something that seems to be missing
    from that file may be there.

    `said` holds what a person decided about two positions, from 0: whether they are the same
    invoice. That settles which belong together, and nothing about their values.
    """
    said = said or {}
    one, other = _file("left", left, unread_left), _file("right", right, unread_right)
    pairs = _with_decisions(pair(one.levels, other.levels), said)
    here, there = one.invoices, other.invoices
    found = {a: _together(one, other, here[a], there[b], (a, b) in said) for a, b in pairs.pairs}
    found |= {a: _tied(here[a], few, pairs.tied_right) for a, few in pairs.tied_left.items()}
    paired_left, paired_right = {a for a, _ in pairs.pairs}, {b for _, b in pairs.pairs}
    loose_left = [one for one in here if one.at not in paired_left]
    loose_right = [one for one in there if one.at not in paired_right]
    # Each side with its partner on the other, if it has one. Not when a person gave it that one.
    found_pairs = [two for two in pairs.pairs if two not in said]
    partners_left = [(one, None) for one in loose_left] + [
        (here[a], there[b]) for a, b in found_pairs
    ]
    partners_right = [(one, None) for one in loose_right] + [
        (there[b], here[a]) for a, b in found_pairs
    ]
    for each in loose_left:
        if each.at not in found:
            maybe = [two for two in partners_right if (each.at, two[0].at) not in said]
            found[each.at] = _alone(each, other, maybe)
    # In the order of the left file, then what only the right one has.
    invoices = [found[at] for at in sorted(found)]
    for each in loose_right:
        if few := pairs.tied_right.get(each.at):
            invoices.append(_tied(each, few, pairs.tied_left))
            continue
        maybe = [two for two in partners_left if (two[0].at, each.at) not in said]
        invoices.append(_alone(each, one, maybe))

    def count(status: str) -> int:
        return sum(one.status == status for one in invoices)

    return Compared(
        counts=Counts(
            left=len(here),
            right=len(there),
            compared=len(pairs.pairs),
            matched=count("matched"),
            different=count("different"),
            missing_left=count("missing_left"),
            missing_right=count("missing_right"),
            unsure=count("unsure"),
        ),
        invoices=tuple(invoices),
    )


def _with_decisions(pairs: Pairs, said: Mapping[tuple[int, int], bool]) -> Pairs:
    """Only what was decided changes. Two that a person took apart don't get another partner, and
    the last candidate that is left is still a question."""
    together = {two for two, same in said.items() if same}
    lefts, rights = {a for a, _ in together}, {b for _, b in together}
    kept = [two for two in pairs.pairs if two not in said]
    return Pairs(
        sorted([*kept, *together]),
        {
            a: few
            for a, tied in pairs.tied_left.items()
            if a not in lefts
            and (few := [b for b in tied if b not in rights and (a, b) not in said])
        },
        {
            b: few
            for b, tied in pairs.tied_right.items()
            if b not in rights
            and (few := [a for a in tied if a not in lefts and (a, b) not in said])
        },
    )


# --- What is known about each side ---------------------------------------------------------------


@dataclass(frozen=True)
class _One:
    """An invoice with what identifies it. None where nothing was read."""

    side: Side
    at: int
    invoice: Invoice
    number: words.Number | None
    keys: dict[str, Hashable]
    # The same, but only what is confirmed.
    sure_number: words.Number | None
    sure_keys: dict[str, Hashable]


@dataclass(frozen=True)
class _File:
    side: Side
    invoices: list[_One]
    unread: Sequence[str]
    is_sheet: bool
    # What a spreadsheet has no column for. It says nothing about any of its invoices.
    no_column: frozenset[str]
    levels: list[Levels] = field(default_factory=list)


def _file(side: Side, result: DocumentResult, unread: Sequence[str]) -> _File:
    invoices = [_one(side, at, invoice) for at, invoice in enumerate(result.invoices)]
    is_sheet = any(
        isinstance(getattr(value, "place", None), CellPlace)
        for invoice in result.invoices
        for value in _values(invoice)
    )
    no_column = _no_column(result.invoices) if is_sheet else frozenset[str]()
    return _File(side, invoices, unread, is_sheet, no_column, [_levels(one) for one in invoices])


def _values(invoice: Invoice) -> Iterable[Any]:
    yield from (getattr(invoice, name) for name in HEADER)
    for line in _lines_of(invoice):
        yield from (getattr(line, name) for name in LINE)


def _lines_of(invoice: Invoice) -> tuple[LineItem, ...]:
    return invoice.line_items if isinstance(invoice.line_items, tuple) else ()


def _no_column(invoices: Sequence[Invoice]) -> frozenset[str]:
    def nowhere(values: Iterable[Any]) -> bool:
        # An empty cell has a place. A column that isn't there has none.
        return all(
            _is_blank(value) and value.decision is None and value.place is None for value in values
        )

    lines = [line for invoice in invoices for line in _lines_of(invoice)]
    none = {name for name in HEADER if nowhere(getattr(one, name) for one in invoices)}
    if not lines:
        if nowhere(invoice.line_items for invoice in invoices):
            none.add("line_items")
        return frozenset(none)
    return frozenset(none | {name for name in LINE if nowhere(getattr(one, name) for one in lines)})


def _is_blank(value: Any) -> bool:
    """Nothing is printed. A person who accepts an empty value says so too."""
    return isinstance(value, EmptyValue) and bool(value.reason == "not_printed" or value.decision)


def _one(side: Side, at: int, invoice: Invoice) -> _One:
    number = invoice.invoice_number
    known = words.number(number.value) if isinstance(number, PrintedValue) else None
    keys = {name: _key(name, getattr(invoice, name)) for name in KEYS}
    return _One(
        side=side,
        at=at,
        invoice=invoice,
        number=known,
        keys={name: key for name, key in keys.items() if key is not None},
        sure_number=known if number.status == "confirmed" else None,
        sure_keys={
            name: key
            for name, key in keys.items()
            if key is not None and getattr(invoice, name).status == "confirmed"
        },
    )


def _key(name: str, value: Any) -> Hashable:
    """Equal for two values that say the same. None when there is no printed value."""
    if not isinstance(value, PrintedValue):
        return None
    found: str | Decimal | date = value.value
    if name == "currency" or not isinstance(found, str):
        return found
    return words.plain(found)


# --- Finding the other invoice -------------------------------------------------------------------


def _levels(one: _One) -> Levels:
    """How well two invoices fit, best first: the exact number, then supplier, date and total,
    then a number that is only written alike."""
    number, exact, alike = one.number, list[Hashable](), list[Hashable]()
    if number:
        exact = [("exact", number.exact)]
        # A looser form may only meet a number that is that short already, see `words.Number`.
        mine, theirs = ("left", "right") if one.side == "left" else ("right", "left")
        alike = [
            *exact,
            *([("parts", number.parts)] if number.parts else []),
            *((mine, form) for form in number.shorter),
            *((theirs, form) for form in number.already),
        ]

    def with_keys(numbers: Sequence[Hashable], size: int) -> frozenset[Hashable]:
        """The number together with this many of the three."""
        some = combinations(((name, one.keys.get(name)) for name in KEYS), size)
        whole = [keys for keys in some if all(key is not None for _, key in keys)]
        return frozenset((number, *keys) for number in numbers for keys in whole)

    return (
        *(with_keys(exact, size) for size in (3, 2, 1)),
        with_keys(alike, 3),
        with_keys([None], 3),
        *(with_keys(alike, size) for size in (2, 1, 0)),
    )


def _agreeing(left: _One, right: _One) -> int:
    """How many of supplier, date and total are the same and confirmed on both sides."""
    return sum(key == right.sure_keys.get(name) for name, key in left.sure_keys.items())


def _is_settled(left: _One, right: _One) -> bool:
    """Whether these are surely the same invoice. Only confirmed values can say so."""
    agree = _agreeing(left, right)
    if left.number and right.number:
        if left.number.exact == right.number.exact and left.sure_number and right.sure_number:
            # Suppliers share numbers, so something else must agree, or at least not disagree.
            both = (name for name in ("supplier", "invoice_date") if name in left.keys)
            return agree >= 1 or all(
                left.keys[name] == right.keys.get(name, left.keys[name]) for name in both
            )
        return left.number.like(right.number) and agree >= 2
    return agree == len(KEYS)


def _could_be(one: _One, other: _One) -> bool:
    """Whether nothing confirmed rules out that these are the same."""
    if one.sure_number and other.sure_number:
        return one.sure_number.like(other.sure_number)
    ruled_out = ["supplier", "invoice_date"]
    if any(
        _is_blank(each.invoice.invoice_number) and each.invoice.invoice_number.status == "confirmed"
        for each in (one, other)
    ):
        # Without a number, only an equal total would have matched them.
        ruled_out.append("total")
    return all(
        one.sure_keys[name] == other.sure_keys[name]
        for name in ruled_out
        if name in one.sure_keys and name in other.sure_keys
    )


def _could_replace(one: _One, other: _One, partner: _One | None) -> bool:
    """Whether the other one may be this one, although it was paired with its partner. Not when its
    total speaks for the partner and against this one."""
    if not _could_be(one, other):
        return False
    if partner is None or "total" not in one.sure_keys or "total" not in other.sure_keys:
        return True
    total = other.sure_keys["total"]
    return total == one.sure_keys["total"] or total != partner.sure_keys.get("total")


def _alone(one: _One, other: _File, others: Sequence[tuple[_One, _One | None]]) -> ComparedInvoice:
    """An invoice without a counterpart. It is only missing when it can't be there unnoticed."""
    invoice, away = one.invoice, other.side
    doubts, reasons = [], _whole(one)
    if one.sure_number is None:
        names = ("invoice_number", *KEYS)
        doubts = [
            _finding(name, one.side, getattr(invoice, name), None)
            for name in names
            if getattr(invoice, name).status != "confirmed"
        ]
    reasons += [f"Part of the {away} file wasn't read. {text}" for text in other.unread]
    maybe = sum(
        _could_replace(one, each, partner) for each, partner in others if each.sure_number is None
    )
    if maybe:
        reasons.append(
            f"{maybe} without a confirmed number on the {away} could be this one, and nothing "
            "confirmed rules it out"
        )
    sure = not doubts and not reasons
    status = "missing_right" if away == "right" else "missing_left"
    return ComparedInvoice.model_validate(
        {
            "status": status if sure else "unsure",
            "left": None,
            "right": None,
            one.side: _invoice_seen(one),
            "doubts": doubts,
            "reasons": reasons,
        }
    )


def _tied(one: _One, others: Sequence[int], rivals: Mapping[int, Sequence[int]]) -> ComparedInvoice:
    away = "right" if one.side == "left" else "left"
    if len(others) > 1:
        why = f"{len(others)} invoices on the {away} fit equally well"
    elif len(rivals[others[0]]) == 1:
        why = f"One invoice on the {away} is left that fits"
    else:
        why = f"Another invoice fits the same one on the {away} equally well"
    return ComparedInvoice.model_validate(
        {
            "status": "unsure",
            "left": None,
            "right": None,
            one.side: _invoice_seen(one),
            "reasons": [why, *_whole(one)],
            "candidates": [at + 1 for at in others[:MOST_CANDIDATES]],
        }
    )


def _whole(one: _One) -> list[str]:
    """What is wrong with the invoice as a whole, unless a person has accepted it."""
    if one.invoice.decision:
        return []
    failed = [check for check in one.invoice.checks if check.result == "fail"]
    return [f"On the {one.side}: {check.detail}" for check in failed]


# --- Comparing two that belong together ----------------------------------------------------------


def _together(
    one: _File, other: _File, left: _One, right: _One, by_person: bool
) -> ComparedInvoice:
    skipped = one.no_column | other.no_column
    differences, doubts = _fields(HEADER, left.invoice, right.invoice, skipped)
    reasons = [*_whole(left), *_whole(right)]
    lines, compared = list[ComparedLine](), 0
    if "line_items" not in skipped:
        intact = {
            each.side: not _whole(here) and not (each.is_sheet and each.unread)
            for each, here in ((one, left), (other, right))
        }
        lines, compared = _lines(left.invoice, right.invoice, skipped, intact)
        doubts += _no_lines(left.invoice, right.invoice)
    settled = _is_settled(left, right)
    question = None if settled else _why_not_settled(left, right)
    notes = []
    if left.number and right.number and left.number.exact != right.number.exact:
        if left.number.like(right.number):
            numbers = [each.invoice.invoice_number.value for each in (left, right)]  # type: ignore[union-attr]
            notes.append(f"The numbers are written differently: {numbers[0]} and {numbers[1]}")
        if settled and left.number.has_other_letters(right.number):
            question = "The numbers have different letters"
        elif settled and _agreeing(left, right) < len(KEYS):
            question = WRITTEN
    if question and not by_person:
        reasons.insert(0, question)
    if left.keys.get("total") is None or right.keys.get("total") is None:
        reasons.append("There aren't two totals to compare")
    known = any(finding.why is None for finding in differences) or any(
        line.status != "unsure" for line in lines
    )
    if known and (settled or by_person):
        status = "different"
    elif not (question or differences or doubts or reasons or lines):
        status = "matched"
    else:
        # Also when a person says that they are the same: that alone doesn't confirm what they say.
        status = "unsure"
        if question and not (differences or doubts or reasons or lines):
            reasons.append(question)
    absent = [
        name
        for name in (*HEADER, *(LINE if "line_items" not in skipped else ()), "line_items")
        if name in skipped and _is_used(name, left.invoice, right.invoice)
    ]
    return ComparedInvoice.model_validate(
        {
            "status": status,
            "left": _invoice_seen(left),
            "right": _invoice_seen(right),
            "differences": differences,
            "doubts": doubts,
            "reasons": reasons,
            "notes": notes,
            "not_compared": absent,
            "lines_compared": compared,
            "lines": lines,
        }
    )


def _is_used(name: str, *invoices: Invoice) -> bool:
    """Whether either side has something there that could have been compared."""
    for invoice in invoices:
        holders = _lines_of(invoice) if name in LINE else (invoice,)
        if any(not _is_blank(getattr(holder, name)) for holder in holders):
            return True
    return False


def _why_not_settled(left: _One, right: _One) -> str:
    if left.number and right.number:
        if left.number.exact == right.number.exact:
            return "The number is the same, but no other confirmed value says it is one invoice"
        if left.number.like(right.number):
            return WRITTEN
        return "Supplier, date and total agree, but the numbers don't"
    return "Supplier, date and total agree, but they aren't all confirmed"


def _fields(
    names: Iterable[str], left: Any, right: Any, skipped: frozenset[str]
) -> tuple[list[Finding], list[Finding]]:
    """What differs, and what can't be relied on."""
    differences, doubts = [], []
    for name in names:
        if name in skipped:
            continue
        one, other = getattr(left, name), getattr(right, name)
        finding = _finding(name, "left", one, other)
        if _differ(name, one, other):
            differences.append(finding)
        elif finding.why:
            doubts.append(finding)
        elif not (_is_blank(one) and _is_blank(other)) and None in (
            _key(name, one),
            _key(name, other),
        ):
            why = "Only one side has a printed value"
            doubts.append(finding.model_copy(update={"why": why}))
    return differences, doubts


def _differ(name: str, one: Any, other: Any) -> bool:
    """Whether the two are known to say something else. A value that couldn't be read may be the
    same, and one that we worked out isn't what a file says."""
    keys = _key(name, one), _key(name, other)
    if None not in keys:
        if name == "invoice_number":
            return not words.number(one.value).like(words.number(other.value))
        return keys[0] != keys[1]
    return (
        keys != (None, None)
        and (_is_blank(one) or _is_blank(other))
        and one.status == other.status == "confirmed"
    )


def _finding(name: str, side: Side, one: Any, other: Any) -> Finding:
    """`one` is on this side, and `other` across from it. None when there is nothing."""
    away: Side = "right" if side == "left" else "left"
    whys = [
        f"Not confirmed on the {where}: {why_open(value)}"
        for where, value in ((side, one), (away, other))
        if value is not None and value.status != "confirmed"
    ]
    seen = {side: _seen(one), away: None if other is None else _seen(other)}
    return Finding(field=name, left=seen["left"], right=seen["right"], why=". ".join(whys) or None)


def why_open(value: Any) -> str:
    """Why this value isn't confirmed, in words."""
    if value.kind == "calculated":
        return "It isn't printed, so we worked it out"
    if value.kind == "printed" and getattr(value.place, "box", True) is None:
        return "It wasn't found on the page"
    details = [check.detail for check in value.checks if check.result == "fail"]
    if not details and value.kind == "empty":
        return MISSING[value.reason]
    # Whether a name is printed exactly like this only decides whom one answer covers. A pass
    # wouldn't confirm it either.
    details = details or [
        check.detail
        for check in value.checks
        if check.result != "pass" and check.name != suppliers.NAME
    ]
    return str(details[0]) if details else "No check has confirmed it"


# --- Lines ---------------------------------------------------------------------------------------


def _lines(
    left: Invoice, right: Invoice, skipped: frozenset[str], intact: dict[Side, bool]
) -> tuple[list[ComparedLine], int]:
    """The lines that aren't the same, in the order of the left side, and how many had a partner.
    Their order in the document doesn't matter."""
    here, there = _lines_of(left), _lines_of(right)
    names = [name for name in LINE if name not in skipped]
    pairs = _paired_lines(here, there, names)
    found: list[tuple[int, ComparedLine]] = []
    for a, b in pairs.pairs:
        differences, doubts = _fields(names, here[a], there[b], skipped)
        if differences or doubts:
            known = any(finding.why is None for finding in differences)
            line = ComparedLine(
                status="different" if known else "unsure",
                left=_line_seen(a, here[a]),
                right=_line_seen(b, there[b]),
                differences=tuple(differences),
                doubts=tuple(doubts),
            )
            found.append((a, line))
    paired = {a for a, _ in pairs.pairs}, {b for _, b in pairs.pairs}
    loose = [
        [line for at, line in enumerate(lines) if at not in done]
        for lines, done in zip((here, there), paired, strict=True)
    ]
    for side, lines, done, tied, other, others in (
        ("left", here, paired[0], pairs.tied_left, right, loose[1]),
        ("right", there, paired[1], pairs.tied_right, left, loose[0]),
    ):
        away: Side = "right" if side == "left" else "left"
        # A line that wasn't read right may be this one. So may one that wasn't read at all.
        nothing = other.line_items
        whole = intact[away] and not (
            isinstance(nothing, EmptyValue) and nothing.status != "confirmed"
        )
        clear = whole and all(_is_sure(line, names) for line in others)
        for at, item in enumerate(lines):
            if at in done:
                continue
            fits = tied.get(at, [])
            doubts = [
                _finding(name, "left" if side == "left" else "right", getattr(item, name), None)
                for name in names
                if getattr(item, name).status != "confirmed"
            ]
            reasons = []
            if fits:
                reasons.append(f"It fits several lines equally well, or shares one on the {away}")
            elif not clear:
                reasons.append(f"It may be on the {away}, where not every line is confirmed")
            sure = not doubts and not reasons
            missing = "missing_right" if away == "right" else "missing_left"
            each = ComparedLine.model_validate(
                {
                    "status": missing if sure else "unsure",
                    "left": None,
                    "right": None,
                    side: _line_seen(at, item),
                    "doubts": doubts,
                    "reasons": reasons,
                    "candidates": [one + 1 for one in fits[:MOST_CANDIDATES]],
                }
            )
            found.append((at if side == "left" else len(here) + at, each))
    found.sort(key=lambda one: one[0])
    return [line for _, line in found], len(pairs.pairs)


def _is_sure(line: LineItem, names: Iterable[str]) -> bool:
    return all(getattr(line, name).status == "confirmed" for name in names)


def _paired_lines(
    here: Sequence[LineItem], there: Sequence[LineItem], names: Sequence[str]
) -> Pairs:
    contents = [[_content(line, names) for line in lines] for lines in (here, there)]

    def order(side: int, at: int) -> tuple[int, str]:
        """The confirmed ones first, and never by their place in the document."""
        values = [_seen(getattr((here, there)[side][at], name)) for name in names]
        doubtful = [value.status != "confirmed" for value in values]
        return sum(doubtful), str([(value.status, value.value, value.printed) for value in values])

    def settle(lefts: list[int], rights: list[int]) -> list[tuple[int, int]]:
        """Lines that say exactly the same are interchangeable, if enough of them are there."""
        one = len({contents[0][at] for at in lefts}) == 1
        other = len({contents[1][at] for at in rights}) == 1
        if not (one and len(lefts) >= len(rights)) and not (other and len(rights) >= len(lefts)):
            return []
        # Confirmed with confirmed, so that what is left over is what nobody is sure of.
        lefts = sorted(lefts, key=lambda at: order(0, at))
        return list(zip(lefts, sorted(rights, key=lambda at: order(1, at)), strict=False))

    levels = [
        [_line_levels(line, names, content) for line, content in zip(lines, known, strict=True)]
        for lines, known in zip((here, there), contents, strict=True)
    ]
    return pair(levels[0], levels[1], settle)


def _content(line: LineItem, names: Iterable[str]) -> Hashable:
    """Equal only for lines that say the same. What couldn't be read is like nothing else."""

    def one(name: str) -> Hashable:
        value = getattr(line, name)
        key = _key(name, value)
        return key if key is not None else "blank" if _is_blank(value) else id(value)

    return tuple((name, one(name)) for name in names)


def _line_levels(line: LineItem, names: Sequence[str], content: Hashable) -> Levels:
    """The same description and most of the numbers, or another description and nearly all."""
    what = _key("description", line.description)
    numbers = [
        (name, key)
        for name in names
        if name != "description" and (key := _key(name, getattr(line, name))) is not None
    ]

    def some(size: int) -> frozenset[Hashable]:
        if what is None:
            return frozenset()
        return frozenset((what, *few) for few in combinations(numbers, size))

    amount = [one for one in numbers if one[0] == "amount"]
    others = [one for one in numbers if one[0] != "amount"]
    return (
        frozenset([content]),
        *(some(size) for size in (3, 2, 1, 0)),
        frozenset([(*amount, *others)] if amount and len(others) == 2 else []),
        frozenset((*amount, one) for one in others if amount),
    )


def _no_lines(left: Invoice, right: Invoice) -> list[Finding]:
    """One side has no lines, and nobody knows whether that is right."""
    one, other = (
        None if isinstance(invoice.line_items, tuple) else invoice.line_items
        for invoice in (left, right)
    )
    if one is not None:
        finding = _finding("line_items", "left", one, other)
    elif other is not None:
        finding = _finding("line_items", "right", other, None)
    else:
        return []
    return [finding] if finding.why else []


# --- Showing it ----------------------------------------------------------------------------------


def _seen(value: Any) -> Seen:
    found = getattr(value, "value", None)
    text = f"{found:f}" if isinstance(found, Decimal) else None if found is None else str(found)
    return Seen(
        kind=value.kind,
        value=text,
        printed=getattr(value, "printed", None),
        reason=getattr(value, "reason", None),
        status=value.status,
        place=getattr(value, "place", None),
    )


def _invoice_seen(one: _One) -> InvoiceSeen:
    names = ("invoice_number", *KEYS)
    seen = {name: _seen(getattr(one.invoice, name)) for name in names}
    return InvoiceSeen(position=one.at + 1, **seen)


def _line_seen(at: int, line: LineItem) -> LineSeen:
    return LineSeen(line=at + 1, **{name: _seen(getattr(line, name)) for name in LINE})
