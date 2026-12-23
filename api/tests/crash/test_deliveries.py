"""The same task twice, slow and invalid replies, and limits. Nothing is lost or doubled."""

import threading
from collections.abc import Callable
from datetime import timedelta

import pytest

from app import worker
from app.db import Connection, connect
from app.extraction import gemini
from app.extraction import steps as extraction
from app.files import ocr
from app.files import steps as files
from app.jobs import Job, Save, add, limits, queue
from app.search import embeddings, index
from tests.crash.conftest import Whole
from tests.crash.look import counted, look, tries, without_failures
from tests.crash.stage import OCR, Point, Stage, Stop, add_file
from tests.crash.stage import abandon as expire
from tests.crash.test_every_step import CASES, PAYING
from tests.test_database import add_document
from tests.test_extraction import said

AI = [kind for kind in PAYING if kind not in (files.READ, files.SCAN)]


def take_over(db: Connection, stage: Stage, kind: str, point: Point) -> list[Job]:
    """At this point the claim runs out, and another worker does all the work there is."""
    late: list[Job] = []

    def happens(now: Point, job: Job) -> None:
        if (job.kind, now) == (kind, point) and not late:
            late.append(job)
            expire(db)
            stage.run()

    stage.happens = happens
    return late


@pytest.mark.parametrize("kind", CASES)
def test_a_task_that_two_workers_do_is_saved_once(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole], kind: str
) -> None:
    whole = uninterrupted(CASES[kind].file)
    document = add_file(db, CASES[kind].file)
    late = take_over(db, stage, kind, Point.WORKED)

    stage.run()

    assert late
    assert look(db, document) == whole.seen
    # The second worker used the replies that the first one had saved.
    assert stage.paid == whole.paid


@pytest.mark.parametrize("kind", PAYING)
def test_a_reply_that_comes_after_the_claim_changes_nothing(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole], kind: str
) -> None:
    whole = uninterrupted(CASES[kind].file)
    document = add_file(db, CASES[kind].file)
    late = take_over(db, stage, kind, Point.REPLY)

    stage.run()

    assert late
    assert look(db, document) == whole.seen
    # Both workers had to ask. The next test shows that a request ends before its claim does.
    assert stage.paid.total() == whole.paid.total() + 1
    assert counted(db).get("document_ai", 0) == stage.paid[OCR]


def test_no_request_lasts_as_long_as_a_claim() -> None:
    # The last piece of an AI reply may come just before the time is up.
    assert timedelta(seconds=gemini.TIMEOUT + gemini.SILENCE) < queue.CLAIM
    assert timedelta(seconds=ocr.TIMEOUT) < queue.CLAIM
    # A go may begin its last request just before it ends. Connecting and answering each have the
    # whole time.
    assert timedelta(seconds=index.A_GO + 2 * embeddings.TIMEOUT) < queue.CLAIM


@pytest.mark.parametrize("kind", PAYING)
def test_an_invalid_reply_is_asked_for_again(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole], kind: str
) -> None:
    whole = uninterrupted(CASES[kind].file)
    document = add_file(db, CASES[kind].file)
    invalid: set[int | None] = set()

    def instead(job: Job) -> object:
        if job.kind != kind or job.page_number in invalid:
            return None
        invalid.add(job.page_number)
        if kind == queue.EMBED:
            return embeddings.understand({"embedding": {"values": [1.0]}})
        if kind in AI:
            return gemini.understand(200, said("{"))
        return {"document": {}}

    stage.instead = instead
    stage.run()

    assert invalid
    assert without_failures(look(db, document)) == whole.seen
    assert stage.paid.total() == whole.paid.total() + len(invalid)


# --- Limits --------------------------------------------------------------------------------------


def refuse_once(stage: Stage, kind: str, limit: str) -> list[Job]:
    """Google says that a limit is reached, the first time this step asks."""
    refused: list[Job] = []

    def instead(job: Job) -> object:
        if job.kind != kind or refused:
            return None
        refused.append(job)
        return gemini.refused("GenerateRequestsPerDay" if limit == "day" else "")

    stage.instead = instead
    return refused


@pytest.mark.parametrize("kind", AI)
def test_a_limit_for_the_minute_only_delays(
    db: Connection,
    stage: Stage,
    monkeypatch: pytest.MonkeyPatch,
    uninterrupted: Callable[[str], Whole],
    kind: str,
) -> None:
    whole = uninterrupted(CASES[kind].file)
    monkeypatch.setattr(limits, "MINUTE", timedelta(milliseconds=100))
    document = add_file(db, CASES[kind].file)
    refused = refuse_once(stage, kind, "minute")

    stage.run()

    assert refused
    assert without_failures(look(db, document)) == whole.seen
    # Waiting uses up no try.
    assert tries(db) == whole.tries


