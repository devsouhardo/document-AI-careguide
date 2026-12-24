"""Keeps the work inside Google's free limits. Every worker shares the same counts.

When a limit is reached, the work pauses until the limit resets. docs/jobs.md explains it.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.db import Connection, connect
from app.settings import get_settings

# Google starts its days and months at midnight there.
GOOGLE = ZoneInfo("America/Los_Angeles")
MINUTE = timedelta(minutes=1)
# A pause up to this long goes unseen. A person is told about a longer one.
SHORT = timedelta(minutes=2)
# After this many refusals in a row it can't be the limit for a minute.
REFUSALS = 3

BUSY = "Many files are being read right now"
USED_UP = "Today's free AI readings are used up"


class Paused(Exception):
    """A limit is reached. The task isn't at fault, and goes on at `until`."""

    def __init__(self, why: str, until: datetime, *, owner_only: bool = False) -> None:
        super().__init__(why)
        self.until = until
        # Whether the limit is this person's own. Otherwise it stops the same work for everyone.
        self.owner_only = owner_only

    @property
    def wait(self) -> timedelta:
        return max(self.until - now(), timedelta(0))


def now() -> datetime:
    return datetime.now(UTC)


def month() -> str:
    return f"{now().astimezone(GOOGLE):%Y-%m}"


def day(at: datetime | None = None) -> str:
    return f"{(at or now()).astimezone(GOOGLE):%Y-%m-%d}"


def tomorrow(at: datetime | None = None) -> datetime:
    """When the counts for a day start again."""
    after = (at or now()).astimezone(GOOGLE).date() + timedelta(days=1)
    return datetime.combine(after, time(), GOOGLE).astimezone(UTC)


def reserve(name: str, period: str, most: int) -> bool:
    """Take one place out of `most`, or say that none is left."""
    with connect() as db:
        return _reserve(db, name, period, most)


def give_back(name: str, period: str) -> None:
    """Undo one `reserve`, when what it was for didn't happen."""
    with connect() as db:
        db.execute(
            "UPDATE usage_counts SET used = used - 1 WHERE name = %s AND period = %s AND used > 0",
            [name, period],
        )


def _reserve(db: Connection, name: str, period: str, most: int) -> bool:
    # One statement, so two workers can't both take the last place.
    row = db.execute(
        "INSERT INTO usage_counts AS counted (name, period, used) "
        "SELECT %(name)s, %(period)s, 1 WHERE %(most)s > 0 "
        "ON CONFLICT (name, period) DO UPDATE SET used = counted.used + 1 "
        "WHERE counted.used < %(most)s RETURNING used",
        {"name": name, "period": period, "most": most},
    ).fetchone()
    return row is not None


def take_page(owner_id: str) -> None:
    """Count one page for this person, or raise `Paused`. So one person can't use up the day."""
    most = get_settings().pages_a_day_each
    at = now()
    if not reserve(f"pages:{owner_id}", day(at), most):
        why = f"You've reached today's limit of {most} pages"
        raise Paused(why, tomorrow(at), owner_only=True)


def take_file(db: Connection, owner_id: str) -> str | None:
    """Count one upload for this person, or say why there can't be another one today."""
    most = get_settings().files_a_day_each
    if _reserve(db, f"files:{owner_id}", day(), most):
        return None
    return f"You've reached today's limit of {most} files. Upload it tomorrow"


def take_suggestion(db: Connection, owner_id: str) -> str | None:
    """Count one suggestion of this person's agents, or say why there can't be more today."""
    most, at = get_settings().suggestions_a_day_each, now()
    if _reserve(db, f"suggestions:{owner_id}", day(at), most):
        return None
    again = f"{tomorrow(at):%Y-%m-%d %H:%M} UTC"
    return f"This person's agents have made today's {most} suggestions. They can go on at {again}"


def take_call(model: str) -> datetime:
    """Count one request to this model before it is sent, or raise `Paused`. Returns the time
    it is counted at."""
    a_minute, a_day = get_settings().ai_limits[model]
    with connect() as db:
        row = _locked(db, model)
        # Read after the lock, so that the times are in order.
        at = now()
        if row["paused_until"] and row["paused_until"] > at:
            raise Paused(row["paused_why"], row["paused_until"])
        # The last 60 seconds, whenever Google's own minute may start.
        recent = [sent for sent in row["recent"] if sent > at - MINUTE]
        if len(recent) >= a_minute:
            raise Paused(BUSY, recent[-a_minute] + MINUTE)
        if not _reserve(db, model, day(at), a_day):
            # The day that is used up, even if midnight has passed since.
            raise Paused(USED_UP, tomorrow(at))
        db.execute("UPDATE ai_limits SET recent = %s WHERE model = %s", [[*recent, at], model])
    return at


def refused(model: str, *, for_today: bool, wait: timedelta | None = None) -> Paused:
    """Google says that a limit is reached, whatever our own count is. Stop asking for a while:
    for as long as Google says, or else for a minute."""
    with connect() as db:
        row = _locked(db, model)
        if row["paused_until"] and row["paused_until"] > now():
            # Another worker heard it first.
            return Paused(row["paused_why"], row["paused_until"])
        # With a time it is surely the limit for a minute, however often it comes.
        refusals = row["refusals"] + (wait is None)
        for_today = for_today or refusals >= REFUSALS
        pause = Paused(BUSY, min(now() + (wait or MINUTE), tomorrow()))
        if for_today:
            pause = Paused(USED_UP, tomorrow())
        # Google doesn't count a request that it refused. If we did, the next one would have to wait
        # for our own minute, and not only until Google says.
        recent = row["recent"][:-1] if wait else row["recent"]
        db.execute(
            "UPDATE ai_limits SET paused_until = %s, paused_why = %s, refusals = %s, recent = %s "
            "WHERE model = %s",
            [pause.until, str(pause), 0 if for_today else refusals, recent, model],
        )
    return pause


def answered(model: str) -> None:
    """Forget the refusals before this answer."""
    with connect() as db:
        db.execute("UPDATE ai_limits SET refusals = 0 WHERE model = %s AND refusals > 0", [model])


def _locked(db: Connection, model: str) -> dict[str, Any]:
    db.execute("INSERT INTO ai_limits (model) VALUES (%s) ON CONFLICT DO NOTHING", [model])
    row = db.execute("SELECT * FROM ai_limits WHERE model = %s FOR UPDATE", [model]).fetchone()
    assert row  # noqa: S101 - it was just added
    return row
