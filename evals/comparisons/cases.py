"""Pairs of files with known values and known differences. README.md explains them."""

import random
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Any

from evals.files import files
from evals.score import HEADER, LINE, Label, Value

from app.extraction import values
from app.schema.result import (
    Box,
    CellPlace,
    Check,
    DocumentResult,
    EmptyValue,
    Invoice,
    LineItem,
    PagePlace,
    Place,
    PrintedValue,
)

# For each kind and field in each book. Enough for thousands in all, and still quick.
MOST = 3
SEVERAL = 25
# More lines of an invoice only take longer.
LINES = 15

SUMS = ("subtotal", "tax", "total")
NUMBERS = (*SUMS, "quantity", "unit_price", "amount")
CENT = Decimal("0.01")
SURE = Check(name="known", result="pass", confirms=True, detail=None)
DOUBTFUL = Check(name="known", result="not_checked", confirms=True, detail="Left unconfirmed")

type Values = dict[str, Value | None]


# --- Known values --------------------------------------------------------------------------------


@dataclass(eq=False)
class Line:
    values: Values
    # The line of the left file that this is a copy of.
    origin: Line | None = None


@dataclass(eq=False)
class Bill:
    values: Values
    lines: list[Line] = field(default_factory=list)
    origin: Bill | None = None

    def copy(self) -> Bill:
        """The same invoice in the other file."""
        return Bill(dict(self.values), [Line(dict(one.values), one) for one in self.lines], self)

    def like(self, **changes: Value | None) -> Bill:
        """Another invoice of the same file that says nearly the same."""
        lines = [Line(dict(one.values)) for one in self.lines]
        return Bill(self.values | changes, lines)


def bills(label: Label) -> list[Bill]:
    return [
        Bill(
            {name: getattr(one, name) for name in HEADER},
            [
                Line({name: getattr(line, name) for name in LINE})
                for line in (one.line_items or ())[:LINES]
            ],
        )
        for one in label.invoices
    ]


def books() -> dict[str, list[Bill]]:
    """The right answers of the tuning files, one list of invoices for each file to compare."""
    known = {one.file: one.label() for one in files("tuning")}
    # Single invoices make one file together. Without what identifies them, they can't be paired.
    single = [
        label
        for name, label in known.items()
        if not name.startswith("fixtures/") and "invoice_number" not in label.not_labelled
    ]
    return {
        "sample": bills(known["fixtures/sample.pdf"]),
        "mixed-10": bills(known["fixtures/mixed-10.pdf"]),
        "mixed-15": bills(known["fixtures/mixed-15.pdf"]),
        "others": [bill for label in single for bill in bills(label)],
    }


# --- What is planted -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Planted:
    """One difference, and where it is. None on the side that doesn't have it."""

    kind: str
    field: str
    left: Bill | None
    right: Bill | None
    left_line: Line | None = None
    right_line: Line | None = None
    # Copies that say the same. Nobody can say which of them is the extra one.
    copies: tuple[Bill | Line, ...] = ()

    @property
    def is_line(self) -> bool:
        return self.left_line is not None or self.right_line is not None


@dataclass(frozen=True)
class Case:
    """Two files that are the same but for what is planted."""

    kind: str
    book: str
    left: list[Bill]
    right: list[Bill]
    planted: tuple[Planted, ...] = ()
    # How the right file writes its values.
    writes: str = "plain"


type Change = Callable[[Value, random.Random], Value | None]


def _digits_swapped(value: Value, dice: random.Random) -> Value | None:
    text = str(value)
    places = [
        at
        for at in range(len(text) - 1)
        if text[at : at + 2].isdecimal() and text[at] != text[at + 1]
    ]
    if not places:
        return None
    at = dice.choice(places)
    return Decimal(text[:at] + text[at + 1] + text[at] + text[at + 2 :])


def _point_moved(value: Value, dice: random.Random) -> Value | None:
    return value.scaleb(dice.choice((-1, 1))) if isinstance(value, Decimal) else None


