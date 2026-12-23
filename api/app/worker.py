"""Background worker: does the waiting work, then exits. See docs/jobs.md."""

import logging
import time
import traceback
from collections.abc import Mapping
from datetime import timedelta

from app.documents.uploads import remove_unfinished
from app.extraction import steps as extraction
from app.files import steps as files
from app.jobs import Job, JobError, Step, start_worker
from app.jobs.limits import Paused
from app.jobs.queue import TRIES, claim, fail, finish, next_due, pause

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
}

# Cloud Run stops a job after 30 minutes. Hand over before that, never in the middle of a task.
SHIFT = timedelta(minutes=20)
# The longest sleep before looking again, in case another worker finished what was left.
NAP = timedelta(seconds=10)
# A longer wait means that a daily limit is reached. Don't keep the database awake for that: the
# daily start in infra/setup.sh goes on with the work.
PATIENCE = timedelta(minutes=5)


def run(known: Mapping[str, Step] = STEPS, shift: timedelta = SHIFT) -> int:
    """Return how many tasks were done."""
    if removed := remove_unfinished():
        log.info("Removed unfinished uploads: %d", removed)
    done = 0
    ends = time.monotonic() + shift.total_seconds()
    while True:
        wait = next_due()
        if wait is None:
            log.info("No work left. Tasks done: %d", done)
            return done
        if wait > PATIENCE:
            log.info("The rest waits for a limit to reset. Tasks done: %d", done)
            return done
        if time.monotonic() >= ends:
            log.info("Handing over to a new worker. Tasks done: %d", done)
            start_worker()
            return done
        if wait > timedelta(0):
            time.sleep(min(wait, NAP).total_seconds())
        elif job := claim():
            done += _do(job, known)


def _do(job: Job, known: Mapping[str, Step]) -> bool:
    name = f"{job.kind} {job.document_id} page {job.page_number} try {job.attempts}"
    if job.attempts > TRIES:
        # Each try ended without a word, so the worker itself died: most likely out of memory.
        fail(job, "Processing stopped unexpectedly every time it was tried", retry=False)
        log.error("%s: gave up, its workers died", name)
        return False
    try:
        if job.kind not in known:
            raise JobError("This version can't do this step", retry=False)
        saved = finish(job, known[job.kind](job))
    except Paused as reason:
        log.info("%s: paused until %s, %s", name, reason.until, reason)
        pause(job, reason)
        return False
    except JobError as error:
        log.warning("%s: %s", name, error)
        fail(job, str(error), retry=error.retry)
        return False
    except Exception as error:
        # An error's message may quote the file, so log only its type and where it happened.
        where = "".join(traceback.format_tb(error.__traceback__))
        log.error("%s: %s\n%s", name, type(error).__name__, where)
        fail(job, "Something went wrong while processing this", retry=True)
        return False
    log.info("%s: %s", name, "done" if saved else "dropped, another worker took over")
    return saved


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