@pytest.mark.parametrize("kind", [files.EXTRACT, files.SHEETS])
def test_a_limit_for_the_day_continues_tomorrow(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole], kind: str
) -> None:
    whole = uninterrupted(CASES[kind].file)
    document = add_file(db, CASES[kind].file)
    refused = refuse_once(stage, kind, "day")

    stage.run()

    assert refused
    row = db.execute("SELECT status, paused_why FROM documents").fetchone()
    assert row == {"status": "processing", "paused_why": limits.USED_UP}
    assert stage.run() == 0

    # Tomorrow.
    db.execute("UPDATE ai_limits SET paused_until = now()")
    db.execute("UPDATE jobs SET run_after = now() WHERE status = 'waiting'")
    stage.run()
    assert without_failures(look(db, document)) == whole.seen
    assert tries(db) == whole.tries


def test_vectors_wait_for_tomorrow_without_the_file(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole]
) -> None:
    whole = uninterrupted("pages")
    document = add_file(db, "pages")
    refused = refuse_once(stage, queue.EMBED, "day")

    stage.run()

    assert refused
    seen = look(db, document)
    assert seen["vectors"] == ["missing"] * 2 + ["nothing to go by"] * 2
    for path in ("GET", "GET/status", "GET/results"):
        assert seen[path] == whole.seen[path]
    assert stage.run() == 0

    db.execute("UPDATE ai_limits SET paused_until = now()")
    db.execute("UPDATE jobs SET run_after = now() WHERE status = 'waiting'")
    stage.run()
    assert without_failures(look(db, document)) == whole.seen
    assert tries(db) == whole.tries


@pytest.mark.parametrize("kind", [extraction.REREAD, extraction.REREAD_HARD])
def test_a_second_reading_does_not_wait_for_tomorrow(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole], kind: str
) -> None:
    whole = uninterrupted("pages")
    document = add_file(db, "pages")
    refused = refuse_once(stage, kind, "day")

    stage.run()

    assert refused
    seen = look(db, document)
    assert (seen["GET"]["status"], seen["GET"]["error"]) == ("done", None)
    assert seen["page_outcomes"] == whole.seen["page_outcomes"]
    assert "reread_given_up" in {row["event"] for row in seen["processing_history"]}
    # What the missing reading leaves open goes to a person.
    assert seen["GET/results"]["invoices"][1]["total"]["status"] == "needs_review"


@pytest.mark.parametrize("transactions", [0, 1, 2])
@pytest.mark.parametrize("count", [1, 2])
def test_a_stop_while_pausing_still_tells_everyone(
    db: Connection, monkeypatch: pytest.MonkeyPatch, count: int, transactions: int
) -> None:
    files = [add_document(db) for _ in range(count)]
    db.execute("UPDATE documents SET status = 'processing'")
    for file in files:
        add(db, "ana", file, "note", [1])
    tomorrow = limits.now() + timedelta(hours=9)

    def step(job: Job) -> Save:
        raise limits.Paused(limits.USED_UP, tomorrow)

    job = queue.claim()
    assert job
    left = iter(range(transactions))

    def stopping(**options: object) -> object:
        if next(left, None) is None:
            raise Stop
        return connect(**options)

    with monkeypatch.context() as patch:
        patch.setattr(queue, "connect", stopping)
        with pytest.raises(Stop):
            queue.pause(job, limits.Paused(limits.USED_UP, tomorrow))
    expire(db)
    worker.run({"note": step}, threads=1)

    rows = db.execute("SELECT paused_why, paused_until FROM documents").fetchall()
    assert rows == [{"paused_why": limits.USED_UP, "paused_until": tomorrow}] * count
    tasks = db.execute("SELECT status FROM jobs").fetchall()
    assert tasks == [{"status": "waiting"}] * count


# --- Two last tasks at once ----------------------------------------------------------------------


def test_the_last_two_tasks_close_the_file_together(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the lock on the file, each would see the other's task as still running."""
    document = add_document(db)
    db.execute("UPDATE documents SET status = 'processing'")
    add(db, "ana", document, "note", [1, 2])
    first, second = queue.claim(), queue.claim()
    assert first
    assert second
    close = queue._close_document
    other = threading.Thread(target=queue.finish, args=(second, lambda db: None))

    def close_slowly(db_of_task: Connection, job: Job) -> None:
        close(db_of_task, job)
        if job.id != first.id:
            return
        # The first task is saved but not committed. The second now either waits for it, or, if
        # there is no lock, ends without knowing about it.
        other.start()
        blocked = "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() "
        while other.is_alive():
            if db.execute(blocked + "AND wait_event_type = 'Lock'").fetchone():
                break

    monkeypatch.setattr(queue, "_close_document", close_slowly)
    assert queue.finish(first, lambda db: None)
    other.join()

    rows = db.execute("SELECT DISTINCT status FROM jobs").fetchall()
    assert rows == [{"status": "done"}]
    row = db.execute("SELECT status FROM documents").fetchone()
    assert row == {"status": "done"}
