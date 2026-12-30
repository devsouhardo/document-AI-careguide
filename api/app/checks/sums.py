"""Checks that an invoice's own numbers add up. Nothing here corrects a number.

Only printed values count. A sum that can't be made is `not_checked`. When one doesn't come out,
every number in it is flagged, because any of them may be the wrong one.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations
from typing import Any

from app.checks import labels
from app.schema.result import LINE, Check, EmptyValue, Extra, Invoice, LineItem, PrintedValue

# For amounts that were each rounded. Never a share of the amount, which would hide mistakes.
CENT = Decimal("0.01")
NAMES = frozenset({"line_adds_up", "lines_add_up", "total_adds_up"})
# More discounts and charges than this would let almost any total come out.
MOST_EXTRAS = 4


@dataclass(frozen=True)
class Sum:
    """An amount that changes the total, but has no field of its own, such as shipping."""

    kind: labels.Extra
    value: Decimal

    @property
    def change(self) -> Decimal:
        # A discount is printed with or without a minus.
        return -abs(self.value) if self.kind == "discount" else self.value


def check(invoice: Invoice, extras: Sequence[Sum] = ()) -> Invoice:
    lines = invoice.line_items
    if isinstance(lines, tuple):
        lines = tuple(_multiplied(line) for line in lines)
    # Kept with the invoice, because the sums are checked again when a person changes a value.
    kept = tuple(Extra(kind=extra.kind, value=extra.value) for extra in extras)
    checked = invoice.model_copy(update={"line_items": lines, "extras": kept})
    changes = _changes(extras)
    return _total(_lines(checked, changes), changes)


def check_again(invoice: Invoice) -> Invoice:
    """The same checks, after a value has changed."""

    def cleared(value: Any) -> Any:
        if not isinstance(value, PrintedValue | EmptyValue):
            return value
        others = tuple(
            one.model_copy(update={"result": "fail"}) if one.name == "smaller_value" else one
            for one in value.checks
            if one.name not in NAMES
        )
        return value.model_copy(update={"checks": others})

    update: dict[str, Any] = {
        name: cleared(getattr(invoice, name)) for name in ("subtotal", "tax", "total")
    }
    if isinstance(invoice.line_items, tuple):
        update["line_items"] = tuple(
            line.model_copy(update={name: cleared(getattr(line, name)) for name in LINE})
            for line in invoice.line_items
        )
    extras = [Sum(extra.kind, extra.value) for extra in invoice.extras]
    return check(invoice.model_copy(update=update), extras)


def _multiplied(line: LineItem) -> LineItem:
    """Quantity times unit price is the amount."""
    if not isinstance(line.amount, PrintedValue):
        return line
    quantity, price, amount = _number(line.quantity), _number(line.unit_price), line.amount.value
    if quantity is None or price is None:
        missing = "quantity" if quantity is None else "unit price"
        note = _not_checked("line_adds_up", f"The line has no {missing} to work it out with")
        return line.model_copy(update={"amount": _with(line.amount, note)})
    if _near(quantity * price, amount):
        # It says nothing about the other two: swapped, they give the same amount.
        return line.model_copy(update={"amount": _with(line.amount, _pass("line_adds_up"))})
    made = _like(quantity * price, amount)
    note = _fail(
        "line_adds_up",
        f"{_printed(line.quantity)} times {_printed(line.unit_price)} is {made}, "
        f"not {line.amount.printed}",
    )
    names = ("quantity", "unit_price", "amount")
    return line.model_copy(update={name: _with(getattr(line, name), note) for name in names})


def _lines(invoice: Invoice, changes: Sequence[Decimal]) -> Invoice:
    """The lines add up to the subtotal, or to the total when no subtotal is printed."""
    lines = invoice.line_items
    subtotal, tax, total = (
        _number(getattr(invoice, name)) for name in ("subtotal", "tax", "total")
    )
    name = "total" if subtotal is None else "subtotal"
    goal = getattr(invoice, name)
    if not isinstance(lines, tuple) or not isinstance(goal, PrintedValue):
        return invoice
    if name == "total" and _is_lost(invoice.subtotal):
        note = _not_checked("lines_add_up", "The subtotal couldn't be read")
        return invoice.model_copy(update={name: _with(goal, note)})
    amounts = [_number(line.amount) for line in lines]
    added = sum((one for one in amounts if one is not None), Decimal(0))
    slack = _slack(lines)
    if subtotal is not None:
        # Lines may show prices with tax, and then come to the total instead.
        fits = _any_near(added, changes, subtotal, slack) or (
            total is not None and _any_near(added, changes, total)
        )
    else:
        fits = _any_near(added, changes, goal.value, slack) or (
            tax is not None and _any_near(added + tax, changes, goal.value)
        )
    if any(isinstance(line.amount, EmptyValue) and _is_lost(line.amount) for line in lines) or (
        None in amounts and not fits
    ):
        note = _not_checked("lines_add_up", "A line has no amount, so they can't be added up")
        return invoice.model_copy(update={name: _with(goal, note)})
    if fits:
        # One printed number can't be both sides of the sum.
        apart = all(getattr(line.amount, "place", None) != goal.place for line in lines)
        good = _pass("lines_add_up", confirms=apart)
        return _noted(invoice, {name: good}, good)
    return _noted(
        invoice,
        {
            name: _fail(
                "lines_add_up",
                f"The lines add up to {_like(added, goal.value)}, not {goal.printed}",
            )
        },
        _fail("lines_add_up", f"The lines don't add up to the {name}"),
    )


def _total(invoice: Invoice, changes: Sequence[Decimal]) -> Invoice:
    """Subtotal and tax, with charges and discounts, make the total."""
    if not isinstance(invoice.total, PrintedValue):
        return invoice
    subtotal, tax, total = _number(invoice.subtotal), _number(invoice.tax), invoice.total.value
    if subtotal is None or _is_lost(invoice.tax):
        note = _not_checked("total_adds_up", "There is no subtotal and tax to add up")
        return invoice.model_copy(update={"total": _with(invoice.total, note)})
    if _any_near(subtotal + (tax or 0), changes, total):
        note = _pass("total_adds_up")
        # With a further tax as a charge, each of the two would be only a part of the tax. After a
        # discount, the smaller number can be the real total.
        if tax and min(changes) >= 0 and _near(subtotal + tax, total):
            whole = invoice.model_copy(update={"total": _with(invoice.total, note)})
            return _without_rivals(whole)
    elif tax and _any_near(subtotal, changes, total):
        # Prices with tax. But a subtotal read as the total looks the same, so it proves nothing.
        note = _pass("total_adds_up", "It adds up if the tax is already in the subtotal", False)
    else:
        names = ("subtotal", "total") if tax is None else ("subtotal", "tax", "total")
        parts = " + ".join(_printed(getattr(invoice, name)) for name in names[:-1])
        made = _like(subtotal + (tax or 0), total)
        says = f"{parts} is {made}, not" if tax is not None else f"The subtotal is {parts}, not"
        note = _fail("total_adds_up", f"{says} {invoice.total.printed}")
        return _noted(invoice, dict.fromkeys(names, note))
    return invoice.model_copy(update={"total": _with(invoice.total, note)})


def _without_rivals(invoice: Invoice) -> Invoice:
    """A smaller number with a fitting label is no doubt when these three make each other: a table
    by tax rate has a `Total` and a `VAT amount` of its own. A larger one stays a doubt, because it
    can be the total with a tip or the shipping."""
    return invoice.model_copy(
        update={
            name: value.model_copy(
                update={
                    "checks": tuple(
                        one.model_copy(update={"result": "not_checked"})
                        if one.name == "smaller_value"
                        else one
                        for one in value.checks
                    )
                }
            )
            for name in ("subtotal", "tax", "total")
            if isinstance(value := getattr(invoice, name), PrintedValue)
        }
    )


# --- Small parts -------------------------------------------------------------------------------


def _number(value: Any) -> Decimal | None:
    """Only what is printed. A value we worked out can't prove another."""
    if not isinstance(value, PrintedValue):
        return None
    number: Decimal = value.value
    return number


