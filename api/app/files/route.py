"""Decides whether a page's own text can be trusted, or OCR has to read its picture."""

import io
from collections.abc import Sequence
from typing import NamedTuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from app.files.page import PageContent, Source, Word

# Pages with their own text leave at most half of their ink outside its words: lines, logos and
# coloured tables. A scan with only a printed footer leaves nearly all of it.
MOST_INK_OUTSIDE = 0.75
MOST_GARBLED = 0.05
# A picture this large is a scan, and any text behind it is somebody else's earlier reading.
MOST_PICTURE = 0.5
# Half the size is enough to see ink, and four times quicker.
SHRINK = 2
CONTRAST = 60


class Route(NamedTuple):
    source: Source
    # In plain words, kept with the page.
    why: str


def choose(page: PageContent) -> Route:
    ink = _ink(page.image)
    if not page.words:
        if ink.getbbox() is None:
            return Route("digital", "The page is empty")
        return Route("ocr", "The page has no text of its own")
    if page.garbled > MOST_GARBLED:
        return Route("ocr", "The page's own text is garbled")
    if page.picture > MOST_PICTURE:
        return Route("ocr", "A picture covers the page, so the text behind it can't be trusted")
    if _outside(ink, page.words) > MOST_INK_OUTSIDE:
        return Route("ocr", "Most of what is printed is missing from the page's own text")
    return Route("digital", "The page has its own text")


DISAGREES = Route("ocr", "The AI saw an amount that isn't in the page's own text")


def _ink(image: bytes) -> Image.Image:
    """White wherever light meets dark, whatever the colours. Flat areas stay black."""
    picture = Image.open(io.BytesIO(image)).convert("L")
    small = picture.resize(
        (max(3, picture.width // SHRINK), max(3, picture.height // SHRINK)),
        Image.Resampling.BILINEAR,
    )
    edges = ImageChops.subtract(
        small.filter(ImageFilter.MaxFilter(3)), small.filter(ImageFilter.MinFilter(3))
    )
    return edges.point(lambda level: 255 if level > CONTRAST else 0)


def _outside(ink: Image.Image, words: Sequence[Word]) -> float:
    """The share of the ink that isn't under any word."""
    everything = ink.histogram()[255]
    left = ink.copy()
    draw = ImageDraw.Draw(left)
    for word in words:
        box = word.box
        corners = (
            int(box.left * ink.width),
            int(box.top * ink.height),
            int(box.right * ink.width) + 1,
            int(box.bottom * ink.height) + 1,
        )
        draw.rectangle(corners, fill=0)
    return left.histogram()[255] / everything if everything else 0.0
