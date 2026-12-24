"""Puts the demo account's files there, exactly as `scripts/seed_demo.py` saved them.

They were read once, with real replies of the AI. Everything that came out of it is in `api/demo`,
so nothing is read again here. See docs/demo.md.
"""

import json
import logging
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

from app.comparisons import store
from app.db import Connection, connect
from app.documents import deletion
from app.jobs import limits
from app.logs import where
from app.settings import get_settings
from app.storage import bucket, folder

log = logging.getLogger("demo")

FOLDER = Path(__file__).resolve().parents[2] / "demo"
ROWS, FILES = FOLDER / "rows.json", FOLDER / "files"
# In the snapshot. The real account takes its place.
OWNER = "demo"
# In an order in which every row finds what it points at. Corrections and invoices point at each
# other, so corrections get their invoice at the end.
TABLES = (
    *("documents", "corrections", "invoices", "line_items", "evidence", "check_results"),
    *("invoice_checks", "pages", "page_outcomes", "page_choices", "sheets", "ai_calls"),
    *("ocr_results", "jobs", "processing_history"),
)
TYPES = {".webp": "image/webp", ".json": "application/json"}
# Any fixed number. Two people may press the button at once.
LOCK = 51
UUIDS = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


@cache
def _snapshot() -> str:
    return ROWS.read_text()


def reset(owner: str) -> None:
    """Delete every file and key of this account, and put the samples there as new files. Until
    the last moment everyone still sees what was there before."""
    rows, compared, documents = _rows(owner)
    _store(documents)
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        old = db.execute(
            "SELECT id FROM documents WHERE owner_id = %s ORDER BY id FOR UPDATE", [owner]
        ).fetchall()
        for row in old:
            deletion.forget(db, row["id"])
        # A key that one visitor made would let them watch the next one.
        db.execute("DELETE FROM access_keys WHERE owner_id = %s", [owner])
        _insert(db, rows)
        # Worked out again, because it rests on the IDs of the invoices. It needs no AI.
        for left, right in compared:
            store.make(db, owner, left, right)
    log.info("The demo is back as it was")


def reset_daily() -> bool:
    """Put the demo back once a day, whoever starts the first worker. False when that was done."""
    owner = get_settings().demo_owner
    today = limits.day()
    if not owner or not limits.reserve("demo_daily", today, 1):
        return False
    try:
        reset(owner)
    except Exception:
        # The next worker tries again.
        limits.give_back("demo_daily", today)
        raise
    return True


def _rows(
    owner: str,
) -> tuple[dict[str, list[dict[str, Any]]], list[tuple[UUID, UUID]], dict[str, UUID]]:
    """The rows with IDs of their own and as if they were made today, the files to compare, and the
    new ID of each file.

    The IDs must be new, because the folders of the old ones are emptied after this."""
    new: dict[str, str] = {}
    text = UUIDS.sub(lambda old: new.setdefault(old[0], str(uuid4())), _snapshot())
    whole = json.loads(text)
    later = datetime.now(UTC) - datetime.fromisoformat(whole["taken_at"])
    for rows in whole["tables"].values():
        for row in rows:
            for name, value in row.items():
                if name in ("owner_id", "created_by"):
                    row[name] = owner
                elif value and (name.endswith("_at") or name == "run_after"):
                    row[name] = (datetime.fromisoformat(value) + later).isoformat()
    documents = {one.name: UUID(new[one.name]) for one in FILES.iterdir()}
    compared = [(UUID(left), UUID(right)) for left, right in whole["compared"]]
    return whole["tables"], compared, documents


def _store(documents: dict[str, UUID]) -> None:
    """Fill the new folders. If this stops halfway, the bucket's own rule deletes what is left."""

    def send(path: Path) -> None:
        old, _, name = path.relative_to(FILES).as_posix().partition("/")
        blob = bucket().blob(f"{folder(documents[old])}{name}")
        kind = TYPES.get(path.suffix, "application/octet-stream")
        blob.upload_from_filename(path, content_type=kind, timeout=30)

    with ThreadPoolExecutor(8) as pool:
        for _ in pool.map(send, [path for path in FILES.rglob("*") if path.is_file()]):
            pass


def _insert(db: Connection, tables: dict[str, list[dict[str, Any]]]) -> None:
    about = [(row["invoice_id"], row["id"]) for row in tables["corrections"]]
    for name in TABLES:
        rows = tables[name]
        if not rows:
            continue
        if name == "corrections":
            rows = [row | {"invoice_id": None} for row in rows]
        # Only what the snapshot has, so that a newer column gets its default.
        columns = sql.SQL(", ").join(map(sql.Identifier, rows[0]))
        db.execute(
            sql.SQL(
                "INSERT INTO {0} ({1}) SELECT {1} FROM jsonb_populate_recordset(NULL::{0}, %s)"
            ).format(sql.Identifier(name), columns),
            [Jsonb(rows)],
        )
    with db.cursor() as cursor:
        cursor.executemany("UPDATE corrections SET invoice_id = %s WHERE id = %s", about)


def main() -> None:
    """Runs after every deployment, so that one with a snapshot that doesn't fit fails. With
    `daily` it only does so once a day, for `make dev`."""
    owner = get_settings().demo_owner
    if not owner:
        print("Skipped: DEMO_OWNER isn't set")
    elif sys.argv[1:] != ["daily"]:
        reset(owner)
        print("The demo is ready")
    elif reset_daily():
        print("The demo is ready")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        main()
    except Exception as error:
        # Python itself would print the message too.
        log.error("The demo could not be put back: %s", where(error))
        sys.exit(1)
