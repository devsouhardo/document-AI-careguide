"""Reads the exact text, word positions and picture of a digital PDF page. See docs/files.md."""

import ctypes
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from app.files.page import PageContent, UnreadableFile, Word
from app.files.pictures import webp
from app.schema.result import Box

# Enough to read small print, and a ceiling on memory however large the page claims to be.
DOTS_PER_POINT = 200 / 72
LONGEST_SIDE = 2200

# PDFium answers in whole device units, so ask on a grid finer than any screen.
GRID = 1_000_000

type Point = tuple[float, float]


def count_pages(path: Path) -> int:
    with _open(path) as document:
        return len(document)


def read_page(path: Path, number: int) -> PageContent:
    """Read one page, counting from 1. The file is closed again, so memory doesn't add up."""
    with _open(path) as document:
        try:
            page = document[number - 1]
        except pdfium.PdfiumError as error:
            raise UnreadableFile("This page is damaged") from error
        try:
            width, height = page.get_size()
            if not (0 < width < math.inf and 0 < height < math.inf):
                raise UnreadableFile("This page has no size")
            text, words = _read_words(page)
            return PageContent(
                text=text,
                words=words,
                width=width,
                height=height,
                image=_draw(page, max(width, height)),
            )
        finally:
            page.close()


@contextmanager
def _open(path: Path) -> Iterator[pdfium.PdfDocument]:
    try:
        document = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        if error.err_code == raw.FPDF_ERR_PASSWORD:
            raise UnreadableFile("This file is locked with a password") from error
        raise UnreadableFile("This file is damaged, or isn't a PDF") from error
    try:
        # Draws what people typed into form fields, which viewers show too.
        document.init_forms()
        yield document
    finally:
        document.close()


def _draw(page: pdfium.PdfPage, longest: float) -> bytes:
    bitmap = page.render(scale=min(DOTS_PER_POINT, LONGEST_SIDE / longest))
    try:
        return webp(bitmap.to_pil().convert("RGB"))
    finally:
        bitmap.close()


def _read_words(page: pdfium.PdfPage) -> tuple[str, tuple[Word, ...]]:
    """Return the text, one line for each printed line, and its words with their places."""
    to_fraction = _page_to_fraction(page)
    lines: list[list[Word]] = [[]]
    letters: list[str] = []
    corners: list[Point] = []

    def end_word() -> None:
        box = _box(corners)
        # A word outside the visible page can't be seen or pointed at, so it isn't on the page.
        if letters and box:
            lines[-1].append(Word(text="".join(letters), box=box))
        letters.clear()
        corners.clear()

    text_page = page.get_textpage()
    try:
        for index in range(text_page.count_chars()):
            letter = _letter(text_page, index)
            if letter.isspace():
                end_word()
                if letter == "\n" and lines[-1]:
                    lines.append([])
            elif letter:
                letters.append(letter)
                left, bottom, right, top = text_page.get_charbox(index, loose=True)
                corners += [to_fraction(left, bottom), to_fraction(right, top)]
        end_word()
    finally:
        text_page.close()
    text = "\n".join(" ".join(word.text for word in line) for line in lines if line)
    return text, tuple(word for line in lines for word in line)


def _letter(text_page: pdfium.PdfTextPage, index: int) -> str:
    """One character, or nothing for a code that isn't one. Postgres can't store a NUL."""
    if raw.FPDFText_IsHyphen(text_page, index) == 1:
        return "-"
    code = raw.FPDFText_GetUnicode(text_page, index)
    if code in (0xFFFE, 0xFFFF) or 0xD800 <= code <= 0xDFFF:
        return ""
    letter = chr(code)
    return letter if letter.isprintable() or letter.isspace() else ""


def _page_to_fraction(page: pdfium.PdfPage) -> Callable[[float, float], Point]:
    """Map PDF points to fractions of the page as displayed, with its rotation and crop."""

    def device(x: float, y: float) -> Point:
        across, down = ctypes.c_int(), ctypes.c_int()
        raw.FPDF_PageToDevice(page, 0, 0, GRID, GRID, 0, x, y, across, down)
        return across.value / GRID, down.value / GRID

    # The mapping is linear, so three points describe all of it. 100 points apart keeps it exact.
    (x0, y0), (x1, y1), (x2, y2) = device(0, 0), device(100, 0), device(0, 100)

    def to_fraction(x: float, y: float) -> Point:
        return (
            x0 + (x1 - x0) * x / 100 + (x2 - x0) * y / 100,
            y0 + (y1 - y0) * x / 100 + (y2 - y0) * y / 100,
        )

    return to_fraction


def _box(corners: list[Point]) -> Box | None:
    """The smallest box around these corners, cut to the page. None when nothing is left."""
    if not corners:
        return None
    across = [min(max(x, 0.0), 1.0) for x, _ in corners]
    down = [min(max(y, 0.0), 1.0) for _, y in corners]
    if min(across) >= max(across) or min(down) >= max(down):
        return None
    return Box(left=min(across), top=min(down), right=max(across), bottom=max(down))
