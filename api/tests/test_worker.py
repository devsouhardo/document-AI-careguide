import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Mapping
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from app import worker
from app.db import Connection, connect
from app.files.steps import READ
from app.jobs import Job, JobError, Save, Step, add, limits
from app.jobs import queue as jobs
from app.settings import ROOT, get_settings
from tests.test_database import add_document


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "WAITS", (timedelta(0),) * len(jobs.WAITS))
    monkeypatch.setattr(worker, "NAP", timedelta(milliseconds=50))


def note(job: Job) -> Save:
    """A step that leaves one row for each time it is saved."""
    return lambda db: jobs.record(db, job, "saved")


def pages_saved(db: Connection) -> list[int]:
    rows = db.execute(
        "SELECT page_number FROM processing_history WHERE event = 'saved' ORDER BY page_number"
    ).fetchall()
    return [row["page_number"] for row in rows]


def job_row(db: Connection, page: int = 1) -> dict[str, object]:
    row = db.execute("SELECT * FROM jobs WHERE page_number = %s", [page]).fetchone()
    assert row
    return row


def document_row(db: Connection, document: UUID) -> dict[str, object]:
    row = db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone()
    assert row
    return row


def abandon(db: Connection) -> None:
    """Make every claim look as if its worker died a while ago."""
    db.execute(
        "UPDATE jobs SET claimed_until = now() - interval '1 second' WHERE claim_id IS NOT NULL"
    )


def test_with_no_work_it_exits(db: Connection) -> None:
    assert worker.run({}) == 0


