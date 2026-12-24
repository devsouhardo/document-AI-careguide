"""Whether the page shows exactly this supplier's name, so that one answer can settle the same name
on several invoices of a file.

A name is found on a page whatever its case and the marks around it, which is right for finding it
and too loose here. So this compares it with the page's own words, letter by letter. Only white
space doesn't count: where a line ends is the page's layout, and no part of the name.
"""

from collections.abc import Sequence
from typing import Any

from app.checks.evidence import WORD_GAP, Evidence, gap
from app.extraction import values
from app.schema.result import Box, Check, PagePlace, PrintedValue

NAME = "as_printed"


def check(page: Evidence, printed: str, box: Box) -> Check:
    """Whether what was read here is the whole name, exactly as the page shows it."""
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
    shown = " ".join(word.text for word in words)
    if values.words(shown) == values.words(printed):
        return Check(name=NAME, result="pass", confirms=False, detail=None)
    short = shown if len(shown) <= 60 else f"{shown[:59]}…"
    return _not_checked(f'The page shows "{short}"' if shown else "The page has no text here")


def _is_beside(page: Evidence, one: Box, other: Box) -> bool:
    return page.places.same_row(one, other) and gap(one, other) <= WORD_GAP * (one.bottom - one.top)


def on_every_page(best: PrintedValue[Any], others: Sequence[PrintedValue[Any]]) -> Any:
    """The supplier of an invoice over several pages, as its first page prints it. A page that
    gives the name in another way, such as in capitals, is no doubt about it, but then it isn't one
    exact name either. What stands around it doesn't count there: `Acme Ltd, continued`."""
    if all(one.value == best.value for one in others):
        return best
    note = _not_checked("Its pages don't all give this name in the same way")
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
