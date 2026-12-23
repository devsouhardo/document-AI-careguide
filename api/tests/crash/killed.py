"""A real worker that is killed while three threads have a paid reply that isn't saved.

Run by test_deaths.py in a process of its own."""

import os
import signal
import threading

import pytest

from app.files.steps import EXTRACT
from app.jobs import Job
from tests.crash.stage import Point, Stage

AT_ONCE = 3

if __name__ == "__main__":
    kill = threading.Barrier(AT_ONCE, lambda: os.kill(os.getpid(), signal.SIGKILL))

    def happens(point: Point, job: Job) -> None:
        if (job.kind, point) == (EXTRACT, Point.REPLY):
            kill.wait(60)

    with pytest.MonkeyPatch.context() as patch:
        stage = Stage(patch)
        stage.happens = happens
        stage.run(threads=4)
