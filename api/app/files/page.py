"""What reading one page gives, whichever way it was read."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.schema.result import Box


class Word(BaseModel):
    """One printed word and where it is on the page as displayed."""

    model_config = ConfigDict(frozen=True)

    text: str
    box: Box


# How word positions are kept in storage: one JSON file for each page.
WORDS = TypeAdapter(tuple[Word, ...])


@dataclass(frozen=True)
class PageContent:
    text: str
    words: tuple[Word, ...]
    # In points, as displayed.
    width: float
    height: float
    # WebP
    image: bytes


class UnreadableFile(Exception):
    """The file or page can't be read, now or later. The message is for the person."""
