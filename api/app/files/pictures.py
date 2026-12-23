"""Reads JPG, PNG and TIFF files: how many pages they have, and the picture of each."""

import io
import math
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps

from app.files.page import PageContent, UnreadableFile

# The pictures we make are 200 dots per inch. Points are 72.
POINTS_PER_DOT = 72 / 200
# About a page at 230 dots per inch. An area, not a side, so that a long receipt stays readable.
MOST_DOTS = 5_000_000
# WebP can't hold more on one side.
LONGEST_SIDE = 16_000


def count_pages(path: Path) -> int:
    with _open(path) as picture:
        return getattr(picture, "n_frames", 1)


def read_page(path: Path, number: int) -> PageContent:
    """The picture of one page, counting from 1. It has no words until OCR reads it."""
    with _open(path) as picture:
        try:
            picture.seek(number - 1)
            # A phone saves a turned photo as it is, with a note that says how to turn it.
            upright = plain(ImageOps.exif_transpose(picture))
        except (EOFError, OSError, SyntaxError, ValueError) as error:
            raise UnreadableFile("This page is damaged") from error
    scale = min(1, math.sqrt(MOST_DOTS / math.prod(upright.size)), LONGEST_SIDE / max(upright.size))
    if scale < 1:
        width, height = (max(1, int(side * scale)) for side in upright.size)
        upright = upright.resize((width, height), Image.Resampling.LANCZOS)
    return PageContent(
        text="",
        words=(),
        width=upright.width * POINTS_PER_DOT,
        height=upright.height * POINTS_PER_DOT,
        image=webp(upright),
    )


def plain(picture: Image.Image) -> Image.Image:
    """Colours only. Anything see-through is shown on white, as a viewer does."""
    if picture.mode.startswith("I"):
        # 16 bits of grey. Converting directly would turn nearly everything white.
        picture = picture.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    if "A" in picture.getbands() or "transparency" in picture.info:
        picture = picture.convert("RGBA")
        paper = Image.new("RGBA", picture.size, "white")
        picture = Image.alpha_composite(paper, picture)
    return picture.convert("RGB")


def webp(picture: Image.Image) -> bytes:
    file = io.BytesIO()
    picture.save(file, "WEBP", quality=85)
    return file.getvalue()


def is_blank(image: bytes) -> bool:
    """Whether every dot has nearly the same colour, so there is nothing to read."""
    darkest, lightest = Image.open(io.BytesIO(image)).convert("L").getextrema()
    return bool(lightest - darkest < 16)  # type: ignore[operator]


@contextmanager
def _open(path: Path) -> Iterator[Image.Image]:
    try:
        picture = Image.open(path, formats=("JPEG", "PNG", "TIFF"))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise UnreadableFile("This file is damaged, or isn't a picture") from error
    with picture:
        yield picture
