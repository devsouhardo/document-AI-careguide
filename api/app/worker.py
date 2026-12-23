"""Background worker: does the waiting work, then exits. The job queue arrives with #12."""

import logging

from app.db import connect

log = logging.getLogger("worker")


def run() -> int:
    """Return how many tasks were done."""
    with connect() as db:
        db.execute("SELECT 1")
    log.info("Connected to the database. No work to do.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