def _one_cent(value: Value, dice: random.Random) -> Value | None:
    return value + dice.choice((-CENT, CENT)) if isinstance(value, Decimal) else None


def _another_date(value: Value, dice: random.Random) -> Value | None:
    days = dice.choice((-365, -30, -1, 1, 10, 30))
    return value + timedelta(days=days) if isinstance(value, date) else None


def _day_and_month_swapped(value: Value, dice: random.Random) -> Value | None:
    if not isinstance(value, date) or value.day > 12:
        return None
    return value.replace(day=value.month, month=value.day)


def _another_name(value: Value, dice: random.Random) -> Value | None:
    return dice.choice(("Harbour Street Traders", "Maple Row Services", "Quill and Sons"))


def _one_letter(value: Value, dice: random.Random) -> Value | None:
    text = str(value)
    at = dice.choice([at for at, sign in enumerate(text) if sign.isascii() and sign.isalpha()])
    return (
        text[:at] + dice.choice([one for one in "aeot" if one != text[at].lower()]) + text[at + 1 :]
    )


def _one_digit(value: Value, dice: random.Random) -> Value | None:
    text = str(value)
    places = [at for at, sign in enumerate(text) if sign.isdecimal()]
    if not places:
        return None
    # The last ones, because that is where invoices of one supplier differ. Never a zero in front.
    at = dice.choice(places[-2:])
    changed = text[:at] + dice.choice([one for one in "123456789" if one != text[at]])
    changed += text[at + 1 :]
    return Decimal(changed) if isinstance(value, Decimal) else changed


def _another_currency(value: Value, dice: random.Random) -> Value | None:
    return dice.choice([one for one in ("USD", "EUR", "GBP", "CAD") if one != value])


def _another_quantity(value: Value, dice: random.Random) -> Value | None:
    return value + dice.choice((1, 2, 10)) if isinstance(value, Decimal) else None


def _left_out(value: Value, dice: random.Random) -> Value | None:
    return None


AMOUNTS: dict[str, Change] = {
    "swapped digits": _digits_swapped,
    "moved decimal point": _point_moved,
    "one cent": _one_cent,
}
NAMES: dict[str, Change] = {"another name": _another_name, "one letter": _one_letter}
OF_INVOICES: list[tuple[str, str, Change]] = [
    *((kind, name, change) for kind, change in AMOUNTS.items() for name in SUMS),
    *((kind, name, change) for kind, change in NAMES.items() for name in ("supplier", "customer")),
    ("another date", "invoice_date", _another_date),
    ("day and month swapped", "invoice_date", _day_and_month_swapped),
    ("another currency", "currency", _another_currency),
    ("one digit", "invoice_number", _one_digit),
    *(("value left out", name, _left_out) for name in HEADER),
]
OF_LINES: list[tuple[str, str, Change]] = [
    *(
        (kind, name, change)
        for kind, change in AMOUNTS.items()
        for name in ("unit_price", "amount")
    ),
    ("another quantity, same amount", "quantity", _another_quantity),
    *((kind, "description", change) for kind, change in NAMES.items()),
    *(("value left out", name, _left_out) for name in LINE),
]


def _change(
    kind: str, name: str, change: Change, into: Bill, line: Line | None, dice: random.Random
) -> Planted | None:
    """Change one value of the right file. None when it can't be done here."""
    holder = line or into
    old = holder.values[name]
    if (
        old is None
        or (new := change(old, dice)) == old
        or (new is None and change is not _left_out)
    ):
        return None
    if line and any(
        # Without one column of the sheet, or two, it must still be a line of its own.
        all(one.values[each] == (line.values | {name: new})[each] for each in LINE if each != but)
        for one in (into.origin.lines if into.origin else ())
        if one is not line.origin
        for but in (None, "unit_price")
    ):
        return None
    holder.values[name] = new
    where = f"line_items.{name}" if line else name
    return Planted(kind, where, into.origin, into, line.origin if line else None, line)


