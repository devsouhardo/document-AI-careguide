"""Turns printed text into a value, or says that it could mean more than one thing."""

import re
import unicodedata
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import Literal

type Mark = Literal[".", ","]


class Unclear(Exception):
    """The text can be read, but doesn't have exactly one meaning."""


SIGN = r"(?:[A-Z]{3}|US\$|[A-Z]{1,2}\$|Rs\.?|RM|Rp\.?|kr\.?|zł|[$€£¥₹₩₺₫฿])"
NUMBER = re.compile(
    rf"^(?:{SIGN}(?![A-Za-z])\s*)?(-?)\s*(?:{SIGN}\s*)?([\d.,' ]*\d)\s*(-?)\s*(?:{SIGN})?$"
)
GROUPED = {
    ".": re.compile(r"^[1-9]\d{0,2}(?:,\d{2,3})*,\d{3}(?:\.\d+)?$|^\d+(?:\.\d+)?$"),
    ",": re.compile(r"^[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?$|^\d+(?:,\d+)?$"),
}


def _digits(text: str) -> tuple[bool, str] | None:
    """Take off the sign and currency. None when this isn't a single number."""
    plain = unicodedata.normalize("NFKC", text).replace("\u2212", "-").strip()
    negative = plain.startswith("(") and plain.endswith(")")
    found = NUMBER.match(plain[1:-1].strip() if negative else plain)
    if not found:
        return None
    before, digits, after = found.groups()
    # A space or apostrophe can only separate thousands: `1 234,50`, `1'234.50`.
    if re.search(r"[' ]", digits) and not re.fullmatch(
        r"\d{1,3}(?:[' ]\d{3})+(?:[.,]\d+)?", digits
    ):
        return None
    return negative or bool(before or after), re.sub(r"[' ]", "", digits)


def _readings(digits: str) -> dict[Mark, Decimal]:
    """What the digits mean with a point, and with a comma, as the decimal mark."""
    found: dict[Mark, Decimal] = {}
    if GROUPED["."].match(digits):
        found["."] = Decimal(digits.replace(",", ""))
    if GROUPED[","].match(digits):
        found[","] = Decimal(digits.replace(".", "").replace(",", "."))
    return found


def decimal_mark(texts: Iterable[str]) -> Mark | None:
    """The mark a document uses, when its unambiguous numbers all agree."""
    marks: set[Mark] = set()
    for text in texts:
        number = _digits(text)
        readings = _readings(number[1]) if number else {}
        if len(readings) == 1:
            marks |= readings.keys()
    return marks.pop() if len(marks) == 1 else None


def letters(text: str) -> set[str]:
    """`Total(KWD)` has the words `Total` and `KWD`, and `K.D.` is `KD`."""
    plain = unicodedata.normalize("NFKC", text)
    return {part for one in (plain, plain.replace(".", "")) for part in LETTERS.findall(one)}


LETTERS = re.compile(r"[^\W\d_]+")
GROUPS = re.compile(r"[1-9]\d{0,2}(?:([.,])\d{3})")
# Their coins are thousandths, so `3.250` can be a price.
THOUSANDTHS = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
ALSO_THOUSANDTHS = {"BD", "JD", "KD", "LD", "RO", "DT", "DINAR", "DINARS", "RIAL", "RIALS", "FILS"}


def names_thousandths(page: Iterable[str]) -> bool:
    """Whether these words name a currency with three decimals. Arabic letters are those of most of
    their countries."""
    return any(
        part.upper() in THOUSANDTHS | ALSO_THOUSANDTHS or re.search("[\u0600-\u06ff]", part)
        for part in chain.from_iterable(map(letters, page))
    )


def money_mark(texts: Iterable[str], page: Iterable[str]) -> Mark | None:
    """The decimal mark of a receipt that prints no decimals, such as `38.000` and `63.000`.

    Money has two decimals or none, so when its amounts all end in three digits, those are
    thousands. One amount alone is too little to see that. `texts` holds amounts and sums only,
    because a quantity or a price for one unit can have three decimals."""
    numbers = [number[1] for text in texts if (number := _digits(text))]
    if any(len(_readings(one)) == 1 for one in numbers):
        return None
    signs = [found[1] for one in numbers if (found := GROUPS.fullmatch(one))]
    if len(signs) < 2 or len(set(signs)) != 1:
        return None
    if names_thousandths(page):
        return None
    return "," if signs[0] == "." else "."


# Not `2 dozen` or `10 x12`, which are more than the number says.
UNIT = re.compile(
    r"(.*\d)\s+(?!(?:x\d[a-z0-9]*|x|k|m|c|mil|dz|dzn|doz|dozens?|gross|hundreds?|thousands?|millions?)\.?$)"
    r"[a-z][a-z0-9]{0,9}\.?",
    re.IGNORECASE,
)


