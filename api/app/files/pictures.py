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
# Opening a picture takes 3 bytes for each dot, however small the file is. This is A3 at 600 dots
# per inch. Ours replaces Pillow's own limit, which calls such a picture an attack.
MOST_TO_OPEN = 75_000_000
Image.MAX_IMAGE_PIXELS = None
# WebP can't hold more on one side.
LONGEST_SIDE = 16_000


def count_pages(path: Path) -> int:
    with _open(path) as picture:
        pages: int = getattr(picture, "n_frames", 1)
        if pages == 1:
            # A picture cut short still opens. Find out now, while the whole file can say so.
            _load(picture, "This file is damaged")
        return pages


def read_page(path: Path, number: int) -> PageContent:
    """The picture of one page, counting from 1. It has no words until OCR reads it."""
    with _open(path) as picture:
        try:
            picture.seek(number - 1)
            _load(picture, "This page is damaged")
            # A phone saves a turned photo as it is, with a note that says how to turn it.
            upright = plain(ImageOps.exif_transpose(_smaller(picture)))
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


def _load(picture: Image.Image, damaged: str) -> None:
    if math.prod(picture.size) > MOST_TO_OPEN:
        most = MOST_TO_OPEN // 1_000_000
        raise UnreadableFile(f"This picture is too large. The most is {most} million dots")
    try:
        # A JPEG can be opened at a half, quarter or eighth of its size, which saves most of it.
        scale = min(1, math.sqrt(MOST_DOTS / math.prod(picture.size)))
        picture.draft(None, (int(picture.width * scale), int(picture.height * scale)))
        picture.load()
    except (EOFError, OSError, SyntaxError, ValueError) as error:
        raise UnreadableFile(damaged) from error


def _smaller(picture: Image.Image) -> Image.Image:
    """A large picture at a half or a third of its size and so on, still larger than we need, so
    that what follows doesn't copy all of it."""
    times = int(math.sqrt(math.prod(picture.size) / MOST_DOTS))
    if times < 2 or picture.mode not in ("L", "LA", "RGB", "RGBA", "CMYK"):
        return picture
    small = picture.reduce(times)
    small.getexif().update(picture.getexif())
    return small


def plain(picture: Image.Image) -> Image.Image:
    """Colours only. Anything see-through is shown on white, as a viewer does."""
    if picture.mode.startswith("I"):
        # 16 bits of grey. Converting directly would turn nearly everything white.
        picture = picture.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    if "A" in picture.getbands() or "transparency" in picture.info:
        picture = picture.convert("RGBA")
        paper = Image.new("RGBA", picture.size, "white")
        picture = Image.alpha_composite(paper, picture)
    return picture if picture.mode == "RGB" else picture.convert("RGB")


def webp(picture: Image.Image) -> bytes:
    file = io.BytesIO()
    picture.save(file, "WEBP", quality=85)
    return file.getvalue()


@contextmanager
def _open(path: Path) -> Iterator[Image.Image]:
    try:
        picture = Image.open(path, formats=("JPEG", "PNG", "TIFF"))
    except (OSError, SyntaxError, ValueError) as error:
        raise UnreadableFile("This file is damaged, or isn't a picture") from error
    with picture:
        yield picture
