"""Whether an amount such as `3.250` was rightly read as 3,250.

One page can say too little: its amounts look like thousands, and only another page, or a person,
says that the currency has three decimals. Then it can also be a bit over 3."""

from decimal import Decimal
from typing import Any

from app.checks.labels import SUMS
from app.extraction import values
from app.schema.result import Check, Invoice, PrintedValue

NAME = "thousandths"


def check(invoice: Invoice, text: str = "") -> Invoice:
    """`text` is that of all pages, for a currency that nobody could read from them yet."""
    currency = getattr(invoice.currency, "value", None)
    if currency is None and not values.names_thousandths(text.split()):
        return invoice
    lines = invoice.line_items if isinstance(invoice.line_items, tuple) else ()
    amounts = [getattr(invoice, name) for name in SUMS] + [line.amount for line in lines]
    mark = values.decimal_mark(
        one.printed
        for one in amounts
        # What a person typed has a point, whatever the page has.
        if isinstance(one, PrintedValue) and one.printed and not one.decision
    )
    is_open = currency is None or currency in values.THOUSANDTHS
    detail = f"{currency or 'The currency'} has three decimals, so this can be much less"

    def judged(value: Any) -> Any:
        if not isinstance(value, PrintedValue):
            return value
        checks = tuple(one for one in value.checks if one.name != NAME)
        if is_open and _is_doubtful(value, mark):
            checks += (Check(name=NAME, result="fail", confirms=False, detail=detail),)
        return value if checks == value.checks else value.model_copy(update={"checks": checks})

    changed: dict[str, Any] = {name: judged(getattr(invoice, name)) for name in SUMS}
    if lines:
        changed["line_items"] = tuple(
            line.model_copy(
                update={name: judged(getattr(line, name)) for name in ("unit_price", "amount")}
            )
            for line in lines
        )
    return invoice.model_copy(update=changed)


def _is_doubtful(value: PrintedValue[Decimal], mark: values.Mark | None) -> bool:
    """Whether the numbers of all pages together don't say that these are thousands."""
    if value.decision or not values.is_thousands(value.printed or "") or abs(value.value) < 1000:
        return False
    try:
        return values.amount(value.printed or "", mark) != value.value
    except values.Unclear:
        return True
