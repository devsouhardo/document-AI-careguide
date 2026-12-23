"""Combines known invoices into mixed files and counts how they are grouped. See README.md."""

import json
import random
import sys
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from itertools import permutations
from pathlib import Path

from evals import run as evals
from evals.files import LabelledFile
from evals.grouping.pieces import FILE, Piece, draw

from app.checks import coverage
from app.checks.coverage import SeenPage
from app.extraction.assemble import ReadPage, parts_of
from app.extraction.assemble import join as together
from app.extraction.grouping import Part
from app.extraction.reply import PageReply
from app.files.page import Word
from app.schema.result import HEADER, LINE, DocumentResult, Invoice
from app.settings import ROOT

FOLDER = Path(__file__).parent
SAVED = FOLDER / "counts.json"
SOURCE = LabelledFile(
    set="grouping",
    file=str(FILE.relative_to(ROOT)),
    layout="careguide",
    kind="digital",
    real="no",
    source="careguide",
    original="",
)
LONGER, SHUFFLED = 200, 60
CAUSED = {
    "pages_joined",
    "same_on_every_page",
    "lines_add_up",
    "total_adds_up",
    "every_row_used",
    "required",
}


@dataclass
class Count:
    files: int = 0
    invoices: int = 0
    right: int = 0
    # Of those, how many were marked as doubtful all the same.
    right_flagged: int = 0
    joined: int = 0
    split: int = 0
    # Wrong groupings where no check failed on an invoice it touches.
    not_flagged: int = 0
    pages: int = 0
    pages_lost: int = 0


def read_pieces(ask: bool = False) -> dict[int, ReadPage]:
    """Every page as the AI really read it. A page looks the same to it in any file."""
    pages = evals.read([SOURCE])
    if ask:
        print(evals.ask_missing(pages), "AI calls")
    found = {}
    for page in pages:
        reply = PageReply.model_validate_json(json.loads(page.saved.read_text())["text"])
        found[page.number] = ReadPage(page.number, page.content.text, page.content.words, reply)
    return found


# --- The mixed files ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Mixed:
    kind: str
    pieces: tuple[Piece, ...]
    # Which piece each page of the file belongs to, and which page of `pieces.pdf` it is.
    pages: tuple[tuple[int, int], ...]


def mixed_files(pieces: Sequence[Piece]) -> Iterator[Mixed]:
    """Every piece after every other, then longer files, then files with their pages mixed up."""
    dice = random.Random(33)  # noqa: S311 - the same files every time

    def join(kind: str, chosen: Sequence[Piece]) -> Mixed:
        pages = [(index, page) for index, piece in enumerate(chosen) for page in piece.pages]
        return Mixed(kind, tuple(chosen), tuple(pages))

    for pair in permutations(pieces, 2):
        yield join("two after each other", pair)
    for _ in range(LONGER):
        yield join("three to seven", dice.sample(pieces, dice.randint(3, 7)))
    for _ in range(SHUFFLED):
        whole = join("pages out of order", dice.sample(pieces, dice.randint(2, 5)))
        yield replace(whole, pages=tuple(dice.sample(whole.pages, len(whole.pages))))


# --- Counting ----------------------------------------------------------------------------------


class Pages:
    """The pages that were read. Each is checked once for each place it can have in a file."""

    def __init__(self) -> None:
        self.read = read_pieces()
        self.parts: dict[tuple[int, int], list[Part]] = {}

    def at(self, place: int, page: int) -> list[Part]:
        if (place, page) not in self.parts:
            self.parts[place, page] = parts_of(replace(self.read[page], number=place))
        return self.parts[place, page]


def count(file: Mixed, pages: Pages, into: Count) -> list[str]:
    """Add one file, and return its wrong groupings that nobody would look for."""
    numbered = list(enumerate(file.pages, start=1))
    result = together([part for at, (_, page) in numbered for part in pages.at(at, page)])
    owner = {at: index for at, (index, _) in enumerate(file.pages, start=1)}
    into.files += 1
    into.pages += len(file.pages)
    words = {at: pages.read[page].words for at, (_, page) in numbered}
    into.pages_lost += len(_lost(words, result, file, owner))
    silent = []
    for index, piece in enumerate(file.pieces):
        if not piece.invoices:
            continue
        mine = {at for at, one in owner.items() if one == index}
        into.invoices += piece.invoices
        touching = [one for one in result.invoices if mine & set(one.pages)]
        joined = any(set(one.pages) - mine for one in touching) or len(touching) < piece.invoices
        split = len(touching) > piece.invoices
        if joined or split:
            into.joined += joined
            into.split += split
            if not any(_flagged(one) for one in touching):
                into.not_flagged += 1
                names = " + ".join(one.name for one in file.pieces)
                silent.append(f"{file.kind}: {piece.name} in [{names}]")
        else:
            into.right += piece.invoices
            into.right_flagged += sum(_doubted(one) for one in touching)
    return silent


def _flagged(invoice: Invoice) -> bool:
    """A check failed that a wrong grouping causes, so a person is sent to it. Others, such as an
    unknown label, would be there anyway and prove nothing."""
    values = [getattr(invoice, name) for name in HEADER]
    if isinstance(invoice.line_items, tuple):
        values += [getattr(line, name) for line in invoice.line_items for name in LINE]
    checks = [*invoice.checks, *(check for value in values for check in value.checks)]
    return any(check.result == "fail" and check.name in CAUSED for check in checks)


def _doubted(invoice: Invoice) -> bool:
    return any(one.name == "pages_joined" and one.result == "fail" for one in invoice.checks)


def _lost(
    words: Mapping[int, Sequence[Word]],
    result: DocumentResult,
    file: Mixed,
    owner: Mapping[int, int],
) -> list[int]:
    """Pages of an invoice that are in no invoice, and that no outcome sends a person to."""
    seen = {at: SeenPage(some, is_scan=False, has_text=True) for at, some in words.items()}
    return [
        one.page
        for one in coverage.pages(len(seen), seen, {}, result)
        if one.state == "irrelevant" and file.pieces[owner[one.page]].invoices
    ]


def measure() -> tuple[dict[str, Count], list[str]]:
    pages = Pages()
    counts: dict[str, Count] = {}
    silent = []
    for file in mixed_files(draw()):
        silent += count(file, pages, counts.setdefault(file.kind, Count()))
    return counts, silent


def table(counts: Mapping[str, Count]) -> str:
    rows = [("", *counts)] + [
        (name.replace("_", " "), *(str(getattr(one, name)) for one in counts.values()))
        for name in asdict(Count())
    ]
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([lines[0], "| --- " * len(rows[0]) + "|", *lines[1:]])


def main() -> None:
    if "--ask" in sys.argv:
        draw(FILE)
        read_pieces(ask=True)
    counts, silent = measure()
    print(table(counts))
    for name, times in Counter(silent).most_common():
        print("NOT FLAGGED", times, name)
    if "--save" in sys.argv:
        kept = {kind: asdict(one) for kind, one in counts.items()}
        SAVED.write_text(json.dumps(kept, indent=1) + "\n")


if __name__ == "__main__":
    main()