def test_it_does_every_page_and_closes_the_document(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", range(1, 6))
    add(db, "ana", document, "note", range(1, 6))

    assert worker.run({"note": note}) == 5
    assert pages_saved(db) == [1, 2, 3, 4, 5]
    row = document_row(db, document)
    assert (row["status"], row["error"]) == ("done", None)
    assert row["finished_at"] is not None


def test_a_step_can_queue_the_next_one(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "open")

    def open_file(job: Job) -> Save:
        return lambda db: add(db, job.owner_id, job.document_id, "note", [1, 2])

    assert worker.run({"open": open_file, "note": note}) == 3
    assert pages_saved(db) == [1, 2]
    assert document_row(db, document)["status"] == "done"


def test_workers_together_never_take_the_same_task(db: Connection) -> None:
    pages = 60
    document = add_document(db)
    add(db, "ana", document, "note", range(1, pages + 1))
    taken: Counter[int | None] = Counter()
    workers: Counter[str] = Counter()
    ready = threading.Barrier(4)
    lock = threading.Lock()

    def step(job: Job) -> Save:
        with lock:
            taken[job.page_number] += 1
            workers[threading.current_thread().name] += 1
        return note(job)

    def work() -> None:
        ready.wait()
        worker.run({"note": step})

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert taken == Counter(range(1, pages + 1))
    assert len(workers) > 1
    assert pages_saved(db) == list(range(1, pages + 1))
    assert document_row(db, document)["status"] == "done"


def test_the_same_task_done_twice_leaves_one_result(db: Connection) -> None:
    add(db, "ana", add_document(db), "note", [1])
    slow = jobs.claim()
    assert slow
    abandon(db)
    fast = jobs.claim()
    assert fast

    assert jobs.finish(fast, note(fast))
    assert not jobs.finish(slow, note(slow))
    assert not jobs.fail(slow, "too late", retry=True)
    assert pages_saved(db) == [1]
    assert job_row(db)["status"] == "done"


KILLED = """
import os, signal
from app import worker
from app.jobs import queue

def step(job):
    def save(db):
        queue.record(db, job, "saved")
        os.kill(os.getpid(), signal.SIGKILL)
    if {during_save}:
        return save
    os.kill(os.getpid(), signal.SIGKILL)

worker.run({{"note": step}})
"""


@pytest.mark.parametrize("during_save", [False, True])
def test_a_killed_task_is_finished_by_the_next_worker(db: Connection, during_save: bool) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", [1])

    killed = subprocess.run(  # noqa: S603
        [sys.executable, "-c", KILLED.format(during_save=during_save)], cwd=ROOT / "api"
    )

    assert killed.returncode == -9
    assert job_row(db)["status"] == "running"
    assert pages_saved(db) == []
    abandon(db)
    assert worker.run({"note": note}) == 1
    assert pages_saved(db) == [1]
    assert document_row(db, document)["status"] == "done"


KILLED_WITH_FOUR = """
import os, signal, threading
from app import worker
from app.jobs import queue

kill = threading.Barrier(4, lambda: os.kill(os.getpid(), signal.SIGKILL))

def step(job):
    if job.page_number > 8:
        kill.wait(30)
    return lambda db: queue.record(db, job, "saved")

worker.run({"note": step}, threads=4)
"""


def test_a_killed_worker_loses_only_the_pages_under_way(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", range(1, 21))

    killed = subprocess.run(  # noqa: S603
        [sys.executable, "-c", KILLED_WITH_FOUR], cwd=ROOT / "api"
    )

    assert killed.returncode == -9
    assert pages_saved(db) == list(range(1, 9))
    row = db.execute("SELECT count(*) AS n FROM jobs WHERE status = 'running'").fetchone()
    assert row == {"n": 4}
    abandon(db)
    assert worker.run({"note": note}) == 12
    assert pages_saved(db) == list(range(1, 21))
    assert document_row(db, document)["status"] == "done"


def test_a_task_that_always_kills_its_worker_stops(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", [1])
    for _ in range(jobs.TRIES):
        assert jobs.claim()
        abandon(db)

    assert worker.run({"note": note}) == 0
    assert job_row(db)["status"] == "failed"
    assert document_row(db, document)["status"] == "failed"


def broken(job: Job) -> Save:
    if job.page_number == 2:
        raise ValueError(" ".join(["the text on page", "two"]))
    return note(job)


def test_a_page_that_always_fails_stops_and_the_others_continue(
    db: Connection, caplog: pytest.LogCaptureFixture
) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", [1, 2, 3])

    assert worker.run({"note": broken}) == 2
    assert pages_saved(db) == [1, 3]
    page = job_row(db, 2)
    assert (page["status"], page["attempts"]) == ("failed", jobs.TRIES)
    row = document_row(db, document)
    assert (row["status"], row["error"]) == ("done", "Partly done. Page 2 could not be read")
    assert "ValueError" in caplog.text
    assert "the text on page two" not in caplog.text


@pytest.mark.parametrize(
    ("steps", "tries"),
    [({}, 1), ({"note": "no"}, 1), ({"note": "later"}, jobs.TRIES)],
    ids=["unknown step", "not worth retrying", "worth retrying"],
)
def test_only_failures_worth_retrying_are_retried(
    db: Connection, steps: Mapping[str, str], tries: int
) -> None:
    def refuse(job: Job) -> Save:
        raise JobError("It is locked", retry=steps["note"] == "later")

    document = add_document(db)
    add(db, "ana", document, "note")
    made: dict[str, Step] = {name: refuse for name in steps}

    assert worker.run(made) == 0
    row = db.execute("SELECT attempts, status FROM jobs").fetchone()
    assert row == {"attempts": tries, "status": "failed"}
    assert document_row(db, document)["status"] == "failed"


def test_retries_wait_longer_each_time(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    add(db, "ana", add_document(db), "note", [1])
    waits = []
    for _ in range(len(jobs.WAITS)):
        db.execute("UPDATE jobs SET run_after = now()")
        job = jobs.claim()
        assert job
        jobs.fail(job, "busy", retry=True)
        assert jobs.claim() is None
        wait = jobs.next_due()
        assert wait
        waits.append(round(wait.total_seconds()))

    assert waits == [2, 15, 60]


def test_no_transaction_is_open_during_the_slow_part(db: Connection) -> None:
    add(db, "ana", add_document(db), "note", [1])

    def look(job: Job) -> Save:
        row = db.execute(
            "SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database() "
            "AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%'"
        ).fetchone()
        assert row == {"n": 0}
        return note(job)

    assert worker.run({"note": look}) == 1


def test_a_long_shift_hands_over(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    add(db, "ana", add_document(db), "note", [1, 2])
    started: list[bool] = []
    monkeypatch.setattr(worker, "start_worker", lambda: started.append(True))

    assert worker.run({"note": note}, shift=timedelta(0)) == 0
    assert started == [True]
    assert worker.run({"note": note}) == 2


def test_a_shift_ends_only_when_no_thread_has_a_task(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(db, "ana", add_document(db), "note", range(1, 6))
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: clock.now))
    left: list[dict[str, int]] = []

    def look() -> None:
        rows = db.execute("SELECT status, count(*) AS n FROM jobs GROUP BY status").fetchall()
        left.append({row["status"]: row["n"] for row in rows})

    monkeypatch.setattr(worker, "start_worker", look)
    together = threading.Barrier(3)
    first_is_saved = threading.Event()

    def step(job: Job) -> Save:
        together.wait(30)
        clock.now = worker.SHIFT.total_seconds()
        if job.page_number == 1:
            return note(job)
        # The others go on for a while after the first thread has nothing more to do.
        while not first_is_saved.wait(0.01):
            if pages_saved(db_of_step) == [1]:
                first_is_saved.set()
        return note(job)

    with connect(autocommit=True) as db_of_step:
        assert worker.run({"note": step}, threads=3) == 3
    assert left == [{"done": 3, "waiting": 2}]
    assert pages_saved(db) == [1, 2, 3]


def test_no_thread_leaves_while_a_task_may_add_more(db: Connection) -> None:
    add(db, "ana", add_document(db), "open")
    together = threading.Barrier(4)

    def open_file(job: Job) -> Save:
        return lambda db: add(db, job.owner_id, job.document_id, "note", range(1, 5))

    def step(job: Job) -> Save:
        # Passes only when all four threads are here.
        together.wait(30)
        return note(job)

    assert worker.run({"open": open_file, "note": step}, threads=4) == 5
    assert job_row(db)["attempts"] == 1


def test_only_one_thread_opens_files(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, READ, range(1, 11))
    add(db, "ana", document, "note", range(1, 11))
    opening = threading.Lock()
    beside = threading.Event()

    def open_page(job: Job) -> Save:
        assert opening.acquire(blocking=False)
        try:
            # Other work goes on meanwhile.
            assert beside.wait(30)
        finally:
            opening.release()
        return note(job)

    def other(job: Job) -> Save:
        beside.set()
        return note(job)

    assert worker.run({READ: open_page, "note": other}, threads=4) == 20
    row = db.execute("SELECT max(attempts) AS most FROM jobs").fetchone()
    assert row == {"most": 1}


def test_a_thread_that_breaks_does_not_stop_the_others(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    add(db, "ana", add_document(db), "note", range(1, 11))
    do = worker._do
    message = "a line of the file"

    def lose_the_database(job: Job, known: Mapping[str, Step]) -> bool:
        if job.page_number == 1:
            jobs.fail(job, "gone", retry=False)
            raise ConnectionError(message)
        return do(job, known)

    monkeypatch.setattr(worker, "_do", lose_the_database)

    # Cloud Run has to see that something was wrong.
    with pytest.raises(ConnectionError):
        worker.run({"note": note}, threads=4)
    assert pages_saved(db) == list(range(2, 11))
    assert "A thread stopped: ConnectionError" in caplog.text
    assert message not in caplog.text


def test_many_pages_at_once_never_deadlock(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Two workers with four threads each save, fail, pause and queue more, on the same files."""
    monkeypatch.setattr(limits, "SHORT", timedelta(0))
    files = [add_document(db) for _ in range(3)]
    db.execute("UPDATE documents SET status = 'processing'")
    for file in files:
        add(db, "ana", file, "note", range(1, 41))
    seen: Counter[tuple[UUID, int | None]] = Counter()
    lock = threading.Lock()

    def step(job: Job) -> Save:
        with lock:
            seen[job.document_id, job.page_number] += 1
            times = seen[job.document_id, job.page_number]
        limits.take_call("gemini-3.1-flash-lite")
        page = job.page_number or 0
        if times == 1 and page % 4 == 0:
            raise limits.Paused("full", limits.now() + timedelta(milliseconds=20))
        if times == 1 and page % 4 == 1:
            raise JobError("busy", retry=True)

        def save(db: Connection) -> None:
            jobs.record(db, job, "saved")
            jobs.redo(db, job.owner_id, job.document_id, "more", page)

        return save

    def work() -> None:
        total.append(worker.run({"note": step, "more": lambda job: lambda db: None}, threads=4))

    monkeypatch.setattr(get_settings(), "ai_limits", {"gemini-3.1-flash-lite": (100_000, 100_000)})
    total: list[int] = []
    workers = [threading.Thread(target=work) for _ in range(2)]
    for one in workers:
        one.start()
    for one in workers:
        one.join()

    assert sum(total) == 240
    assert pages_saved(db) == sorted([*range(1, 41)] * 3)
    assert "Deadlock" not in caplog.text
    assert {document_row(db, file)["status"] for file in files} == {"done"}


def test_a_pause_reaches_a_file_that_is_just_saving_a_page(db: Connection) -> None:
    mine, other = add_document(db), add_document(db)
    db.execute("UPDATE documents SET status = 'processing'")
    add(db, "ana", mine, "note", [1])
    job = jobs.claim()
    assert job
    add(db, "ana", other, "note", [1])
    reason = limits.Paused("full", limits.now() + timedelta(hours=1))
    pausing = threading.Thread(target=jobs.pause, args=(job, reason))

    with connect() as saving:
        saving.execute("SELECT 1 FROM documents WHERE id = %s FOR NO KEY UPDATE", [other])
        pausing.start()
        waits = "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() "
        while pausing.is_alive():
            if db.execute(waits + "AND wait_event_type = 'Lock'").fetchone():
                break
    pausing.join()

    assert document_row(db, mine)["paused_why"] == "full"
    assert document_row(db, other)["paused_why"] == "full"


def test_deleting_a_document_drops_its_work(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", [1])

    def delete_first(job: Job) -> Save:
        db.execute("DELETE FROM documents WHERE id = %s", [document])
        return note(job)

    assert worker.run({"note": delete_first}) == 0
    assert pages_saved(db) == []