def cases(book: str, known: Sequence[Bill]) -> Iterator[Case]:
    """The same ones every time."""
    yield from _harmless(book, known)
    yield from _changed(book, known)
    yield from _more_and_fewer(book, known)
    yield from _nearly_the_same(book, known)
    for number in range(SEVERAL):
        yield _several(book, known, random.Random(f"{book} several {number}"))  # noqa: S311


def _some[T](things: Sequence[T], dice: random.Random) -> list[T]:
    return dice.sample(things, min(MOST, len(things)))


def _copies(known: Sequence[Bill]) -> tuple[list[Bill], list[Bill]]:
    return list(known), [one.copy() for one in known]


def _changed(book: str, known: Sequence[Bill]) -> Iterator[Case]:
    """One value of one invoice or line."""
    for of_lines, kinds in ((False, OF_INVOICES), (True, OF_LINES)):
        for kind, name, change in kinds:
            dice = random.Random(f"{book} {kind} {name} {of_lines}")  # noqa: S311
            spots = [
                (at, line)
                for at, bill in enumerate(known)
                for line in (range(len(bill.lines)) if of_lines else (None,))
            ]
            found = 0
            for at, line in dice.sample(spots, len(spots)):
                left, right = _copies(known)
                into = right[at]
                one = _change(
                    kind, name, change, into, None if line is None else into.lines[line], dice
                )
                if one:
                    yield Case(kind, book, left, right, (one,))
                    found += 1
                if found == MOST:
                    break
    empty = [(at, name) for at, bill in enumerate(known) for name in ("subtotal", "tax")
             if bill.values[name] is None]  # fmt: skip
    for at, name in _some(empty, random.Random(f"{book} zero")):  # noqa: S311
        left, right = _copies(known)
        right[at].values[name] = Decimal("0.00")
        one = Planted("zero instead of nothing", name, left[at], right[at])
        yield Case(one.kind, book, left, right, (one,))


def _more_and_fewer(book: str, known: Sequence[Bill]) -> Iterator[Case]:
    dice = random.Random(f"{book} more and fewer")  # noqa: S311
    everywhere = range(len(known))
    for at in _some(everywhere, dice):
        left, right = _copies(known)
        one = _drop(left[at], right)
        yield Case(one.kind, book, left, right, (one,))
    for at in _some(everywhere, dice):
        left, right = _copies(known)
        one = _repeat(right[at], right)
        yield Case(one.kind, book, left, right, (one,))
    for at in _some(everywhere, dice):
        left, right = _copies(known)
        extra = _stranger(known[at])
        right.insert(at, extra)
        one = Planted("extra invoice", "invoice", None, extra)
        yield Case(one.kind, book, left, right, (one,))
    with_lines = [at for at in everywhere if len(known[at].lines) > 1]
    for how in (_drop_line, _repeat_line, _add_line):
        for at in _some(with_lines, dice):
            left, right = _copies(known)
            one = how(right[at], dice)
            yield Case(one.kind, book, left, right, (one,))
    for at in _some([at for at in with_lines if known[at].lines[0].values["amount"]], dice):
        # Two lines that differ in one digit are in one file, and only one of them in the other.
        first = known[at].lines[0]
        amount = first.values["amount"]
        assert isinstance(amount, Decimal)  # noqa: S101 - chosen for it
        near = Line(first.values | {"amount": amount + 1})
        left = list(known)
        left[at] = Bill(known[at].values, [*known[at].lines, near])
        right = [one.copy() for one in left]
        one = _drop_line(right[at], dice, right[at].lines[dice.choice((0, -1))])
        one = replace(one, kind="one of two similar lines missing")
        yield Case(one.kind, book, left, right, (one,))


