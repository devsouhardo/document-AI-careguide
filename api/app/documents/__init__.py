"""Uploaded files. See docs/uploads.md."""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path
from pydantic import AfterValidator, BaseModel, Field

from app import results
from app.auth import Owner, load
from app.checks import duplicates
from app.db import connect
from app.documents import uploads
from app.extraction.tables import SheetReport
from app.jobs import LAST, redo, start_worker
from app.schema.result import DocumentResult

router = APIRouter(prefix="/documents", tags=["documents"])


def _bare_name(name: str) -> str:
    """Only the name, for showing. Never a folder, and never used to find the stored file."""
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", re.split(r"[/\\]", name)[-1])
    if not name.strip():
        raise ValueError("a file needs a name")
    return name.strip()


class NewFile(BaseModel):
    filename: Annotated[str, Field(max_length=255), AfterValidator(_bare_name)]
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class NewFiles(BaseModel):
    files: list[NewFile] = Field(min_length=1, max_length=20)


class UploadLink(BaseModel):
    """Send the file with PUT and exactly these headers."""

    url: str
    headers: dict[str, str]


class Begun(BaseModel):
    """Either an ID with a link, or the reason this one file can't be uploaded."""

    filename: str
    id: UUID | None = None
    upload: UploadLink | None = None
    error: str | None = None
    duplicate_of: UUID | None = None


class Document(BaseModel):
    id: UUID
    filename: str
    status: Literal["uploading", "processing", "done", "failed"]
    page_count: int | None
    error: str | None
    created_at: datetime
    # Set while the file waits for a daily limit to reset.
    paused_until: datetime | None
    paused_why: str | None


@router.post("", status_code=201)
def begin_uploads(new: NewFiles, owner: Owner) -> list[Begun]:
    """Return a short-lived upload link for each file, in the same order."""
    with connect() as db:
        begun = [
            uploads.begin(db, owner, file.filename, file.size_bytes, file.sha256)
            for file in new.files
        ]
    return [Begun.model_validate(one) for one in begun]


@router.post("/{document_id}/complete", response_model=Document)
def complete_upload(document_id: UUID, owner: Owner) -> dict[str, Any]:
    """Check the stored file and start processing. Calling it again changes nothing."""
    with connect() as db:
        document = load(db, "documents", document_id, owner)
    uploads.complete(document)
    return get_document(document_id, owner)


@router.get("/{document_id}", response_model=Document)
def get_document(document_id: UUID, owner: Owner) -> dict[str, Any]:
    with connect() as db:
        document = load(db, "documents", document_id, owner)
    if document["paused_until"] and document["paused_until"] <= datetime.now(UTC):
        # It goes on as soon as a worker takes it.
        document |= {"paused_until": None, "paused_why": None}
    return document


@router.get("/{document_id}/sheets")
def get_sheets(document_id: UUID, owner: Owner) -> list[SheetReport]:
    """What became of each sheet of a spreadsheet. Empty for every other kind of file."""
    with connect() as db:
        load(db, "documents", document_id, owner)
        rows = db.execute(
            "SELECT name, state, why, rows_used, rows_skipped FROM sheets WHERE document_id = %s "
            "ORDER BY position",
            [document_id],
        ).fetchall()
    return [SheetReport.model_validate(row) for row in rows]


class PageOutcome(BaseModel):
    page: int
    outcome: Literal["used", "irrelevant", "flagged", "failed"]
    detail: str | None


@router.get("/{document_id}/pages")
def get_pages(document_id: UUID, owner: Owner) -> list[PageOutcome]:
    """What became of each page, once the file has been read. Empty for a spreadsheet."""
    with connect() as db:
        load(db, "documents", document_id, owner)
        rows = db.execute(
            "SELECT page_number AS page, outcome, detail FROM page_outcomes "
            "WHERE document_id = %s ORDER BY page_number",
            [document_id],
        ).fetchall()
    return [PageOutcome.model_validate(row) for row in rows]


class PageChoice(BaseModel):
    choice: Literal["join", "split"]


@router.put("/{document_id}/pages/{page}/start", status_code=202, response_model=Document)
def choose_start(
    document_id: UUID, page: Annotated[int, Path(ge=2)], new: PageChoice, owner: Owner
) -> dict[str, Any]:
    """Say whether this page goes on with the invoice before it or begins another one. The file is
    put together again, without any new reading."""
    with connect() as db:
        document = load(db, "documents", document_id, owner)
        if page > (document["page_count"] or 0):
            raise HTTPException(404, "This file has no such page")
        rebuilt = db.execute(
            "UPDATE documents SET status = 'processing', finished_at = NULL "
            "WHERE id = %s AND status = 'done' RETURNING id",
            [document_id],
        ).fetchone()
        if not rebuilt:
            raise HTTPException(409, "This file is still being read")
        db.execute(
            "INSERT INTO page_choices (owner_id, document_id, page_number, choice) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (document_id, page_number) "
            "DO UPDATE SET choice = excluded.choice, created_at = now()",
            [owner, document_id, page, new.choice],
        )
        redo(db, owner, document_id, LAST, None)
    start_worker()
    return get_document(document_id, owner)


@router.get("/{document_id}/result")
def get_result(document_id: UUID, owner: Owner) -> DocumentResult:
    """What was read from the file, once it has been. No invoices is a normal answer."""
    with connect() as db:
        document = load(db, "documents", document_id, owner)
        if document["status"] != "done":
            raise HTTPException(409, "This file hasn't been read")
        return duplicates.flag(db, document_id, results.load(db, document_id))
