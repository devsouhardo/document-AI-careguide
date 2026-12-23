"""Counts what is used of a free allowance. Every worker shares the same count."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.db import connect

# Google starts its days and months at midnight there.
GOOGLE = ZoneInfo("America/Los_Angeles")


def now() -> datetime:
    return datetime.now(UTC)


def month() -> str:
    return f"{now().astimezone(GOOGLE):%Y-%m}"


def day() -> str:
    return f"{now().astimezone(GOOGLE):%Y-%m-%d}"


def reserve(name: str, period: str, most: int) -> bool:
    """Take one place out of `most`, or say that none is left. One statement, so never too many."""
    with connect() as db:
        row = db.execute(
            "INSERT INTO usage_counts AS counted (name, period, used) "
            "SELECT %(name)s, %(period)s, 1 WHERE %(most)s > 0 "
            "ON CONFLICT (name, period) DO UPDATE SET used = counted.used + 1 "
            "WHERE counted.used < %(most)s RETURNING used",
            {"name": name, "period": period, "most": most},
        ).fetchone()
    return row is not None
