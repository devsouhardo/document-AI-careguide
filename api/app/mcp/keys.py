"""The keys that a person gives to their agents. Only the website can make or cancel one."""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import AfterValidator, BaseModel, Field

from app.auth import Owner, load
from app.db import Connection, connect
from app.mcp import hidden
from app.mcp.guesses import guesses

router = APIRouter(tags=["agents"])

type Access = Literal["read_only", "full"]
type Outcome = Literal["ok", "not_found", "wrong_input", "refused", "error"]

# The start says whose key it is, so that a scan for secrets can recognise one. The rest is 192
# random bits, far too many to guess. .gitleaks.toml has the same pattern.
START = "cgk_"
SHAPE = re.compile(rf"{START}[0-9a-f]{{48}}")
MOST_KEYS = 10
CALLS_SHOWN = 50
DAYS_KEPT = 90


def _name(text: str) -> str:
    """In one line, and without what nobody can see."""
    text = " ".join(hidden.replace(text, "").split())
    if not text:
        raise ValueError("a key needs a name")
    return text


class NewKey(BaseModel):
    name: Annotated[str, Field(max_length=60), AfterValidator(_name)]
    access: Access = "read_only"


class AccessKey(BaseModel):
    id: UUID
    name: str
    access: Access = Field(
        description="`full` can also upload files and suggest corrections. Neither can approve"
    )
    created_at: datetime
    last_used_at: datetime | None


class MadeKey(AccessKey):
    key: str = Field(description="Shown only now. It can't be looked up again")


class AccessKeys(BaseModel):
    keys: list[AccessKey] = Field(description="Those that work, oldest first")
    most: int = Field(description="How many one person can have")


class AgentCall(BaseModel):
    key_name: str
    tool: str
    outcome: Outcome
    at: datetime


@dataclass(frozen=True)
class Caller:
    """Whose agent is asking, and with which key."""

    owner: str
    key: UUID
    access: Access


@router.get("/agent-keys")
def list_keys(owner: Owner) -> AccessKeys:
    with connect() as db:
        rows = _working(db, owner)
    return AccessKeys(keys=[AccessKey.model_validate(row) for row in rows], most=MOST_KEYS)


@router.post("/agent-keys", status_code=201)
def make_key(new: NewKey, owner: Owner) -> MadeKey:
    key = START + secrets.token_hex(24)
    with connect() as db:
        # Two requests at once can't both make the last one.
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 48))", [owner])
        if len(_working(db, owner)) >= MOST_KEYS:
            raise HTTPException(409, f"You can have {MOST_KEYS} keys. Cancel one first")
        row = db.execute(
            "INSERT INTO access_keys (owner_id, name, key_hash, access) VALUES (%s, %s, %s, %s) "
            "RETURNING *",
            [owner, new.name, _hash(key), new.access],
        ).fetchone()
    return MadeKey.model_validate({**(row or {}), "key": key})


@router.delete("/agent-keys/{key_id}", status_code=204)
def cancel_key(key_id: UUID, owner: Owner) -> Response:
    """It stops working at once, for good, and what its agent suggested isn't shown any more.
    Cancelling it again changes nothing."""
    with connect() as db:
        load(db, "access_keys", key_id, owner)
        db.execute(
            "UPDATE access_keys SET cancelled_at = now() WHERE id = %s AND cancelled_at IS NULL",
            [key_id],
        )
    return Response(status_code=204)


@router.get("/agent-calls")
def list_calls(owner: Owner) -> list[AgentCall]:
    """The latest calls of your agents, newest first."""
    with connect() as db:
        rows = db.execute(
            "SELECT access_keys.name AS key_name, tool, outcome, agent_calls.created_at AS at "
            "FROM agent_calls JOIN access_keys ON access_keys.id = key_id "
            "WHERE agent_calls.owner_id = %s ORDER BY agent_calls.id DESC LIMIT %s",
            [owner, CALLS_SHOWN],
        ).fetchall()
    return [AgentCall.model_validate(row) for row in rows]


class TooManyGuesses(Exception):
    """Too many wrong keys came from the same address in this minute."""


def caller(key: str, address: str) -> Caller | None:
    """Whose key this is, or None. Asked on every call and never remembered, so a cancelled key
    fails on the next one.

    The database compares only hashes. How long that takes says nothing about a key, because
    nobody can choose what the hash of a guess begins with."""
    # Most wrong keys end here, without waking the database.
    if not SHAPE.fullmatch(key) or guesses.is_wrong(_hash(key)):
        return None
    if not guesses.may_try(_hash(key), address):
        raise TooManyGuesses
    with connect() as db:
        row = db.execute(
            "UPDATE access_keys SET last_used_at = now() "
            "WHERE key_hash = %s AND cancelled_at IS NULL RETURNING id, owner_id, access",
            [_hash(key)],
        ).fetchone()
    guesses.learn(_hash(key), address, works=row is not None)
    return Caller(row["owner_id"], row["id"], row["access"]) if row else None


def record(who: Caller, tool: str, outcome: Outcome) -> None:
    """Keep that a tool was called, for some months. Never what was asked or found."""
    with connect() as db:
        db.execute(
            "INSERT INTO agent_calls (owner_id, key_id, tool, outcome) VALUES (%s, %s, %s, %s)",
            [who.owner, who.key, tool, outcome],
        )
        # Each call adds one row and can remove ten, so old ones never pile up. The oldest have the
        # lowest IDs, so this looks at no others.
        db.execute(
            "DELETE FROM agent_calls WHERE id = ANY(ARRAY("
            "SELECT id FROM agent_calls ORDER BY id LIMIT 10)) "
            "AND created_at < now() - make_interval(days => %s)",
            [DAYS_KEPT],
        )


def _working(db: Connection, owner: str) -> list[dict[str, object]]:
    return db.execute(
        "SELECT * FROM access_keys WHERE owner_id = %s AND cancelled_at IS NULL "
        "ORDER BY created_at, id",
        [owner],
    ).fetchall()


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