def _drop(bill: Bill, right: list[Bill]) -> Planted:
    right[:] = [one for one in right if one.origin is not bill]
    return Planted("missing invoice", "invoice", bill, None)


def _repeat(bill: Bill, right: list[Bill]) -> Planted:
    again = Bill(dict(bill.values), [Line(dict(o.values), o.origin) for o in bill.lines],
                 bill.origin)  # fmt: skip
    right.append(again)
    return Planted("invoice twice", "invoice", bill.origin, again, copies=(bill, again))


def _stranger(bill: Bill) -> Bill:
    return bill.like(
        invoice_number="ZX-90817",
        supplier="Harbour Street Traders",
        invoice_date=date(2025, 11, 9),
        total=Decimal("4321.09"),
    )


def _drop_line(into: Bill, dice: random.Random, line: Line | None = None) -> Planted:
    line = line or dice.choice(into.lines)
    into.lines.remove(line)
    return Planted("missing line", "line_items", into.origin, into, line.origin)


def _repeat_line(into: Bill, dice: random.Random) -> Planted:
    line = dice.choice(into.lines)
    again = Line(dict(line.values), line.origin)
    into.lines.insert(dice.randint(0, len(into.lines)), again)
    return Planted("line twice", "line_items", into.origin, into, None, again)


def _add_line(into: Bill, dice: random.Random) -> Planted:
    price = Decimal("17.35")
    extra = Line({"description": "Call-out fee", "quantity": Decimal(3), "unit_price": price,
                  "amount": price * 3})  # fmt: skip
    into.lines.insert(dice.randint(0, len(into.lines)), extra)
    return Planted("extra line", "line_items", into.origin, into, None, extra)


def _next(bill: Bill, dice: random.Random) -> Value | None:
    number = bill.values["invoice_number"]
    return _one_digit(number, dice) if number else None


def _twins(bill: Bill, dice: random.Random) -> Iterator[tuple[str, Bill, Bill]]:
    """Two invoices of one supplier that say nearly the same."""
    day, number = bill.values["invoice_date"], _next(bill, dice)
    if bill.values["supplier"] is None or not isinstance(day, date):
        return
    later = day + timedelta(days=7)
    if number:
        yield "date and number", bill, bill.like(invoice_number=number, invoice_date=later)
        yield "number", bill, bill.like(invoice_number=number)
    yield (
        "date, and no number",
        bill.like(invoice_number=None),
        bill.like(invoice_number=None, invoice_date=later),
    )


def _nearly_the_same(book: str, known: Sequence[Bill]) -> Iterator[Case]:
    dice = random.Random(f"{book} twins")  # noqa: S311
    for at in _some(range(len(known)), dice):
        for what, one, other in _twins(known[at], dice):
            both = [*known[:at], one, *known[at + 1 :], other]
            kind = f"similar invoices (other {what})"

            yield Case(kind, book, *_copies(both))

            for gone in (one, other):
                left, right = _copies(both)
                planted = replace(_drop(gone, right), kind=f"one of two {kind} missing")
                yield Case(planted.kind, book, left, right, (planted,))

            left, right = _copies(both)
            into = next(two for two in right if two.origin is other)
            if changed := _change("", "total", _one_cent, into, None, dice):
                planted = replace(changed, kind=f"one cent in one of two {kind}")
                yield Case(planted.kind, book, left, right, (planted,))

            # Each file has another one of the two.
            left, right = _copies(both)
            _drop(one, right)
            right[-1].origin = None
            left.remove(other)
            kind = f"another one of two {kind} in each file"
            yield Case(
                kind,
                book,
                left,
                right,
                (
                    Planted(kind, "invoice", one, None),
                    Planted(kind, "invoice", None, right[-1]),
                ),
            )


