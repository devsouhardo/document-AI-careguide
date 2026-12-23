"""The first steps for every file: open it, then read each page."""

import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol
from uuid import UUID

from google.api_core.exceptions import NotFound

from app.db import Connection, connect
from app.files import ocr, pdf, pictures, route, sheets
from app.files.page import WORDS, PageContent, UnreadableFile
from app.files.route import Route
from app.jobs import LAST, Job, JobError, Save, add, redo
from app.storage import bucket

OPEN, READ, SCAN = "open_file", "read_page", "scan_page"
# What follows, in app/extraction/steps.py.
EXTRACT, BUILD, SHEETS = "extract_page", LAST, "read_sheets"
MOST_PAGES = 1000

# The last file used, kept because a worker usually reads many pages of the same one.
_folder = Path(tempfile.gettempdir()) / f"careguide-worker-{os.getpid()}"


def open_file(job: Job) -> Save:
    """Check that the file opens, count its pages and queue one task for each."""
    if kind_of(job.document_id) in (sheets.XLSX, sheets.XLS, sheets.CSV):
        # A spreadsheet has no pages. It is read in one go.
        return lambda db: add(db, job.owner_id, job.document_id, SHEETS)
    try:
        pages = _reader(job.document_id).count_pages(download(job.document_id))
    except UnreadableFile as error:
        raise JobError(str(error), retry=False) from error
    if pages == 0:
        raise JobError("This file has no pages", retry=False)
    if pages > MOST_PAGES:
        raise JobError(f"This file has more than {MOST_PAGES:,} pages", retry=False)

    def save(db: Connection) -> None:
        db.execute("UPDATE documents SET page_count = %s WHERE id = %s", [pages, job.document_id])
        add(db, job.owner_id, job.document_id, READ, range(1, pages + 1))
        add(db, job.owner_id, job.document_id, BUILD)

    return save


def read_page(job: Job) -> Save:
    """Keep the page's text in the database, and its picture and word positions in storage."""
    assert job.page_number  # noqa: S101 - this step is only queued for pages
    page = open_page(job)
    chosen = route.choose(page)
    if chosen.source == "ocr":
        page = ocr.read(job, page)
    save_page = keep_page(job, page, chosen)

    def save(db: Connection) -> None:
        save_page(db)
        add(db, job.owner_id, job.document_id, EXTRACT, [job.page_number or 0])

    return save


def scan_page(job: Job) -> Save:
    """Read a page again with OCR, because the AI saw something else than the page's own text."""
    try:
        save_page = keep_page(job, ocr.read(job, open_page(job)), route.DISAGREES)
    except JobError as error:
        if error.retry:
            raise
        # The page keeps its own text. What the AI saw isn't in it, so that stays refused.
        why = f"{route.DISAGREES.why}, and OCR couldn't settle it: {error}"
        return lambda db: _note(db, job, why)

    def save(db: Connection) -> None:
        save_page(db)
        redo(db, job.owner_id, job.document_id, EXTRACT, job.page_number)

    return save


def _note(db: Connection, job: Job, why: str) -> None:
    db.execute(
        "UPDATE pages SET source_reason = %s WHERE document_id = %s AND page_number = %s",
        [why, job.document_id, job.page_number],
    )


def open_page(job: Job) -> PageContent:
    """The page as the file itself gives it."""
    assert job.page_number  # noqa: S101 - only called for pages
    try:
        return _reader(job.document_id).read_page(download(job.document_id), job.page_number)
    except UnreadableFile as error:
        raise JobError(str(error), retry=False) from error


def keep_page(job: Job, page: PageContent, chosen: Route) -> Save:
    """Put the picture and words in storage now, and return how to save the rest."""
    assert job.page_number  # noqa: S101 - only called for pages
    bucket().blob(image_key(job.document_id, job.page_number)).upload_from_string(
        page.image, content_type="image/webp", timeout=30
    )
    bucket().blob(words_key(job.document_id, job.page_number)).upload_from_string(
        WORDS.dump_json(page.words), content_type="application/json", timeout=30
    )

    def save(db: Connection) -> None:
        db.execute(
            "INSERT INTO pages (owner_id, document_id, page_number, text, text_source, width, "
            "height, quality, source_reason) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (document_id, page_number) DO UPDATE SET text = excluded.text, "
            "text_source = excluded.text_source, width = excluded.width, height = excluded.height, "
            "quality = excluded.quality, source_reason = excluded.source_reason",
            [
                job.owner_id,
                job.document_id,
                job.page_number,
                page.text,
                page.source,
                page.width,
                page.height,
                page.quality,
                chosen.why,
            ],
        )

    return save


class Reader(Protocol):
    def count_pages(self, path: Path) -> int: ...
    def read_page(self, path: Path, number: int) -> PageContent: ...


# Each kind of file, and the module that opens it.
READERS: Mapping[str, Reader] = {
    "application/pdf": pdf,
    "image/jpeg": pictures,
    "image/png": pictures,
    "image/tiff": pictures,
}


def _reader(document_id: UUID) -> Reader:
    kind = kind_of(document_id)
    if kind not in READERS:
        raise JobError("This kind of file can't be read", retry=False)
    return READERS[kind]


def kind_of(document_id: UUID) -> str:
    with connect() as db:
        row = db.execute(
            "SELECT content_type FROM documents WHERE id = %s", [document_id]
        ).fetchone()
    if row is None:
        raise JobError("This file was deleted", retry=False)
    return str(row["content_type"])


def image_key(document_id: UUID, page: int) -> str:
    return f"documents/{document_id}/pages/{page}.webp"


def words_key(document_id: UUID, page: int) -> str:
    return f"documents/{document_id}/pages/{page}.words.json"


def download(document_id: UUID) -> Path:
    """Return a local copy of the uploaded file."""
    path = _folder / str(document_id)
    if path.exists():
        return path
    with connect() as db:
        row = db.execute(
            "SELECT storage_key FROM documents WHERE id = %s", [document_id]
        ).fetchone()
    shutil.rmtree(_folder, ignore_errors=True)
    _folder.mkdir(parents=True)
    part = path.with_suffix(".part")
    try:
        if row is None:
            raise JobError("This file was deleted", retry=False)
        bucket().blob(row["storage_key"]).download_to_filename(part, timeout=60)
    except NotFound as error:
        raise JobError("The uploaded file is missing", retry=False) from error
    return part.rename(path)
