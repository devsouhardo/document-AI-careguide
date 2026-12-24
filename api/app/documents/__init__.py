"""Uploaded files. See docs/uploads.md."""

import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import AfterValidator, BaseModel, Field

from app import results
from app.auth import Owner, load
from app.corrections.router import InvoiceFound, LostCorrection, found, lost
from app.db import Connection, connect
from app.documents import again, deletion, progress, uploads
from app.extraction.tables import SheetReport
from app.files.steps import image_key
from app.jobs import LAST, redo, start_worker
from app.logs import where
from app.settings import get_settings
from app.storage import view_link

log = logging.getLogger("documents")

router = APIRouter(prefix="/documents", tags=["documents"])

# Long enough to look at a page, short enough that a copied link is soon useless.
PICTURE_LASTS = timedelta(minutes=15)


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
    """Either an ID with a link, or the reason this one file can't be uploaded. An ID without a
    link means that the file has arrived already, so go on with `complete`."""

    filename: str
    id: UUID | None = None
    upload: UploadLink | None = None
    error: str | None = None
    duplicate_of: UUID | None = None


class Reading(BaseModel):
    pages_finished: int = Field(description="Pages that were read, or given up on")
    seconds_left: int | None = Field(
        description="About how long the other pages need, at the pace of this file so far. Null "
        "while nothing tells: before the first page is finished, after the last, and in a pause"
    )


class Document(BaseModel):
    id: UUID
    filename: str
    status: Literal["uploading", "processing", "done", "failed"]
    page_count: int | None
    error: str | None
    created_at: datetime
    kept_until: datetime = Field(
        description="Within a day after this, the file and everything read from it are deleted"
    )
    paused_until: datetime | None = Field(
        description="Set while the file waits for a daily limit to reset"
    )
    paused_why: str | None
    reading: Reading | None = Field(
        description="How far a file with pages has got. Null unless it is being read, and until "
        "it has been opened"
    )
    invoices: int | None = Field(
        description="How many invoices were found. Null until the whole file has been read"
    )
    to_review: int = Field(
        description="How many questions a person should still answer. While a file is read, "
        "only corrections that no longer fit: values are asked about when it is finished"
    )


class Documents(BaseModel):
    documents: list[Document]
    next: UUID | None = Field(description="Send it as `before` for older files. Null at the end")
    kept_days: int = Field(description="How many days after its upload a file is deleted")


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
        shown = _shown(db, rows[:limit])
    return Documents(
        documents=shown,
        next=shown[-1].id if len(rows) > limit else None,
        kept_days=get_settings().files_kept_days,
    )


def _shown(db: Connection, rows: Sequence[dict[str, Any]]) -> list[Document]:
    ids = [row["id"] for row in rows]
    counts, reading = progress.to_review(db, ids), progress.under_way(db, ids)
    invoices = progress.invoices(db, ids)
    now, kept = datetime.now(UTC), timedelta(days=get_settings().files_kept_days)
    shown = []
    for row in rows:
        more = {
            "invoices": invoices.get(row["id"]),
            "to_review": counts[row["id"]],
            "reading": reading.get(row["id"]),
            "kept_until": row["created_at"] + kept,
        }
        if row["paused_until"] and row["paused_until"] <= now:
            # It goes on as soon as a worker takes it.
            more |= {"paused_until": None, "paused_why": None}
        shown.append(Document.model_validate(row | more))
    return shown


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
        [document] = _shown(db, [load(db, "documents", document_id, owner)])
    return document


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: UUID, owner: Owner) -> None:
    """Delete a file for good, also while it is being read, with everything read from it, every
    correction, and every comparison with it."""
    with connect() as db:
        load(db, "documents", document_id, owner)
        deletion.forget(db, document_id)
    try:
        start_worker()
    except Exception as error:
        # It is gone for everyone already. The next worker empties its folder in storage.
        log.error("The worker could not be started: %s", where(error))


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

    attempts: int = Field(description="How often it failed for the reason in `detail`")


class DocumentStatus(Document):
    attempts: int = Field(
        description="How often the whole file failed for the reason in `error`. 0 when only "
        "pages failed"
    )
    can_read_again: bool = Field(description="False while it is being read, and if it wasn't kept")
    pages: list[PageProgress] = Field(
        description="Every page. Empty for a spreadsheet, and until the file has been opened"
    )


@router.get("/{document_id}/status")
def get_status(document_id: UUID, owner: Owner) -> DocumentStatus:
    """How far the file has got, page by page."""
    document = get_document(document_id, owner)
    with connect() as db:
        found = {
            "pages": progress.pages(db, document_id),
            "attempts": progress.attempts(db, document_id, document.error),
            "can_read_again": document.status in ("done", "failed")
            and again.has_tasks(db, document_id),
        }
    return DocumentStatus.model_validate(document.model_dump() | found)


class ReadAgain(BaseModel):
    what: Literal["failed", "all"] = Field(
        description="Only what failed, or the whole file from the start"
    )
    fresh: bool = Field(
        default=False,
        description="Ask the AI and OCR again instead of using their saved answers",
    )


@router.post("/{document_id}/reprocess", status_code=202)
def reprocess(document_id: UUID, new: ReadAgain, owner: Owner) -> Document:
    """Read a file again. The result there is now stays until the new one is ready, and every
    correction is kept. Does nothing while the file is being read."""
    with connect() as db:
        started = again.begin(
            db, load(db, "documents", document_id, owner), new.what, fresh=new.fresh
        )
    if started:
        start_worker()
    return get_document(document_id, owner)


class PagePicture(BaseModel):
    """The page as it was read. The boxes in the results are fractions of this picture."""

    url: str = Field(description="Works for 15 minutes, for whoever has it")
    width: float = Field(description="Of the page, in points. Only the proportions matter")
    height: float


@router.get("/{document_id}/pages/{page}/image")
def get_picture(document_id: UUID, page: Annotated[int, Path(ge=1)], owner: Owner) -> PagePicture:
    with connect() as db:
        load(db, "documents", document_id, owner)
        size = db.execute(
            "SELECT width, height FROM pages WHERE document_id = %s AND page_number = %s",
            [document_id, page],
        ).fetchone()
    if size is None:
        raise HTTPException(404, "There is no picture of this page")
    return PagePicture(url=view_link(image_key(document_id, page), PICTURE_LASTS), **size)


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
            # It may have been deleted since.
            load(db, "documents", document_id, owner)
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
    lost_corrections: list[LostCorrection] = Field(
        description="Decisions about values that are gone since the file was read again"
    )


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
        every = [one for one, _ in results.revisions(db, document_id)]
        last = skip + limit
        invoices = found(db, document_id, every[skip:last])
        gone = lost(db, document_id)
    return Results(
        document_id=document_id,
        status=document["status"],
        complete=document["status"] == "done",
        count=len(every),
        invoices=invoices,
        next=last if last < len(every) else None,
        lost_corrections=gone,
    )
