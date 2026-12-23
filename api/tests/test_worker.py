import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Mapping
from datetime import timedelta
from uuid import UUID

import pytest

from app import worker
from app.db import Connection
from app.jobs import Job, JobError, Save, Step, add
from app.jobs import queue as jobs
from app.settings import ROOT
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


def test_deleting_a_document_drops_its_work(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", [1])

    def delete_first(job: Job) -> Save:
        db.execute("DELETE FROM documents WHERE id = %s", [document])
        return note(job)

    assert worker.run({"note": delete_first}) == 0
    assert pages_saved(db) == []
