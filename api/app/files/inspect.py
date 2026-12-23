"""Checks what a file really is, before anything is read from it. See docs/files.md."""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from app.files import pdf, pictures, sheets
from app.files.page import PageContent, UnreadableFile

MOST_PAGES = 1000


class Reader(Protocol):
    def count_pages(self, path: Path) -> int: ...
    def read_page(self, path: Path, number: int) -> PageContent: ...


# Each kind of file with pages, and the module that opens it.
READERS: Mapping[str, Reader] = {
    "application/pdf": pdf,
    "image/jpeg": pictures,
    "image/png": pictures,
    "image/tiff": pictures,
}


def inspect(path: Path, content_type: str, most_pages: int = MOST_PAGES) -> int | None:
    """How many pages the file has, or None for a spreadsheet. A file that can't be read says why:
    empty, locked, damaged, too large, or something else than its name says."""
    if path.stat().st_size == 0:
        raise UnreadableFile("This file is empty")
    if content_type in sheets.READERS:
        sheets.check(path, content_type)
        return None
    if content_type not in READERS:
        raise UnreadableFile("This kind of file isn't supported")
    pages = READERS[content_type].count_pages(path)
    if pages == 0:
        raise UnreadableFile("This file is empty. It has no pages")
    if pages > most_pages:
        raise UnreadableFile(f"This file is too large. The most is {most_pages:,} pages")
    return pages


def read_page(path: Path, content_type: str, number: int) -> PageContent:
    return READERS[content_type].read_page(path, number)
