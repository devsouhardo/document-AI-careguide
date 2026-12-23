"""What reading one page gives, whichever way it was read."""

from typing import Literal

from pydantic import Base64Bytes, BaseModel, ConfigDict, TypeAdapter

from app.schema.result import Box

type Source = Literal["digital", "ocr"]


class Word(BaseModel):
    """One printed word and where it is on the page as displayed."""

    model_config = ConfigDict(frozen=True)

    text: str
    box: Box
    # How sure OCR is, from 0 to 1. None for digital text, which is exact.
    confidence: float | None = None


# How word positions are kept in storage: one JSON file for each page.
WORDS = TypeAdapter(tuple[Word, ...])


class PageContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    words: tuple[Word, ...]
    # In points, as displayed.
    width: float
    height: float
    # WebP
    image: bytes
    source: Source = "digital"
    # How good the picture is, from 0 to 1. Only OCR says.
    quality: float | None = None
    # The share of letters that stand for nothing, and of the page that pictures cover.
    garbled: float = 0
    picture: float = 0


class SavedPage(PageContent):
    """The same page as it is kept in storage, where bytes have to be text."""

    image: Base64Bytes


class UnreadableFile(Exception):
    """The file or page can't be read, now or later. The message is for the person."""
