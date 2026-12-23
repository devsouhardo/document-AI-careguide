"""Draws the invoices, receipts and letters that the mixed files are made of. All are invented."""

import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas
from scripts.make_fixtures import FORMAL, PLAIN, Bill, Paper, invoice, letter, made_up, receipt

FILE = Path(__file__).parent / "pieces.pdf"

BARE = replace(PLAIN, numbered=False, named=False)
NAKED = replace(BARE, headed=False)
ALDER = "Alder Stationery Ltd"


@dataclass(frozen=True)
class Piece:
    """Something that stays together in every file: an invoice, or a page with something else."""

    name: str
    # Pages of `pieces.pdf`, in order.
    pages: tuple[int, ...]
    # How many invoices each page shows. Zero for a letter.
    invoices: int = 1


def draw(path: Path | None = None) -> list[Piece]:
    """The same file every time, and what is on its pages. Without a path it isn't kept."""
    dice = random.Random(33)  # noqa: S311 - invented data
    paper = Paper(Canvas(str(path) if path else BytesIO(), pagesize=(612, 792), invariant=1))
    pieces: list[Piece] = []

    def add(name: str, make: Callable[[Bill], object], invoices: int = 1, **fixed: object) -> None:
        first = paper.page + 1
        bill = made_up(dice, len(pieces) + 1, **fixed)  # type: ignore[arg-type]
        make(bill)
        pages = tuple(range(first, paper.page + 1))
        pieces.append(Piece(name, pages, invoices))

    add("one page", lambda bill: invoice(paper, bill))
    add("one page, other layout", lambda bill: invoice(paper, bill, FORMAL))
    for turn in ("first", "second"):
        add(f"same supplier, {turn}", lambda bill: invoice(paper, bill), supplier=ALDER)
    add("no number", lambda bill: invoice(paper, bill), number=None)
    add("same supplier, no number", lambda bill: invoice(paper, bill), number=None, supplier=ALDER)
    add("two pages", lambda bill: invoice(paper, bill, split=(8,)), lines=14)
    add("two pages, other layout", lambda bill: invoice(paper, bill, FORMAL, split=(8,)), lines=14)
    add(
        "two pages, no page numbers",
        lambda bill: invoice(paper, bill, replace(PLAIN, numbered=False), split=(8,)),
        lines=14,
        supplier=ALDER,
    )
    add("two pages, second without a name", lambda bill: invoice(paper, bill, BARE, split=(8,)),
        lines=14)  # fmt: skip
    add("two pages, second with rows only", lambda bill: invoice(paper, bill, NAKED, split=(8,)),
        lines=14, supplier=ALDER)  # fmt: skip
    add("three pages, later ones with rows only",
        lambda bill: invoice(paper, bill, NAKED, split=(8, 16)), lines=20)  # fmt: skip

    def tills(bill: Bill) -> None:
        paper.turn()
        receipt(paper, bill)
        receipt(paper, made_up(dice, 99, number=None, customer=None), y=420)

    def till(bill: Bill) -> None:
        paper.turn()
        receipt(paper, bill)

    add("two receipts on a page", tills, 2, number=None, customer=None)
    add("receipt", till, number=None, customer=None)
    add("receipt from the same supplier", till, number=None, customer=None, supplier=ALDER)
    add("letter", lambda bill: letter(paper), 0)
    paper.finish()
    paper.canvas.save()
    return pieces


if __name__ == "__main__":
    print(*draw(FILE), sep="\n")
