"""Compares two separate readings of a scan: what the AI read in the picture, and what OCR read.

The AI never sees the OCR text, so a digit that one of them misreads shows up as a difference.
"""

from collections.abc import Iterable, Sequence

from app.files.page import Word
from app.schema.result import Check

NAME = "two_readings"
# Below this, OCR is wrong often enough that agreeing with it proves little.
LEAST_SURE = 0.8
# Sums prove the digits of an amount. Nothing on the page proves the digits of these, so on a scan
# they need two readings that agree, and OCR must be surer than elsewhere.
CERTAIN = 0.95
UNPROVEN = ("invoice_number", "invoice_date")


def agree(printed: str, words: Sequence[Word]) -> Check:
    """Both read the same text here. These are OCR's words for it."""
    sure = min((word.confidence or 0.0 for word in words), default=0.0)
    if sure < LEAST_SURE:
        return _fail(f"The AI and OCR both read {_short(printed)}, but OCR is only {sure:.0%} sure")
    # It says that the text was read right, not that it is the right text for this field.
    return Check(name=NAME, result="pass", confirms=False, detail=None)


def proven(checks: Iterable[Check], words: Sequence[Word]) -> tuple[Check, ...]:
    """A label shows that this is the right place. It doesn't show that the digits are right, so
    it only counts when OCR is certain of them. `agree` compares them with what the AI read."""
    if words and all((word.confidence or 0.0) >= CERTAIN for word in words):
        return tuple(checks)
    return tuple(check.model_copy(update={"confirms": False}) for check in checks)


def differ(printed: str, seen: str | None) -> Check:
    """OCR has something else at this spot, or nothing."""
    if seen is None:
        return _fail(f"The AI read {_short(printed)}, but OCR didn't find that here")
    return _fail(f"The AI read {_short(printed)}, but OCR read {_short(seen)}")


def _fail(detail: str) -> Check:
    return Check(name=NAME, result="fail", confirms=False, detail=detail)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else f"{text[:59]}…"
