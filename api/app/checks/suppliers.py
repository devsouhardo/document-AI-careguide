"""Whether the page shows exactly this supplier's name, so that one answer can settle the same name
on several invoices of a file.

A name is found on a page whatever its case and the marks around it, which is right for finding it
and too loose here. So this compares it with the page's own words, letter by letter. Only white
space doesn't count: where a line ends is the page's layout, and no part of the name.
"""

from typing import Any

from app.checks.evidence import WORD_GAP, Evidence, gap
from app.extraction import values
from app.schema.result import Box, Check, PagePlace, PrintedValue

NAME = "as_printed"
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
        is_name = not any(letter.isdigit() or letter == "@" for letter in text)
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
