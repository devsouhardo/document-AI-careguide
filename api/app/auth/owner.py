"""The only way an endpoint loads a record. It can't be called without an owner."""

from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException
from psycopg import sql

from app.db import Connection

type Table = Literal[
    "documents", "invoices", "comparisons", "corrections", "access_keys", "suggestions"
]


def load(db: Connection, table: Table, record: UUID, owner: str) -> dict[str, Any]:
    """Return the row. Someone else's record and one that doesn't exist look the same."""
    row = db.execute(
        sql.SQL("SELECT * FROM {} WHERE id = %s AND owner_id = %s").format(sql.Identifier(table)),
        [record, owner],
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Not found")
    return row
