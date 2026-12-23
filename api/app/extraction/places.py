"""Finds where copied text is on the page, using the words the page itself gave."""

import unicodedata
from collections.abc import Iterator, Sequence
from difflib import SequenceMatcher
from itertools import pairwise
from math import hypot
from statistics import median

from app.files.page import Word
from app.schema.result import Box

EDGES = "$€£¥₹:;,.()[]*#\"'"


def _squash(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


class Places:
    """The words of one page, ready to be searched."""

    def __init__(self, words: Sequence[Word]) -> None:
        self.words = words
        self.slope = _slope(words)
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

    def within(self, box: Box) -> list[Word]:
        """The words whose middle is inside this box."""
        return [word for word in self.words if _inside(box, word.box)]

    def same_row(self, row: Box, option: Box) -> bool:
        """Whether both are on one printed row, which goes up or down a little on a tilted scan."""
        return abs(self.drop(row, option)) <= (row.bottom - row.top) / 2

    def drop(self, one: Box, other: Box) -> float:
        """How far below the row of one box the other is, from middle to middle."""
        across = (other.left + other.right - one.left - one.right) / 2
        return (other.top + other.bottom - one.top - one.bottom) / 2 - across * self.slope

    def similar(self, text: str, labels: Sequence[Box], row: Box | None) -> tuple[str, Box] | None:
        """What stands where this text should be: something much like it, or beside its label."""
        target = _squash(text)
        best, found = 0.6, None
        for shown, box in self._runs(len(text.split())):
            near = min((_distance(label, box) for label in labels), default=1.0) < 0.3
            if not self.same_row(row, box) if row else labels and not near:
                continue
            likeness = SequenceMatcher(None, target, _squash(shown), autojunk=False).ratio()
            likeness += 0.3 if near else 0
            if likeness > best and _digits(shown) == _digits(text):
                best, found = likeness, (shown, box)
        return found

    def _runs(self, length: int) -> Iterator[tuple[str, Box]]:
        """Every few words that follow each other, about as many as the text has."""
        for size in range(max(1, length - 1), length + 2) if length > 1 else (1,):
            for start in range(len(self.words) - size + 1):
                words = self.words[start : start + size]
                yield " ".join(word.text for word in words), around([word.box for word in words])


def _digits(text: str) -> bool:
    return any(letter.isdigit() for letter in text)


def _inside(box: Box, other: Box) -> bool:
    across, down = (other.left + other.right) / 2, (other.top + other.bottom) / 2
    return box.left <= across <= box.right and box.top <= down <= box.bottom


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


def _slope(words: Sequence[Word]) -> float:
    """How far a printed row drops from one side of the page to the other, from words that follow
    each other on a row. Zero for a digital page, which is never tilted."""
    steps = []
    for one, after in pairwise(words):
        across = after.box.left - one.box.right
        down = (after.box.top + after.box.bottom - one.box.top - one.box.bottom) / 2
        height = min(one.box.bottom - one.box.top, after.box.bottom - after.box.top)
        if one.confidence is not None and across > 0 and abs(down) < height / 2:
            # From middle to middle, so that long words count for the distance they cover.
            steps.append(
                down
                / (
                    across
                    + (one.box.right - one.box.left) / 2
                    + (after.box.right - after.box.left) / 2
                )
            )
    return median(steps) if len(steps) >= 5 else 0.0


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