def _several(book: str, known: Sequence[Bill], dice: random.Random) -> Case:
    """Two to six at once, in a file with another order that writes its values differently."""
    left, right = _copies(known)
    planted: list[Planted] = []
    changed: set[tuple[int, str]] = set()
    for _ in range(dice.randint(2, 6)):
        into = dice.choice(right)
        of_lines = bool(into.lines) and dice.random() < 0.4
        kind, name, change = dice.choice(OF_LINES if of_lines else OF_INVOICES)
        line = dice.choice(into.lines) if of_lines else None
        spot = (id(line or into), name)
        # A second change to the same value could undo the first. An invoice with another number
        # and another supplier, date or total is another invoice.
        if spot in changed or (name == "invoice_number" and len(changed) > 0):
            continue
        if any(each == "invoice_number" for _, each in changed):
            continue
        if one := _change(kind, name, change, into, line, dice):
            changed.add(spot)
            planted.append(one)
    untouched = [one for one in right if not any(each.right is one for each in planted)]
    if len(untouched) > 1:
        gone, again = dice.sample(untouched, 2)
        assert gone.origin  # noqa: S101 - every one is a copy
        planted.append(_drop(gone.origin, right))
        if dice.random() < 0.3:
            planted.append(_repeat(again, right))
    extra = _stranger(known[0])
    right.append(extra)
    planted.append(Planted("extra invoice", "invoice", None, extra))
    _shuffle(right, dice)
    writes = dice.choice(tuple(WRITTEN))
    return Case("several at once", book, left, right, tuple(planted), writes)


# --- What must not be reported -------------------------------------------------------------------


def _shuffle(right: list[Bill], dice: random.Random) -> None:
    dice.shuffle(right)
    for one in right:
        dice.shuffle(one.lines)


def _harmless(book: str, known: Sequence[Bill]) -> Iterator[Case]:
    dice = random.Random(f"{book} harmless")  # noqa: S311
    yield Case("nothing changed", book, *_copies(known))
    for _ in range(MOST):
        left, right = _copies(known)
        dice.shuffle(right)
        yield Case("invoices in another order", book, left, right)
        left, right = _copies(known)
        for one in right:
            dice.shuffle(one.lines)
        yield Case("lines in another order", book, left, right)
    for writes in WRITTEN:
        if writes != "plain":
            yield Case(f"written differently: {writes}", book, *_copies(known), writes=writes)
    for how, change in NUMBER_WRITTEN.items():
        left, right = _copies(known)
        for one in right:
            if number := one.values["invoice_number"]:
                one.values["invoice_number"] = change(str(number))
        # Only where it makes two numbers the same, nobody could tell them apart.
        numbers = [one.values["invoice_number"] for one in right if one.values["invoice_number"]]
        if len(set(numbers)) == len(numbers):
            yield Case(f"invoice number {how}", book, left, right)
    left, right = _copies([*known, known[0].like()])
    yield Case("the same invoice twice in both files", book, left, right)


def _without_letters(number: str) -> str:
    return "".join(sign for sign in number if not sign.isalpha()).strip(" -/")


NUMBER_WRITTEN: dict[str, Callable[[str], str]] = {
    "in small letters": str.lower,
    "with spaces": lambda number: number.replace("-", " ").replace("/", " "),
    "without its letters": _without_letters,
    "after the word Invoice": lambda number: f"Invoice {number}",
}


# --- Writing the files ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Writing:
    """How a file writes numbers and dates. They are read back by the code that reads real files."""

    amount: Callable[[Decimal], str]
    day: str
    mark: values.Mark = "."
    loud: bool = False


def _comma(value: Decimal) -> str:
    return f"{value:,f}".translate(str.maketrans(",.", ".,"))


