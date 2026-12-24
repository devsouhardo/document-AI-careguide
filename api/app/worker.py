"""Background worker: does the waiting work, then exits. See docs/jobs.md."""

import logging
import sys
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta

from app.demo import samples
from app.documents import deletion
from app.extraction import steps as extraction
from app.files import steps as files
from app.jobs import Job, JobError, Step, start_worker
from app.jobs.limits import Paused
from app.jobs.queue import EMBED, TRIES, claim, fail, finish, next_due, pause
from app.logs import where
from app.search import index
from app.settings import get_settings

log = logging.getLogger("worker")

# Every kind of task, and the function that does it.
STEPS: Mapping[str, Step] = {
    files.OPEN: files.open_file,
    files.READ: files.read_page,
    files.SCAN: files.scan_page,
    files.EXTRACT: extraction.extract_page,
    files.SHEETS: extraction.read_sheets,
    files.CHECK: extraction.check_result,
    extraction.REREAD: extraction.reread_page,
    extraction.CHECK_AGAIN: extraction.check_again,
    extraction.REREAD_HARD: extraction.reread_hard_page,
    files.BUILD: extraction.build_result,
    EMBED: index.embed_invoices,
}

# One worker does only one of these at a time, because it has 1 GB of memory. The first four open
# the file, in the one helper process and from the one local copy. The last three hold the words of
# every page, which is over 400 MB for 1,000 full pages. The other steps need very little.
ALONE = frozenset(
    {files.OPEN, files.READ, files.SCAN, files.SHEETS}
    | {files.CHECK, extraction.CHECK_AGAIN, files.BUILD}
)

# Cloud Run stops a job after 30 minutes. Hand over before that, never in the middle of a task.
SHIFT = timedelta(minutes=20)
# The longest sleep before looking again, in case another worker finished what was left.
NAP = timedelta(seconds=10)
# A longer wait means that a daily limit is reached. Don't keep the database awake for that: the
# daily start in infra/setup.sh goes on with the work.
PATIENCE = timedelta(minutes=5)


def run(
    known: Mapping[str, Step] = STEPS, shift: timedelta = SHIFT, threads: int | None = None
) -> int:
    """Return how many tasks were done."""
    if missing := index.queue_missing():
        log.info("Files that the search by meaning lacks: %d", missing)
    crew = Crew(time.monotonic() + shift.total_seconds())
    count = threads or get_settings().tasks_at_once
    with ThreadPoolExecutor(count + 1, thread_name_prefix="worker") as pool:
        # Beside the tasks, so that many old files don't hold up a new one.
        pool.submit(_clean_up)
        shifts = [pool.submit(_work, crew, known) for _ in range(count)]
        try:
            wait(shifts)
        finally:
            # Only Ctrl+C gets here early. The tasks in progress are still finished.
            crew.send_home("Stopped")
    files.forget_copies()
    if crew.hands_over:
        start_worker()
    # Raises what ended a thread early, such as a lost database, so that Cloud Run sees a failure.
    done = sum(shift.result() for shift in shifts)
    log.info("%s. Tasks done: %d", crew.why, done)
    return done


def _clean_up() -> None:
    # Reading files goes on without either, and the next worker tries again.
    try:
        samples.reset_daily()
    except Exception as error:
        log.error("The demo could not be put back: %s", where(error))
    try:
        deletion.clean_up()
    except Exception as error:
        log.error("Deleting old files stopped: %s", where(error))


def _work(crew: Crew, known: Mapping[str, Step]) -> int:
    """What each thread does: one task after another, until there is no more to take."""
    done = 0
    try:
        while job := crew.take():
            try:
                done += _do(job, known)
            finally:
                crew.put_down(job)
    except Exception as error:
        # The others may go on for minutes, so say it now. `run` raises it at the end.
        log.error("A thread stopped: %s", where(error))
        raise
    return done


class Crew:
    """What the threads of one worker know about each other."""

    def __init__(self, ends: float) -> None:
        self.ends = ends
        # Why everyone goes home, once that is decided.
        self.why: str | None = None
        self.hands_over = False
        # The kinds of the tasks in progress. Guarded by `changed`, like everything here.
        self.busy: list[str] = []
        # Whether the task in progress must have the whole worker for itself.
        self.alone = False
        self.changed = threading.Condition()

    def take(self) -> Job | None:
        """The next task, waiting for one if need be. None when it is time to go home."""
        with self.changed:
            while self.why is None:
                if self.alone:
                    self.changed.wait(_nap(None))
                    continue
                late = time.monotonic() >= self.ends
                skip = ALONE if ALONE.intersection(self.busy) else ()
                wait = next_due(skip)
                due = wait is not None and wait <= timedelta(0)
                if due and not late and (job := claim(skip, beside=bool(self.busy))):
                    self.busy.append(job.kind)
                    # It may end this worker too. Then no other task loses a try with it.
                    self.alone = job.died
                    return job
                # A task in progress may add more work, so nobody leaves before it is done.
                if self.busy:
                    # What is due but wasn't given has to wait for the tasks in progress.
                    self.changed.wait(_nap(None if late or due else wait))
                elif wait is None:
                    self.send_home("No work left")
                elif wait > PATIENCE:
                    self.send_home("The rest waits for a limit to reset")
                elif late:
                    self.hands_over = True
                    self.send_home("Handing over to a new worker")
                else:
                    self.changed.wait(_nap(wait))
        return None

    def put_down(self, job: Job) -> None:
        with self.changed:
            self.busy.remove(job.kind)
            self.alone = False
            self.changed.notify_all()

    def send_home(self, why: str) -> None:
        with self.changed:
            self.why = self.why or why
            self.changed.notify_all()


def _nap(wait: timedelta | None) -> float:
    """Seconds to sleep. A thread that finishes a task ends it early."""
    return NAP.total_seconds() if wait is None else max(0, min(wait, NAP).total_seconds())


def _do(job: Job, known: Mapping[str, Step]) -> bool:
    """Whether the task was done."""
    ours, done = _try(job, known)
    if not ours:
        deletion.came_late(job.document_id)
    return done


def _try(job: Job, known: Mapping[str, Step]) -> tuple[bool, bool]:
    """Whether the task was still ours at the end, and whether it was done."""
    name = f"{job.kind} {job.document_id} page {job.page_number} try {job.attempts}"
    if job.attempts > TRIES:
        # Each try ended without a word, so the worker itself died: most likely out of memory.
        why = "Processing stopped unexpectedly every time it was tried"
        log.error("%s: gave up, its workers died", name)
        return fail(job, why, retry=False), False
    try:
        if job.kind not in known:
            raise JobError("This version can't do this step", retry=False)
        saved = finish(job, known[job.kind](job))
    except Paused as reason:
        log.info("%s: paused until %s, %s", name, reason.until, reason)
        return pause(job, reason), False
    except JobError as error:
        log.warning("%s: %s", name, error)
        return fail(job, str(error), retry=error.retry), False
    except Exception as error:
        log.error("%s: %s", name, where(error))
        return fail(job, "Something went wrong while processing this", retry=True), False
    log.info("%s: %s", name, "done" if saved else "dropped, it isn't ours any more")
    return saved, saved


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        run()
    except Exception as error:
        # Python itself would print the message too.
        log.error("The worker stopped: %s", where(error))
        sys.exit(1)