def quantity(text: str, mark: Mark | None = None) -> Decimal:
    """A number that may have its unit behind it, such as `20 H87` or `3 pcs`."""
    plain = text.strip()
    found = UNIT.fullmatch(plain)
    return amount(found[1] if found else plain, mark)


def amount(text: str, mark: Mark | None = None) -> Decimal:
    """`1.234` is 1,234 or 1.234. Only the document's other numbers can say which."""
    number = _digits(text)
    readings = _readings(number[1]) if number else {}
    if mark in readings:
        value = readings[mark]
    elif len(set(readings.values())) == 1:
        value = next(iter(readings.values()))
    else:
        raise Unclear
    return -value if number and number[0] else value


MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}
WEEKDAY = re.compile(r"^(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\b[\s,.]*")
TIME = re.compile(
    r"[\s,T]+(?:at\s+)?\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?\s*$", re.IGNORECASE
)


type Order = Literal["dmy", "mdy", "ymd"]


def day(text: str, usual: Order | None = None) -> date:
    """`14/03/2026` can only be March. `03/04/2026` is March or April, so it is unclear, unless
    the document's other dates show its usual order."""
    possible = _days(text)
    if len(set(possible.values())) == 1:
        return next(iter(possible.values()))
    if usual in possible:
        return possible[usual]
    raise Unclear


def is_day(text: str) -> bool:
    """Whether this is a date, even when it is unclear which."""
    return bool(_days(text))


def date_order(texts: Iterable[str]) -> Order | None:
    """The order a document uses, when its unambiguous dates all agree."""
    orders: set[Order] = set()
    for text in texts:
        possible = _days(text)
        if len(possible) == 1 and re.fullmatch(r"\d+\D\d+\D\d+", text.strip()):
            orders |= possible.keys()
    return orders.pop() if len(orders) == 1 else None


def _days(text: str) -> dict[Order, date]:
    """What the text means in each order that makes sense."""
    plain = TIME.sub("", unicodedata.normalize("NFKC", text).strip()).lower()
    parts = re.split(r"[\s./,\-]+", WEEKDAY.sub("", plain).strip(" .,"))
    parts = [re.sub(r"^(\d{1,2})(?:st|nd|rd|th)$", r"\1", part) for part in parts if part != "of"]
    if len(parts) == 1:
        # 14Mar2026
        parts = re.findall(r"\d+|[a-z]+", parts[0]) if re.search("[a-z]", parts[0]) else parts
    if len(parts) != 3:
        return {}
    orders: tuple[Order, ...] = ("dmy", "mdy", "ymd")
    return {order: found for order in orders if (found := _in_order(parts, order))}


def _in_order(parts: list[str], order: str) -> date | None:
    named = dict(zip(order, parts, strict=True))
    year, month, number = named["y"], named["m"], named["d"]
    if order == "ymd" and len(year) != 4:
        return None
    if not (year.isdecimal() and len(year) in (2, 4) and number.isdecimal() and len(number) <= 2):
        return None
    if not (month in MONTHS or (month.isdecimal() and len(month) <= 2)):
        return None
    try:
        full = int(year) if len(year) == 4 else 2000 + int(year)
        return date(full, MONTHS.get(month) or int(month), int(number))
    except ValueError:
        return None


# Signs that stand for one currency. `$`, `¥` and `kr` are used by several, so they are unclear.
SIGNS = {
    "€": "EUR", "£": "GBP", "₹": "INR", "₩": "KRW", "₺": "TRY", "₫": "VND", "฿": "THB",
    "US$": "USD", "A$": "AUD", "C$": "CAD", "CA$": "CAD", "AU$": "AUD", "NZ$": "NZD", "HK$": "HKD",
    "S$": "SGD", "R$": "BRL", "RM": "MYR", "ZŁ": "PLN", "RP": "IDR",
}  # fmt: skip
CODES = frozenset(
    "AED ARS AUD BDT BGN BHD BRL CAD CHF CLP CNY COP CZK DKK EGP EUR GBP GHS HKD HUF IDR ILS INR "
    "IQD ISK JOD JPY KES KRW KWD LKR LYD MAD MXN MYR NGN NOK NPR NZD OMR PEN PHP PKR PLN QAR RON "
    "RSD RUB SAR SEK SGD THB TND TRY TWD UAH UGX USD UYU VND ZAR".split()
)


def is_thousands(text: str) -> bool:
    """`3.250`, which is 3,250, or a bit over 3 in a currency with three decimals."""
    number = _digits(text)
    return bool(number and GROUPS.fullmatch(number[1]))


def currency(text: str) -> str:
    plain = unicodedata.normalize("NFKC", text).upper().strip(" .:()")
    codes: set[str] = set(re.findall(r"[A-Z]{3}", plain)) & CODES
    if len(codes) == 1:
        return codes.pop()
    if plain in SIGNS:
        return SIGNS[plain]
    raise Unclear


def words(text: str) -> str:
    return " ".join(text.split())
