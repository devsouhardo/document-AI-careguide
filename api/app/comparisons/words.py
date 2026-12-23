"""When two texts say the same, although they are written differently."""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

# Printed before a number, and no part of it.
NUMBER_WORDS = frozenset({"inv", "invoice", "no", "nr", "number"})
PARTS = re.compile(r"\d+|[^\W\d_]+")


def _folded(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@lru_cache(maxsize=50_000)
def plain(text: str) -> str:
    """Without case, spaces and punctuation, except where they can change a number: `1.5 m` is not
    `15 m`, and `-5` is not `5`."""
    text = _folded(text)
    kept = []
    for at, letter in enumerate(text):
        before, after = text[at - 1 : at], text[at + 1 : at + 2]
        if unicodedata.category(letter)[0] in "PZC" and letter != "%":
            between = before.isdigit() and after.isdigit()
            # `.5` is not `5`, and `-.5` is not `.5`.
            point = letter in ".," and after.isdigit() and not before.isalnum()
            figure = after.isdigit() or (after in (".", ",") and text[at + 2 : at + 3].isdigit())
            minus = letter in "-\N{EN DASH}" and before in ("", " ") and figure
            if not between and not point and not minus:
                continue
        kept.append(letter)
    return "".join(kept) or text


@dataclass(frozen=True)
class Number:
    """An invoice number, and the looser forms of it."""

    exact: str
    # Without words and leading zeros: `INV-001` and `1` are both `1`.
    parts: tuple[str, ...]
    # Without any letters, and without anything between the digits.
    shorter: frozenset[tuple[str, ...]]
    # The ones that it already is. Only then does a longer number fit it, so `A-1` fits `1`, and
    # `B-1` does too, but they don't fit each other.
    already: frozenset[tuple[str, ...]]
    # Every letter that is printed, also in words such as `INV`.
    letters: str

    def like(self, other: Number) -> bool:
        return bool(
            self.exact == other.exact
            or (self.parts and self.parts == other.parts)
            or self.shorter & other.already
            or self.already & other.shorter
        )

    def has_other_letters(self, other: Number) -> bool:
        """`INV-1` and `Invoice 1` may be one number, but two confirmed ones that say different
        things are never taken for the same."""
        return bool(self.letters and other.letters and self.letters != other.letters)


@lru_cache(maxsize=50_000)
def number(text: str) -> Number:
    exact = _folded(text)
    printed = PARTS.findall(exact)
    letters = "".join(part for part in printed if not part.isdigit())
    raw = [part for part in printed if part not in NUMBER_WORDS]
    parts = tuple(part.lstrip("0") or "0" if part.isdigit() else part for part in raw)
    digits = tuple(part for part in parts if part.isdigit())
    shorter, already = set(), set()
    if digits:
        bare, joined = ("digits", *digits), ("joined", "".join(raw))
        shorter |= {bare, joined}
        # `INV-1` isn't short: it would fit `CR-1`.
        if not letters:
            already.add(bare)
        if len(printed) == len(raw) == len(PARTS.findall("".join(raw))):
            already.add(joined)
    return Number(exact, parts, frozenset(shorter), frozenset(already), letters)
