"""Background worker: does the waiting work, then exits. The job queue arrives with #12."""

import logging

import psycopg

from app.settings import get_settings

log = logging.getLogger("worker")


def run() -> int:
    """Return how many tasks were done."""
    with psycopg.connect(get_settings().database_url, connect_timeout=10) as connection:
        connection.execute("SELECT 1")
    log.info("Connected to the database. No work to do.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
