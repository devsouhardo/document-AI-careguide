"""Applies the SQL files in api/migrations in order, once each. See docs/database.md."""

import hashlib
import logging
from collections.abc import Sequence
from pathlib import Path

import psycopg

from app.settings import get_settings

FOLDER = Path(__file__).resolve().parents[2] / "migrations"
# Any fixed number. It stops two deployments from migrating at the same time.
LOCK = 5_090_009

log = logging.getLogger("migrate")


def files() -> list[Path]:
    return sorted(FOLDER.glob("*.sql"))


def migrate(database_url: str, migrations: Sequence[Path] | None = None) -> list[str]:
    """Bring a database up to date and return what was applied. All of it lands, or none."""
    done = []
    with psycopg.connect(database_url, connect_timeout=10) as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        db.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name text PRIMARY KEY, sha256 text NOT NULL, "
            "applied_at timestamptz NOT NULL DEFAULT now())"
        )
        rows = db.execute("SELECT name, sha256 FROM schema_migrations").fetchall()
        applied: dict[str, str] = dict(rows)
        for path in files() if migrations is None else migrations:
            sql = path.read_text()
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if path.name in applied:
                if applied[path.name] != digest:
                    raise RuntimeError(
                        f"{path.name} changed after it was applied. Add a new migration instead."
                    )
                continue
            db.execute(sql)
            db.execute(
                "INSERT INTO schema_migrations (name, sha256) VALUES (%s, %s)", [path.name, digest]
            )
            done.append(path.name)
    return done


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    log.info("Applied: %s", ", ".join(migrate(get_settings().database_url)) or "nothing new")
