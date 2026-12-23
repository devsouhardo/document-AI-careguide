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
            text, words, garbled = _read_words(page)
            return PageContent(
                text=text,
                words=words,
                width=width,
                height=height,
                image=_draw(page, max(width, height)),
                garbled=garbled,
                picture=_pictures(page),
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


def _pictures(page: pdfium.PdfPage) -> float:
    """The share of the page that pictures cover. A scan may be saved as many strips."""
    left, bottom, right, top = page.get_bbox()
    covered = 0.0
    for picture in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,)):
        x0, y0, x1, y1 = picture.get_bounds()
        across = min(x1, right) - max(x0, left)
        up = min(y1, top) - max(y0, bottom)
        covered += max(0.0, across) * max(0.0, up)
    return min(1.0, covered / ((right - left) * (top - bottom)))


def _read_words(page: pdfium.PdfPage) -> tuple[str, tuple[Word, ...], float]:
    """The text, one line for each printed line, its words with their places, and how much of it
    is garbled."""
    to_fraction = _page_to_fraction(page)
    lines: list[list[Word]] = [[]]
    letters: list[str] = []
    corners: list[Point] = []
    good = bad = 0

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
            elif letter and not _is_invisible(text_page, index):
                nonsense = _is_nonsense(text_page, index, letter)
                bad, good = bad + nonsense, good + (not nonsense)
                letters.append(letter)
                left, bottom, right, top = text_page.get_charbox(index, loose=True)
                corners += [to_fraction(left, bottom), to_fraction(right, top)]
        end_word()
    finally:
        text_page.close()
    text = "\n".join(" ".join(word.text for word in line) for line in lines if line)
    return text, tuple(word for line in lines for word in line), bad / max(1, good + bad)


def _is_invisible(text_page: pdfium.PdfTextPage, index: int) -> bool:
    """Scanners put their own reading behind the picture like this. Nobody can see it."""
    shown = raw.FPDFText_GetTextObject(text_page, index)
    # Spaces that PDFium adds itself belong to no object.
    return bool(shown) and (
        raw.FPDFTextObj_GetTextRenderMode(shown) == raw.FPDF_TEXTRENDERMODE_INVISIBLE
    )


def _is_nonsense(text_page: pdfium.PdfTextPage, index: int, letter: str) -> bool:
    """A letter whose font doesn't say what it means."""
    private = 0xE000 <= ord(letter) <= 0xF8FF or letter == "\ufffd"
    return private or raw.FPDFText_HasUnicodeMapError(text_page, index) == 1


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
