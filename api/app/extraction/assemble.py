"""Turns everything that was read from a file's pages into one result."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.extraction import reread
from app.extraction.grouping import Choice, Part, group
from app.extraction.interpret import read_page
from app.extraction.reply import PageReply
from app.files.page import Word
from app.schema.result import DocumentResult


@dataclass(frozen=True)
class ReadPage:
    """One page, and what the AI copied from it."""

    number: int
    text: str
    words: Sequence[Word]
    reply: PageReply
    # What other models read, when its checks failed.
    others: tuple[PageReply, ...] = ()


def assemble(
    pages: Sequence[ReadPage], choices: Mapping[int, Choice] | None = None
) -> DocumentResult:
    parts = []
    for page in pages:
        settled = reread.settle(page.reply, page.others, page.words, page.number)
        found = read_page(settled.reply, page.words, page.number)
        parts += [
            Part(
                page=page.number,
                invoice=one.invoice,
                columns=copied.columns,
                text=page.text,
                extras=one.extras,
                checks=(one.rows,),
                agreed=agreed,
            )
            for copied, one, agreed in zip(
                settled.reply.invoices, found, settled.agreed, strict=True
            )
        ]
    return DocumentResult(schema_version=1, invoices=tuple(group(parts, choices)))
