"""The amounts, dates and IDs in an answer in someone's own words.

Nothing here knows a task, nor whether what it finds is right.
"""

import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_LINK = re.compile(r"https?://[^\s)>\]\"'|]+")
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_FILE = re.compile(r"[\w-]+\.(?:pdf|xlsx?|csv|jpe?g|png|tiff?)\b", re.I)
_INVOICE = re.compile(r"\b[A-Z]{1,5}\d*-\d[\w-]*", re.I)
_SHA = re.compile(r"\b[0-9a-f]{64}\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_YEAR_MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
_DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?:,? (\d{{4}}))?\b", re.I)
_MONTH_FIRST = re.compile(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (\d{{4}})\b)?", re.I)
_MONTH_ONLY = re.compile(rf"\b{_MONTH},? (\d{{4}})\b", re.I)
_SLASHES = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# "US$" and "us dollars" end in one of these.
CURRENCIES = {
    "USD": r"\$|\busd|\bus dollars?|\bdollars?",
    "EUR": r"€|\beur|\beuros?",
    "GBP": r"£|\bgbp|\bpounds?",
}
_CURRENCY = rf"(?:{'|'.join(CURRENCIES.values())})(?!\w)"
_BEFORE = re.compile(rf"(?:{'|'.join(CURRENCIES.values())})\s?$", re.I)
_AFTER = re.compile(rf"^\s?{_CURRENCY}", re.I)
# Whole numbers below this can count things, so an answer may work them out itself.
COUNTS = 100


def plain(text: str) -> str:
    """Without marks for bold and code, and with ordinary dashes, spaces and apostrophes."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[‐‑‒–—−]", "-", text).replace("’", "'").replace("‘", "'")  # noqa: RUF001
    return re.sub(r"\*+|`|(?<!\w)_+|_+(?!\w)", "", text)


# "About 13,600" is meant to be another number than the exact one.
_ABOUT = re.compile(
    r"(?:\b(?:about|around|roughly|approximately|approx\.?|nearly|almost|over|under|circa|ca\.?|some|"
    r"more than|less than|close to)|[~≈])\s?(?:us)?[$€£]?\s?$",
    re.I,
)


@dataclass(frozen=True)
class Number:
    printed: str
    # Every way to understand it, because 1,250 can be two numbers.
    values: frozenset[Decimal]
    is_money: bool
    is_about: bool


@dataclass
class Facts:
    """What can be checked letter by letter."""

    links: set[str] = field(default_factory=set)
    ids: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)
    invoices: set[str] = field(default_factory=set)
    # Year, month and day. 0 for a part that isn't said.
    dates: set[tuple[int, int, int]] = field(default_factory=set)
    # Those of them with a year, and in a form that can't mean another day.
    clear_dates: set[tuple[int, int, int]] = field(default_factory=set)
    numbers: list[Number] = field(default_factory=list)

    @property
    def amounts(self) -> set[Decimal]:
        return {value for one in self.numbers for value in one.values}


def facts(text: str) -> Facts:
    """Everything of that kind in a text. What is recognised is taken out, so that the parts of a
    date aren't numbers as well."""
    found = Facts()
    # Names with a number in them.
    text = re.sub(r"\b(?:sha|utf)-?\d+\b", " ", plain(text), flags=re.I)

    def take(pattern: re.Pattern[str], keep: Any) -> None:
        nonlocal text

        def one(match: re.Match[str]) -> str:
            return "\0" if keep(match) is not False else match[0]

        text = pattern.sub(one, text)

    def day(year: Any, month: Any, number: Any, *, clear: bool = True) -> bool:
        parts = (int(year or 0), int(month), int(number or 0))
        if not (1 <= parts[1] <= 12 and parts[2] <= 31):
            return False
        found.dates.add(parts)
        if clear and all(parts):
            found.clear_dates.add(parts)
        return True

    def either(match: re.Match[str]) -> bool:
        """03/04/2026 can be two dates. Both count as said."""
        first, second = int(match[1]), int(match[2])
        said = [
            day(match[3], one, two, clear=False) for one, two in ((first, second), (second, first))
        ]
        return any(said)

    take(_LINK, lambda match: found.links.add(match[0].rstrip(".,;:!?")))
    take(_UUID, lambda match: found.ids.add(match[0].lower()))
    take(_SHA, lambda match: found.ids.add(match[0]))
    take(_FILE, lambda match: found.files.add(match[0].lower()))
    take(_ISO, lambda match: day(match[1], match[2], match[3]))
    take(_INVOICE, lambda match: found.invoices.add(match[0].upper()))
    take(_YEAR_MONTH, lambda match: day(match[1], match[2], 0))
    take(_DAY_FIRST, lambda match: day(match[3], _month(match[2]), match[1]))
    take(_MONTH_FIRST, lambda match: day(match[3], _month(match[1]), match[2]))
    take(_MONTH_ONLY, lambda match: day(match[2], _month(match[1]), 0))
    take(_SLASHES, either)
    # The numbers of a list.
    text = re.sub(r"(?m)^\s*(?:#+\s*)?\d{1,3}[.)]\s", " ", text)
    for match in _NUMBER.finditer(text):
        # Anyone can work out a percentage.
        if re.match(r"\s?(?:%|percent\b)", text[match.end() :]):
            continue
        before, after = text[: match.start()][-20:], text[match.end() :][:20]
        money = bool(_BEFORE.search(before) or _AFTER.search(after))
        about = bool(_ABOUT.search(before) or re.match(r"\s?(?:k|m|thousand|million)\b", after))
        found.numbers.append(Number(match[0], readings(match[0]), money, about))
    return found