def _short(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _long(value: Decimal) -> str:
    """With a zero more than needed."""
    whole, _, cents = f"{value:f}".partition(".")
    return f"{whole}.{cents}0"


WRITTEN = {
    "plain": Writing(lambda value: f"{value:f}", "%Y-%m-%d"),
    "1.234,50 and 14.03.2026": Writing(_comma, "%d.%m.%Y", ","),
    "1,234.50 and 14 March 2026": Writing(lambda value: f"{value:,f}", "%d %B %Y"),
    "1234.5 and Mar 14, 2026": Writing(_short, "%b %d, %Y"),
    "names in capitals": Writing(_long, "%Y-%m-%d", loud=True),
}


@dataclass(frozen=True)
class Shape:
    """What kind of file the right one is, and which fields it has."""

    is_sheet: bool
    header: tuple[str, ...] = HEADER
    line: tuple[str, ...] = LINE

    def has(self, where: str) -> bool:
        name = where.removeprefix("line_items.")
        if name != where or where == "line_items":
            return bool(self.line) and (where == "line_items" or name in self.line)
        return where == "invoice" or where in self.header


PDF = Shape(is_sheet=False)
SHAPES = {
    "a PDF": PDF,
    "a sheet with a row for each line": Shape(
        is_sheet=True,
        header=("invoice_number", "invoice_date", "supplier", "currency", "tax", "total"),
        line=("description", "quantity", "amount"),
    ),
    "a sheet with a row for each invoice": Shape(
        is_sheet=True,
        header=("invoice_number", "invoice_date", "supplier", "total"),
        line=(),
    ),
}


def write(
    known: Sequence[Bill],
    shape: Shape = PDF,
    writes: str = "plain",
    is_sure: Callable[[Bill | Line, str], bool] = lambda holder, name: True,
) -> DocumentResult:
    """The result of a perfect reading. `is_sure` says which values are confirmed."""
    row = 1

    def place(name: str, page: int) -> Any:
        if shape.is_sheet:
            column = chr(ord("A") + [*HEADER, *LINE].index(name))
            return CellPlace(sheet="Invoices", cell=f"{column}{row}")
        return PagePlace(page=page, box=Box(left=0.1, top=0.1, right=0.2, bottom=0.2))

    def one(holder: Bill | Line, name: str, page: int, has: bool) -> Any:
        value = holder.values[name] if has else None
        # An empty cell has a place. A column that isn't there has none, and nor has a blank page.
        where = place(name, page) if value is not None or (shape.is_sheet and has) else None
        text = None if value is None else _written(value, name, WRITTEN[writes])
        return _value(name, text, writes, where, is_sure(holder, name))

    invoices = []
    for page, bill in enumerate(known, start=1):
        row += 1
        made: dict[str, Any] = {
            name: one(bill, name, page, name in shape.header) for name in HEADER
        }
        lines = []
        for line in bill.lines if shape.line else ():
            lines.append(
                LineItem(**{name: one(line, name, page, name in shape.line) for name in LINE})
            )
            row += 1
        made["line_items"] = tuple(lines) or EmptyValue(
            reason="not_printed", printed=None, label=None, place=None, checks=(SURE,)
        )
        invoices.append(Invoice(**made, pages=() if shape.is_sheet else (page,)))
    return DocumentResult(schema_version=1, invoices=tuple(invoices))


def _written(value: Value, name: str, writing: Writing) -> str:
    if isinstance(value, Decimal):
        return writing.amount(value)
    if isinstance(value, date):
        return value.strftime(writing.day)
    if writing.loud and name != "currency":
        return value.upper().replace(", ", " ").replace(" ", "  ")
    return value


@lru_cache(maxsize=100_000)
def _value(name: str, text: str | None, writes: str, place: Place | None, is_sure: bool) -> Any:
    """Most values are the same in every case, so each is only made once."""
    checks = (SURE if is_sure else DOUBTFUL,)
    if text is None:
        return EmptyValue(
            reason="not_printed", printed=None, label=None, place=place, checks=checks
        )
    meant: Value = text
    if name in NUMBERS:
        meant = values.amount(text, WRITTEN[writes].mark)
    elif name == "invoice_date":
        meant = values.day(text, "dmy")
    return PrintedValue[Any](printed=text, value=meant, label=None, place=place, checks=checks)
