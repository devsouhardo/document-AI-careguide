"""Finds where copied text is on the page, using the words the page itself gave."""

import unicodedata
from collections.abc import Sequence
from math import hypot

from app.files.page import Word
from app.schema.result import Box

EDGES = "$€£¥₹:;,.()[]*#\"'"


def _squash(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


class Places:
    """The words of one page, ready to be searched."""

    def __init__(self, words: Sequence[Word]) -> None:
        self._words = [(squashed, word.box) for word in words if (squashed := _squash(word.text))]

    def find(self, text: str) -> list[Box]:
        """Every place that shows this text. Spaces, and signs around it, don't matter."""
        target = _squash(text)
        core = target.strip(EDGES)
        if not core:
            return [box for word, box in self._words if target and target in word]
        found = []
        for start in range(len(self._words)):
            joined = ""
            for end in range(start, len(self._words)):
                joined += self._words[end][0]
                if joined.strip(EDGES) == core:
                    # Leave out a sign that stands on its own before the text.
                    if self._words[start][0].strip(EDGES) and self._words[end][0].strip(EDGES):
                        found.append(around([box for _, box in self._words[start : end + 1]]))
                    break
                if len(joined) > len(target) + len(EDGES):
                    break
        return found


def around(boxes: Sequence[Box]) -> Box:
    return Box(
        left=min(box.left for box in boxes),
        top=min(box.top for box in boxes),
        right=max(box.right for box in boxes),
        bottom=max(box.bottom for box in boxes),
    )


def nearest(labels: Sequence[Box], options: Sequence[Box]) -> Box | None:
    """The option a reader would link to the label: beside it on the right, or just below."""
    if len(options) == 1:
        return options[0]
    if not options or not labels:
        return None
    return min(options, key=lambda option: min(_distance(label, option) for label in labels))


def _distance(label: Box, option: Box) -> float:
    across = max(0.0, option.left - label.right, label.left - option.right)
    down = max(0.0, option.top - label.bottom, label.top - option.bottom)
    # Labels come before their values, so looking left or up is a last resort.
    before = option.right <= label.left or option.bottom <= label.top
    return hypot(across, down * 3) + (2 if before else 0)


def overlap(one: Box, other: Box) -> bool:
    across = one.left <= other.right and other.left <= one.right
    return across and one.top <= other.bottom and other.top <= one.bottom


def same_row(row: Box, option: Box) -> bool:
    middle = (option.top + option.bottom) / 2
    return row.top <= middle <= row.bottom


def under(heading: Sequence[Box], options: Sequence[Box]) -> Box | None:
    """The option whose edge or middle lines up best with a column heading."""
    if len(options) == 1:
        return options[0]
    if not options or not heading:
        return None

    def off(box: Box) -> float:
        return min(
            min(
                abs(box.left - head.left),
                abs(box.right - head.right),
                abs((box.left + box.right) - (head.left + head.right)) / 2,
            )
            for head in heading
        )

    return min(options, key=off)
