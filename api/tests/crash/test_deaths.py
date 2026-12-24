"""Workers that are really killed, with several tasks under way."""

import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import timedelta

import pytest

from app import worker
from app.db import Connection, connect
from app.extraction import gemini
from app.files.steps import EXTRACT
from app.jobs import Job, JobError, Save, add, limits, queue
from app.settings import ROOT
from tests.crash.conftest import Whole
from tests.crash.killed import AT_ONCE
from tests.crash.look import counted, look
from tests.crash.stage import Point, Stage, Stop, abandon, add_file
from tests.test_database import add_document


def python(*arguments: str) -> int:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-X", "faulthandler", *arguments],
        cwd=ROOT / "api",
        env=os.environ | {"PYTHONPATH": ".:.."},
        timeout=60,
    )
    return done.returncode


def test_a_killed_worker_with_busy_threads_loses_nothing(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole]
) -> None:
    whole = uninterrupted("pages")
    document = add_file(db, "pages")

    assert python("-m", "tests.crash.killed") == -signal.SIGKILL

    row = db.execute(
        "SELECT count(*) AS n FROM jobs WHERE status = 'running' AND kind = %s", [EXTRACT]
    ).fetchone()
    assert row
    # The fourth thread may have begun a page too.
    assert row["n"] >= AT_ONCE
    abandon(db)
    stage.run(threads=4)
    assert look(db, document) == whole.seen
    # Each lost reply was paid for a second time, and counted.
    model = gemini.MODEL
    assert AT_ONCE <= counted(db)[model] - whole.paid[model] <= row["n"]


# Page 2 kills its worker every time. The others die with it when they are under way together, and
# need a moment, so that a worker which starts them together always loses them.
DEADLY = """
import faulthandler, os, signal, sys, threading
from app import worker
from app.jobs import queue

faulthandler.dump_traceback_later(55)
first = sys.argv[1] == "0"
together, deadly = threading.Barrier(4), threading.Event()

def step(job):
    if first:
        together.wait(30)
    if job.page_number == 2:
        deadly.set()
        os.kill(os.getpid(), signal.SIGKILL)
    if job.attempts > 1 and deadly.wait(0.3):
        threading.Event().wait()
    return lambda db: queue.record(db, job, "saved")

worker.run({"note": step}, threads=4)
"""


