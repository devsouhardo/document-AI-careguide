"""Turns everything that was read from a file's pages into one result."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.extraction.grouping import Choice, Part, group
from app.extraction.interpret import with_extras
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


def assemble(
    pages: Sequence[ReadPage], choices: Mapping[int, Choice] | None = None
) -> DocumentResult:
    parts = [
        Part(page.number, invoice, copied.columns, page.text, extras)
        for page in pages
        for copied, (invoice, extras) in zip(
            page.reply.invoices, with_extras(page.reply, page.words, page.number), strict=True
        )
    ]
    return DocumentResult(schema_version=1, invoices=tuple(group(parts, choices)))
