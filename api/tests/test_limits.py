"""Free limits, with a clock that the tests move."""

import threading
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import results, worker
from app.db import Connection
from app.extraction import gemini
from app.jobs import limits
from app.jobs.limits import Paused
from app.main import app
from app.settings import ROOT, get_settings
from tests.auth import headers
from tests.test_database import add_document
from tests.test_extraction import answer
from tests.test_pdf import upload

MODEL = gemini.MODEL
SAMPLE = (ROOT / "fixtures" / "mixed-15.pdf").read_bytes()


class Clock:
    """Starts two hours before midnight in California."""

    def __init__(self) -> None:
        self.time = datetime(2026, 7, 2, 5, tzinfo=UTC)
        self.lock = threading.Lock()

    def now(self) -> datetime:
        return self.time

    def move_to(self, time: datetime) -> None:
        with self.lock:
            self.time = max(self.time, time)


MIDNIGHT = datetime(2026, 7, 2, 7, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(limits, "now", clock.now)
    monkeypatch.setattr(worker, "NAP", timedelta(milliseconds=20))
    return clock


def allow(monkeypatch: pytest.MonkeyPatch, a_minute: int, a_day: int) -> None:
    every = get_settings().ai_limits
    monkeypatch.setattr(get_settings(), "ai_limits", every | {MODEL: (a_minute, a_day)})


def test_two_workers_never_go_over_a_limit(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    allow(monkeypatch, 5, 40)
    sent: list[datetime] = []
    ready = threading.Barrier(2)

    def work() -> None:
        ready.wait()
        while clock.now() < MIDNIGHT + timedelta(hours=2):
            try:
                sent.append(limits.take_call(MODEL))
            except Paused as pause:
                clock.move_to(pause.until)
            else:
                clock.move_to(clock.now() + timedelta(seconds=3))

    workers = [threading.Thread(target=work) for _ in range(2)]
    for one in workers:
        one.start()
    for one in workers:
        one.join()

    # All of both days is used, and not one more.
    days = Counter(limits.day(time) for time in sent)
    assert (days["2026-07-01"], days["2026-07-02"]) == (40, 40)
    assert max(days.values()) == 40
    for start in sent:
        assert sum(start <= time < start + timedelta(minutes=1) for time in sent) <= 5


def test_a_limit_reached_just_before_midnight_ends_at_that_midnight(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow(monkeypatch, 5, 0)
    # Each look at the clock is a second later, so midnight passes while the call is counted.
    times = (MIDNIGHT + timedelta(seconds=late) for late in range(-1, 9))
    monkeypatch.setattr(limits, "now", lambda: next(times))

    with pytest.raises(Paused) as pause:
        limits.take_call(MODEL)

    assert pause.value.until == MIDNIGHT


@pytest.mark.parametrize(
    ("now", "reset"),
    [
        (datetime(2026, 7, 2, 6, 59, tzinfo=UTC), datetime(2026, 7, 2, 7, tzinfo=UTC)),
        (datetime(2026, 7, 2, 7, tzinfo=UTC), datetime(2026, 7, 3, 7, tzinfo=UTC)),
        (datetime(2026, 12, 23, 12, tzinfo=UTC), datetime(2026, 12, 24, 8, tzinfo=UTC)),
        # The night when the clocks change there.
        (datetime(2026, 11, 1, 7, 30, tzinfo=UTC), datetime(2026, 11, 2, 8, tzinfo=UTC)),
    ],
)
def test_a_day_ends_at_midnight_in_california(clock: Clock, now: datetime, reset: datetime) -> None:
    clock.time = now
    assert limits.tomorrow() == reset


# --- When Google says no ------------------------------------------------------------------------


def test_a_refusal_stops_everyone_for_a_minute(db: Connection, clock: Clock) -> None:
    pause = limits.refused(MODEL, for_today=False)

    assert pause.wait == timedelta(minutes=1)
    with pytest.raises(Paused, match=limits.BUSY):
        limits.take_call(MODEL)
    clock.move_to(pause.until)
    limits.take_call(MODEL)


def test_refusals_that_go_on_mean_the_day_is_over(db: Connection, clock: Clock) -> None:
    for _ in range(limits.REFUSALS):
        pause = limits.refused(MODEL, for_today=False)
        clock.move_to(pause.until - timedelta(seconds=1))
        # A second worker hears the same refusal. That isn't another one.
        assert limits.refused(MODEL, for_today=False).until == pause.until
        clock.move_to(pause.until)

    assert pause.until == MIDNIGHT


def test_an_answer_forgets_earlier_refusals(db: Connection, clock: Clock) -> None:
    for _ in range(limits.REFUSALS * 2):
        pause = limits.refused(MODEL, for_today=False)
        assert pause.wait == timedelta(minutes=1)
        clock.move_to(pause.until)
        limits.answered(MODEL)


@pytest.mark.parametrize(
    ("body", "limit"),
    [
        ('{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}', "day"),
        ('{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}', "minute"),
        ("", "minute"),
    ],
)
def test_which_limit_google_means(body: str, limit: str) -> None:
    assert gemini.refused(body).limit == limit


# What Google said on 24 December 2026, shortened.
SAID = """{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
"message": "Quota exceeded, limit: 15. Please retry in 582.306534ms.", "details": [
{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "0s"}]}}"""


@pytest.mark.parametrize(
    ("body", "seconds"),
    [
        (SAID, 1),
        (SAID.replace("0s", "53s"), 54),
        (SAID.replace("0s", "34.07s"), 35),
        (SAID.replace("0s", "soon"), None),
        ("", None),
    ],
)
def test_how_long_google_says_to_wait(body: str, seconds: int | None) -> None:
    said = gemini.refused(body)
    assert said.limit == "minute"
    assert said.wait == (None if seconds is None else timedelta(seconds=seconds))


def test_the_work_goes_on_when_google_says(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    """The last of our own 15 is refused. It can be sent again at once, and only one more."""
    allow(monkeypatch, 15, 100)
    for _ in range(15):
        limits.take_call(MODEL)
        clock.move_to(clock.now() + timedelta(seconds=1))

    pause = limits.refused(MODEL, for_today=False, wait=timedelta(seconds=3))

    assert pause.wait == timedelta(seconds=3)
    with pytest.raises(Paused):
        limits.take_call(MODEL)
    clock.move_to(pause.until)
    limits.take_call(MODEL)
    with pytest.raises(Paused):
        limits.take_call(MODEL)


def test_refusals_with_a_time_never_mean_the_day_is_over(db: Connection, clock: Clock) -> None:
    for _ in range(limits.REFUSALS * 2):
        pause = limits.refused(MODEL, for_today=False, wait=timedelta(seconds=5))
        assert pause.wait == timedelta(seconds=5)
        clock.move_to(pause.until)
    assert limits.refused(MODEL, for_today=True, wait=timedelta(seconds=5)).until == MIDNIGHT


# --- A file that has to wait --------------------------------------------------------------------


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every first reading sent, by its page."""
    pages: list[str] = []

    def ask(request: dict[str, Any], shape: object, model: str = MODEL) -> gemini.Answer:
        if model == MODEL:
            pages.append(gemini.fingerprint(request))
        return answer("normal")

    monkeypatch.setattr(gemini, "ask", ask)
    return pages


def start(db: Connection, data: bytes, owner: str = "ana") -> UUID:
    document = add_document(db, owner)
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    upload(db, document, data, owner)
    return document


def look(document: UUID) -> dict[str, Any]:
    found: dict[str, Any] = TestClient(app).get(f"/documents/{document}", headers=headers()).json()
    return found


def calls_for_one_page(db: Connection) -> int:
    """The most first readings that any page cost."""
    row = db.execute(
        "SELECT max(calls) AS most FROM (SELECT count(*) AS calls FROM ai_calls WHERE model = %s "
        "GROUP BY document_id, page_number) AS each",
        [MODEL],
    ).fetchone()
    assert row
    return int(row["most"])


def reset(db: Connection, clock: Clock) -> None:
    """Midnight passes. The daily schedule then starts a worker."""
    clock.move_to(MIDNIGHT)
    db.execute("UPDATE jobs SET run_after = now() WHERE status = 'waiting'")
    db.execute("UPDATE documents SET paused_until = now() WHERE paused_until IS NOT NULL")


@pytest.fixture
def real_now(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    """For what the API compares with the real time."""
    clock.time = datetime.now(UTC)


def test_a_paused_file_finishes_after_the_reset(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock, asked: list[str], real_now: None
) -> None:
    allow(monkeypatch, 100, 6)
    until = limits.tomorrow()
    document = start(db, SAMPLE)

    worker.run()

    waiting = look(document)
    assert waiting["status"] == "processing"
    assert waiting["paused_why"] == "Today's free AI readings are used up"
    assert datetime.fromisoformat(waiting["paused_until"]) == until
    assert len(asked) == 6
    # Waiting isn't trying, however often a worker looks.
    worker.run()
    row = db.execute(
        "SELECT max(attempts) AS tries FROM jobs WHERE kind = 'extract_page' AND status = 'waiting'"
    ).fetchone()
    assert row == {"tries": 0}
    assert len(asked) == 6

    allow(monkeypatch, 100, 100)
    clock.move_to(until)
    reset(db, clock)
    assert look(document)["paused_until"] is None
    worker.run()

    done = look(document)
    assert (done["status"], done["paused_until"]) == ("done", None)
    # A scan, and the tests have no OCR.
    assert done["error"] == "Partly done. Page 9 could not be read"
    assert results.load(db, document).invoices
    row = db.execute("SELECT count(*) AS pages FROM pages WHERE request_hash <> ''").fetchone()
    assert row
    assert len(asked) == row["pages"] > 6
    assert calls_for_one_page(db) == 1


def test_a_persons_own_limit_stops_only_their_files(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock, asked: list[str], real_now: None
) -> None:
    monkeypatch.setattr(get_settings(), "pages_a_day_each", 6)
    allow(monkeypatch, 100, 100)
    small = (ROOT / "fixtures" / "trap-two-dates.pdf").read_bytes()
    mine, other = start(db, SAMPLE), start(db, small, owner="ben")

    worker.run()

    waiting = look(mine)
    assert waiting["paused_why"] == "You've reached today's limit of 6 pages"
    row = db.execute("SELECT count(*) AS read FROM pages WHERE document_id = %s", [mine])
    assert row.fetchone() == {"read": 6}
    status = db.execute("SELECT status, paused_until FROM documents WHERE id = %s", [other])
    assert status.fetchone() == {"status": "done", "paused_until": None}


def test_a_minutes_limit_only_slows_the_work(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock, asked: list[str]
) -> None:
    allow(monkeypatch, 4, 100)
    monkeypatch.setattr(limits, "MINUTE", timedelta(seconds=0.3))
    monkeypatch.setattr(limits, "now", lambda: datetime.now(UTC))
    counted: list[datetime] = []
    take_call = limits.take_call

    def count(model: str) -> None:
        at = take_call(model)
        if model == MODEL:
            counted.append(at)

    monkeypatch.setattr(limits, "take_call", count)
    start(db, SAMPLE)

    worker.run()

    assert len(counted) == len(asked)
    for begin in counted:
        assert sum(begin <= at < begin + limits.MINUTE for at in counted) <= 4

    row = db.execute("SELECT status, error, paused_why FROM documents").fetchone()
    # Page 9 is a scan, and the tests have no OCR.
    failed = "Partly done. Page 9 could not be read"
    assert row == {"status": "done", "error": failed, "paused_why": None}
    assert len(asked) > 4
    assert calls_for_one_page(db) == 1


def test_one_worker_has_several_requests_under_way(
    db: Connection, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    allow(monkeypatch, 100, 100)
    together = threading.Barrier(3)
    sent: list[str] = []
    lock = threading.Lock()

    def ask(request: dict[str, Any], shape: object, model: str = MODEL) -> gemini.Answer:
        with lock:
            sent.append(model)
            first = len(sent) <= together.parties
        if first:
            # Nobody gets an answer until three requests wait for one.
            together.wait(30)
        return answer("normal")

    monkeypatch.setattr(gemini, "ask", ask)
    start(db, SAMPLE)

    worker.run()

    assert not together.broken
    assert calls_for_one_page(db) == 1
    rows = db.execute("SELECT name, used FROM usage_counts WHERE name LIKE 'gemini%'").fetchall()
    assert {row["name"]: row["used"] for row in rows} == Counter(sent)