def test_a_deadly_page_does_not_take_others_with_it(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", range(1, 9))

    lives = 0
    while python("-c", DEADLY, str(lives)) != 0:
        lives += 1
        assert lives <= queue.TRIES
        abandon(db)

    assert lives == queue.TRIES
    rows = db.execute("SELECT page_number FROM jobs WHERE status = 'failed'").fetchall()
    assert [row["page_number"] for row in rows] == [2]
    row = db.execute("SELECT status, error FROM documents").fetchone()
    assert row == {"status": "done", "error": "Partly done. Page 2 could not be read"}
    # Everyone who was there the first time lost that one try, and no more.
    rows = db.execute(
        "SELECT page_number FROM jobs WHERE attempts = 2 ORDER BY page_number"
    ).fetchall()
    assert [row["page_number"] for row in rows] == [1, 3, 4]


@pytest.mark.parametrize("meanwhile", [False, True])
def test_a_task_whose_worker_died_has_nothing_beside_it(db: Connection, meanwhile: bool) -> None:
    """Its claim has run out before this worker starts, or runs out while others are under way."""
    add(db, "ana", add_document(db), "note", range(1, 9))
    # Page 6 was under way when its worker died. Others are waiting, some before it.
    db.execute(
        "UPDATE jobs SET status = 'running', attempts = 1, claim_id = gen_random_uuid(), "
        "claimed_until = now() + %s WHERE page_number = 6",
        [timedelta(hours=1 if meanwhile else -1)],
    )
    order: list[int | None] = []
    under_way: set[int | None] = set()
    beside: set[int | None] = set()
    lock = threading.Lock()

    def step(job: Job) -> Save:
        with lock:
            order.append(job.page_number)
            under_way.add(job.page_number)
        if meanwhile and job.page_number == 1:
            with connect() as other:
                abandon(other)
        # Long enough for another thread to join, if it were allowed to.
        if job.page_number == (1 if meanwhile else 6):
            threading.Event().wait(0.3)
        with lock:
            if 6 in under_way:
                beside.update(under_way - {6})
            under_way.discard(job.page_number)
        return lambda db: None

    worker.run({"note": step}, threads=4)

    assert meanwhile or order[0] == 6
    assert not beside
    assert sorted(order, key=repr) == sorted(range(1, 9), key=repr)


@pytest.mark.parametrize("ends", ["pause", "retry"])
def test_a_task_whose_worker_died_stays_alone(
    db: Connection, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """It doesn't get to its end the first time, and is claimed again while others are waiting."""
    monkeypatch.setattr(queue, "WAITS", (timedelta(0),) * len(queue.WAITS))
    add(db, "ana", add_document(db), "note", range(1, 9))
    db.execute(
        "UPDATE jobs SET status = 'running', attempts = 1, claim_id = gen_random_uuid(), "
        "claimed_until = now() - interval '1 second' WHERE page_number = 6"
    )
    turns = 0
    under_way: set[int | None] = set()
    beside: set[int | None] = set()
    lock = threading.Lock()

    def step(job: Job) -> Save:
        nonlocal turns
        with lock:
            under_way.add(job.page_number)
            turns += job.page_number == 6
            unfinished = job.page_number == 6 and turns < 3
        # Long enough for another thread to join, if it were allowed to.
        threading.Event().wait(0.3 if job.page_number == 6 else 0.02)
        with lock:
            if 6 in under_way:
                beside.update(under_way - {6})
            under_way.discard(job.page_number)
        if unfinished and ends == "pause":
            raise limits.Paused(limits.BUSY, limits.now())
        if unfinished:
            raise JobError("busy", retry=True)
        return lambda db: None

    assert worker.run({"note": step}, threads=4) == 8

    assert turns == 3
    assert not beside
    # Once it is done, the mark is gone too.
    assert db.execute("SELECT count(*) AS n FROM jobs WHERE alone").fetchone() == {"n": 0}


def test_vectors_that_end_every_worker_hold_nothing_up(
    db: Connection, stage: Stage, uninterrupted: Callable[[str], Whole]
) -> None:
    whole = uninterrupted("pages")
    document = add_file(db, "pages")
    # Vectors of an older file. They are due first, and end every worker that makes them.
    older = add_document(db, "ben")
    db.execute("UPDATE documents SET status = 'done' WHERE id = %s", [older])
    add(db, "ben", older, queue.EMBED)
    db.execute(
        "UPDATE jobs SET status = 'running', attempts = 1, claim_id = gen_random_uuid(), "
        "claimed_until = now() - interval '1 second', run_after = now() - interval '1 day' "
        "WHERE document_id = %s",
        [older],
    )
    order: list[tuple[str, bool]] = []

    def happens(point: Point, job: Job) -> None:
        if point == Point.CLAIMED:
            order.append((job.kind, job.document_id == older))
            if job.document_id == older:
                raise Stop

    stage.happens = happens
    stage.run_to_the_end(db)

    # Everything else of the new file came before them, and its own vectors came too.
    first = order.index((queue.EMBED, True))
    assert all(kind == queue.EMBED for kind, _ in order[first:])
    assert order.count((queue.EMBED, True)) == queue.TRIES - 1
    row = db.execute("SELECT status, error FROM documents WHERE id = %s", [older]).fetchone()
    assert row == {"status": "done", "error": None}
    row = db.execute("SELECT status FROM jobs WHERE document_id = %s", [older]).fetchone()
    assert row == {"status": "failed"}
    db.execute("DELETE FROM documents WHERE id = %s", [older])
    assert look(db, document) == whole.seen


def test_vectors_whose_worker_died_get_their_turn_alone(db: Connection) -> None:
    document = add_document(db)
    add(db, "ana", document, "note", range(1, 9))
    for owner in ("ben", "cleo"):
        add(db, owner, add_document(db, owner), queue.EMBED)
    db.execute(
        "UPDATE jobs SET status = 'running', attempts = 1, claim_id = gen_random_uuid(), "
        "claimed_until = now() - interval '1 second' WHERE owner_id = 'ben'"
    )
    order: list[str] = []
    ended: list[str] = []
    before: list[list[str]] = []
    lock = threading.Lock()

    def step(job: Job) -> Save:
        with lock:
            order.append(job.owner_id)
            if job.died:
                before.append(sorted(ended))
        # Long enough for another thread to join, if it were allowed to.
        threading.Event().wait(0.3 if job.died else 0.02)
        with lock:
            if job.died:
                assert len(order) == len(ended) + 1
            ended.append(job.owner_id)
        return lambda db: None

    assert worker.run({"note": step, queue.EMBED: step}, threads=4) == 10
    # The notes went first, and all had ended.
    assert before == [["ana"] * 8]
    assert order == ["ana"] * 8 + ["ben", "cleo"]
