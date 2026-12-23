"""Uploaded files. See docs/uploads.md."""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import AfterValidator, BaseModel, Field

from app import results
from app.auth import Owner, load
from app.checks import duplicates
from app.db import connect
from app.documents import progress, uploads
from app.extraction.tables import SheetReport
from app.jobs import LAST, redo, start_worker
from app.schema.result import Invoice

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
    paused_until: datetime | None = Field(
        description="Set while the file waits for a daily limit to reset"
    )
    paused_why: str | None
    to_review: int = Field(description="How many values and invoices a person should still check")


class Documents(BaseModel):
    documents: list[Document]
    next: UUID | None = Field(description="Send it as `before` for older files. Null at the end")


@router.get("")
def list_documents(
    owner: Owner,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: UUID | None = None,
) -> Documents:
    """Your files, newest first. One whose upload never finished isn't listed."""
    with connect() as db:
        if before:
            load(db, "documents", before, owner)
        rows = progress.newest(db, owner, limit + 1, before)
        counts = progress.to_review(db, [row["id"] for row in rows[:limit]])
    shown = [_shown(row, counts[row["id"]]) for row in rows[:limit]]
    return Documents(documents=shown, next=shown[-1].id if len(rows) > limit else None)


def _shown(row: dict[str, Any], questions: int) -> Document:
    if row["paused_until"] and row["paused_until"] <= datetime.now(UTC):
        # It goes on as soon as a worker takes it.
        row = row | {"paused_until": None, "paused_why": None}
    return Document.model_validate(row | {"to_review": questions})


@router.post("", status_code=201)
def begin_uploads(new: NewFiles, owner: Owner) -> list[Begun]:
    """Return a short-lived upload link for each file, in the same order."""
    with connect() as db:
        begun = [
            uploads.begin(db, owner, file.filename, file.size_bytes, file.sha256)
            for file in new.files
        ]
    return [Begun.model_validate(one) for one in begun]


@router.post("/{document_id}/complete")
def complete_upload(document_id: UUID, owner: Owner) -> Document:
    """Check the stored file and start processing. Calling it again changes nothing."""
    with connect() as db:
        document = load(db, "documents", document_id, owner)
    uploads.complete(document)
    return get_document(document_id, owner)


@router.get("/{document_id}")
def get_document(document_id: UUID, owner: Owner) -> Document:
    with connect() as db:
        document = load(db, "documents", document_id, owner)
        return _shown(document, progress.to_review(db, [document_id])[document_id])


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


class PageProgress(BaseModel):
    page: int
    state: Literal["waiting", "reading", "done", "failed"]
    outcome: Literal["used", "irrelevant", "flagged", "failed"] | None = Field(
        description="What became of the page. Null until the whole file has been put together"
    )
    detail: str | None = Field(description="Why it failed, is flagged or has no invoice")


class DocumentStatus(Document):
    pages: list[PageProgress] = Field(
        description="Every page. Empty for a spreadsheet, and until the file has been opened"
    )


@router.get("/{document_id}/status")
def get_status(document_id: UUID, owner: Owner) -> DocumentStatus:
    """How far the file has got, page by page."""
    document = get_document(document_id, owner)
    with connect() as db:
        pages = progress.pages(db, document_id)
    return DocumentStatus.model_validate(document.model_dump() | {"pages": pages})


class PageChoice(BaseModel):
    choice: Literal["join", "split"]


@router.put("/{document_id}/pages/{page}/start", status_code=202)
def choose_start(
    document_id: UUID, page: Annotated[int, Path(ge=2)], new: PageChoice, owner: Owner
) -> Document:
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


class InvoiceFound(Invoice):
    id: UUID = Field(description="Changes when the file is read or put together again")


class Results(BaseModel):
    """Each value has its own `status`. Only `confirmed` ones may be taken as fact."""

    document_id: UUID
    status: Literal["uploading", "processing", "done", "failed"]
    complete: bool = Field(
        description="False while pages are still being read. Until then each finished page has "
        "invoices of its own, which may still be joined with those of other pages"
    )
    count: int = Field(description="How many invoices there are, on every page of this list")
    invoices: list[InvoiceFound]
    next: int | None = Field(description="Send it as `skip` for more. Null at the end")


@router.get("/{document_id}/results")
def get_results(
    document_id: UUID,
    owner: Owner,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    skip: Annotated[int, Query(ge=0)] = 0,
) -> Results:
    """What was read from the file so far. No invoices is a normal answer."""
    with connect() as db, db.transaction():
        # One moment for all of it, also while a worker is saving more.
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        document = load(db, "documents", document_id, owner)
        found = duplicates.flag(db, document_id, results.load(db, document_id)).invoices
        ids = results.ids(db, document_id)
    last = skip + limit
    return Results(
        document_id=document_id,
        status=document["status"],
        complete=document["status"] == "done",
        count=len(found),
        invoices=[
            InvoiceFound.model_validate({"id": one, **dict(invoice)})
            for one, invoice in list(zip(ids, found, strict=True))[skip:last]
        ],
        next=last if last < len(found) else None,
    )