def _is_lost(value: Any) -> bool:
    """Something may be printed there that we don't know."""
    return isinstance(value, EmptyValue) and value.reason != "not_printed"


def _changes(extras: Iterable[Sum]) -> list[Decimal]:
    """What any choice of the charges and discounts adds. Some may be in the subtotal already."""
    some = [extra.change for extra in extras][:MOST_EXTRAS]
    sizes = range(len(some) + 1)
    return sorted(
        {sum(chosen, Decimal(0)) for size in sizes for chosen in combinations(some, size)}
    )


def _near(one: Decimal, other: Decimal) -> bool:
    return abs(one - other) <= CENT


def _any_near(
    base: Decimal, changes: Sequence[Decimal], goal: Decimal, slack: Decimal = CENT
) -> bool:
    return any(abs(base + change - goal) <= slack for change in changes)


def _slack(lines: Sequence[LineItem]) -> Decimal:
    """How far the sum of the lines may be off. When every amount is exactly quantity times
    price, nothing was rounded, and a cent too much is a wrong digit."""
    for line in lines:
        quantity, price, amount = (
            _number(one) for one in (line.quantity, line.unit_price, line.amount)
        )
        if quantity is None or price is None or quantity * price != amount:
            return CENT
    return Decimal(0)


def _noted(invoice: Invoice, notes: dict[str, Check], lines: Check | None = None) -> Invoice:
    update: dict[str, Any] = {
        name: _with(getattr(invoice, name), note) for name, note in notes.items()
    }
    if lines and isinstance(invoice.line_items, tuple):
        update["line_items"] = tuple(
            line.model_copy(update={"amount": _with(line.amount, lines)})
            if isinstance(line.amount, PrintedValue)
            else line
            for line in invoice.line_items
        )
    return invoice.model_copy(update=update)


def _with(value: Any, note: Check) -> Any:
    return value.model_copy(update={"checks": (*value.checks, note)})


def _printed(value: Any) -> str:
    return " ".join(str(value.printed).split())


def _like(number: Decimal, other: Decimal) -> str:
    """With as many decimals as the printed one, or more when it needs them."""
    places = max(-int(one.as_tuple().exponent) for one in (other, number.normalize(), Decimal(0)))
    # `372.6` in a spreadsheet stands for 372.60.
    return f"{number:.{2 if places == 1 else places}f}"


def _pass(name: str, detail: str | None = None, confirms: bool = True) -> Check:
    return Check(name=name, result="pass", confirms=confirms, detail=detail)


def _fail(name: str, detail: str) -> Check:
    return Check(name=name, result="fail", confirms=True, detail=detail)


def _not_checked(name: str, detail: str) -> Check:
    return Check(name=name, result="not_checked", confirms=True, detail=detail)