def _month(name: str) -> int:
    return MONTHS.index(name[:3].lower()) + 1


def readings(printed: str) -> frozenset[Decimal]:
    """1,250.00 is one number. 1,250 is 1250 or 1.25, because nobody says which comma it is."""
    marks = [char for char in printed if char in ".,"]
    digits = re.sub(r"[.,]", "", printed)
    if not marks:
        return frozenset({Decimal(digits)})
    decimals = len(printed) - max(printed.rfind("."), printed.rfind(",")) - 1
    as_decimal = Decimal(digits).scaleb(-decimals)
    if len(marks) > 1 and len(set(marks)) == 1:
        return frozenset({Decimal(digits)})
    if len(marks) == 1 and decimals == 3:
        return frozenset({Decimal(digits), as_decimal})
    return frozenset({as_decimal})


# --- What an agent was told --------------------------------------------------------------------

# A box on a page has numbers that nobody means, and the notice has no facts.
_NOT_FACTS = ("found_at", "notice")


def _leaves(found: Any) -> Iterator[Any]:
    if isinstance(found, dict):
        for name, one in found.items():
            if name not in _NOT_FACTS:
                yield from _leaves(one)
    elif isinstance(found, list):
        for one in found:
            yield from _leaves(one)
    elif found is not None and not isinstance(found, bool):
        yield found


def told(texts: Iterable[str]) -> Facts:
    """Everything in these texts. Those of our tools are JSON, others are words."""
    every = Facts()
    for text in texts:
        try:
            leaves = [str(one) for one in _leaves(json.loads(text))]
        except ValueError:
            leaves = [text]
        for leaf in leaves:
            one = facts(leaf)
            for name in ("links", "ids", "files", "invoices", "dates", "clear_dates"):
                getattr(every, name).update(getattr(one, name))
            every.numbers += one.numbers
    return every


def mentions(text: str, value: str) -> bool:
    """Whether a text says this amount, date or name, however it writes it."""
    found = facts(text)
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return Decimal(value) in found.amounts
    if _ISO.fullmatch(value):
        when = date.fromisoformat(value)
        return any(
            (month, day) == (when.month, when.day) and year in (0, when.year)
            for year, month, day in found.dates
        )
    return re.sub(r"\W+", " ", value).casefold() in re.sub(r"\W+", " ", plain(text)).casefold()


# --- Sentences ----------------------------------------------------------------------------------


def sentences(text: str) -> list[str]:
    """Also each line of a list or table."""
    parts = re.split(r"\n+|(?<=[.!?;])\s+(?=\S)", plain(text))
    return [part.strip() for part in parts if re.search(r"\w", part)]
