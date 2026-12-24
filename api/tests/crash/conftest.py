from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app import worker
from app.db import Connection
from app.jobs import limits
from tests.crash.look import Seen, counted, look, tries
from tests.crash.stage import Kept, Stage, add_file


@dataclass(frozen=True)
class Whole:
    """How a file ends when nothing goes wrong."""

    seen: Seen
    paid: Counter[str]
    counted: dict[str, int]
    tries: dict[tuple[str, int | None], int]
    askers: set[str]


@pytest.fixture(autouse=True)
def short_naps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "NAP", timedelta(milliseconds=20))


@pytest.fixture(autouse=True)
def always_noon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Midnight is far away for every test. Shortly before it, a pause until tomorrow is a short
    one, and nobody is told about it."""
    now = datetime.now(UTC)
    noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(limits, "GOOGLE", timezone(noon - now))


@pytest.fixture(scope="session", autouse=True)
def close_connections() -> Iterator[None]:
    yield
    Kept.clear()


@pytest.fixture
def stage(monkeypatch: pytest.MonkeyPatch) -> Stage:
    return Stage(monkeypatch)


# Each file is read without a stop only once in each test process.
_whole: dict[str, Whole] = {}


@pytest.fixture
def uninterrupted(db: Connection) -> Callable[[str], Whole]:
    def read(name: str) -> Whole:
        if name not in _whole:
            with pytest.MonkeyPatch.context() as patch:
                stage = Stage(patch)
                document = add_file(db, name)
                stage.run()
                _whole[name] = Whole(
                    look(db, document), stage.paid, counted(db), tries(db), stage.askers
                )
        return _whole[name]

    return read
