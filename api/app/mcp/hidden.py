"""Characters that a person can't see, but an AI reads. A document can hide a whole message in them,
or show its text in another order than it is written."""

import unicodedata
from typing import Any

SHOWN_AS = "\ufffd"

_JOINERS = "\u200b\u200c\u200d"
_MARKS_OF_DIRECTION = "\u200e\u200f\u061c"
# Unicode calls these letters or marks, but they show nothing. The last is the empty Braille cell.
_BLANK = set("\u034f\u115f\u1160\u17b4\u17b5\u2065\u3164\uffa0\u2800")
# Unicode calls these invisible, but they are signs around Arabic, Syriac and Kaithi numbers.
_SIGNS = set(
    "\u0600\u0601\u0602\u0603\u0604\u0605\u06dd\u070f\u0890\u0891\u08e2\U000110bd\U000110cd"
)


def replace(text: str, by: str = SHOWN_AS) -> str:
    """The text with `by` for each hidden character, except those that its language needs: one
    joiner or variant after a letter that can have it, and one mark of direction in Arabic or
    Hebrew text. Several in a row are never needed, and that is how a message is hidden."""
    if text.isascii() and text.isprintable():
        return text
    leftward = any(unicodedata.bidirectional(char) in ("R", "AL") for char in text)
    found: list[str] = []
    before = ""
    for char in text:
        if not _is_hidden(char):
            needed = True
        elif char in _MARKS_OF_DIRECTION:
            needed = leftward and not _is_hidden(before)
        elif char in _JOINERS:
            # A joined emoji can have its variant first.
            needed = _takes_more(before) or before == "\ufe0f"
        elif _is_variant(char):
            needed = _takes_more(before) or (char == "\ufe0f" and before in tuple("0123456789#*©®"))
        else:
            needed = False
        found.append(char if needed else by)
        before = char
    return "".join(found)


def replace_all(found: Any) -> Any:
    """The same for every text in an answer."""
    if isinstance(found, str):
        return replace(found)
    if isinstance(found, dict):
        return {name: replace_all(one) for name, one in found.items()}
    return [replace_all(one) for one in found] if isinstance(found, list) else found


def _is_variant(char: str) -> bool:
    return (
        "\ufe00" <= char <= "\ufe0f"
        or "\U000e0100" <= char <= "\U000e01ef"
        or char in "\u180b\u180c\u180d\u180f"
    )


def _is_hidden(char: str) -> bool:
    if not char or char in "\n\r\t" or char in _SIGNS:
        return False
    return (
        unicodedata.category(char) in ("Cc", "Cf")
        or char in _BLANK
        or _is_variant(char)
        # Tags, and what is reserved beside them.
        or "\U000e0000" <= char <= "\U000e0fff"
        or "\ufff0" <= char <= "\ufff8"
    )


def _takes_more(char: str) -> bool:
    """Whether this is a letter, vowel sign or emoji of the kind that joiners and variants follow.
    Latin, Greek and Cyrillic letters have none."""
    return (
        char >= "\u0590"
        and char != SHOWN_AS
        and not _is_hidden(char)
        and unicodedata.category(char)[0] in "LMS"
    )
