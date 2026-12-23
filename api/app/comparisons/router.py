"""Comparing two files."""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.auth import Owner, load
from app.comparisons import store
from app.comparisons.model import Compared, Side
from app.db import Connection, connect

router = APIRouter(prefix="/comparisons", tags=["comparisons"])


class Two(BaseModel):
    left_document_id: UUID
    right_document_id: UUID


class ComparedFile(BaseModel):
    document_id: UUID
    filename: str
    unread: list[str] = Field(
        description="What couldn't be read. An invoice that seems to be missing may be there"
    )


class Comparison(Compared):
    """What two files agree on and what they don't. Only `matched` and `different` rest on
    confirmed values. Everything else is a question for a person."""

    id: UUID
    created_at: datetime
    current: bool = Field(
        description="False once a file was read again or corrected. The answer is then about "
        "earlier values, and its positions may point at other invoices"
    )
    outdated: str | None = Field(description="Why it isn't current")
    left: ComparedFile
    right: ComparedFile


@router.post("", status_code=201)
def compare_files(two: Two, owner: Owner, response: Response) -> Comparison:
    """Compare two files that have been read. Asking again gives the same answer, with status
    200, until one of them changes."""
    with connect() as turn, connect() as db:
        store.wait_for_turn(turn, owner, two.left_document_id, two.right_document_id)
        return _compared(db, two, owner, response)


def _compared(db: Connection, two: Two, owner: str, response: Response) -> Comparison:
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        files = [
            load(db, "documents", one, owner)
            for one in (two.left_document_id, two.right_document_id)
        ]
        if files[0]["id"] == files[1]["id"]:
            raise HTTPException(422, "Choose two different files")
        for file in files:
            _refuse_unread(file)
        made, is_new = store.make(db, owner, files[0]["id"], files[1]["id"])
        if not is_new:
            response.status_code = 200
        return _shown(db, load(db, "comparisons", made, owner), owner)


@router.get("/{comparison_id}")
def get_comparison(comparison_id: UUID, owner: Owner) -> Comparison:
    with connect() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return _shown(db, load(db, "comparisons", comparison_id, owner), owner)


def _refuse_unread(file: dict[str, Any]) -> None:
    """Half a file would look like one with missing invoices."""
    if file["status"] == "failed":
        raise HTTPException(409, f"{file['filename']} couldn't be read, so it can't be compared")
    if file["status"] != "done":
        raise HTTPException(409, f"{file['filename']} is still being read")


def _shown(db: Connection, row: dict[str, Any], owner: str) -> Comparison:
    saved = store.Saved.model_validate(row["result"], strict=False)
    files: dict[Side, dict[str, Any]] = {
        "left": load(db, "documents", row["left_document_id"], owner),
        "right": load(db, "documents", row["right_document_id"], owner),
    }
    why = store.outdated(db, saved, files)

    def file(side: Side, was: store.Source) -> ComparedFile:
        return ComparedFile(
            document_id=files[side]["id"], filename=files[side]["filename"], unread=was.unread
        )

    return Comparison(
        id=row["id"],
        created_at=row["created_at"],
        current=why is None,
        outdated=why,
        left=file("left", saved.left),
        right=file("right", saved.right),
        counts=saved.compared.counts,
        invoices=saved.compared.invoices,
    )
