"""The first steps for every file: open it, then read each page."""

import os
import shutil
import tempfile
from pathlib import Path
from uuid import UUID

from google.api_core.exceptions import NotFound

from app.db import Connection, connect
from app.files import pdf
from app.files.page import WORDS, UnreadableFile
from app.jobs import LAST, Job, JobError, Save, add
from app.storage import bucket

OPEN, READ = "open_file", "read_page"
# What follows, in app/extraction/steps.py.
EXTRACT, BUILD = "extract_page", LAST
MOST_PAGES = 1000

# The last file used, kept because a worker usually reads many pages of the same one.
_folder = Path(tempfile.gettempdir()) / f"careguide-worker-{os.getpid()}"


def open_file(job: Job) -> Save:
    """Check that the file opens, count its pages and queue one task for each."""
    with connect() as db:
        row = db.execute(
            "SELECT content_type FROM documents WHERE id = %s", [job.document_id]
        ).fetchone()
    if row and row["content_type"] != "application/pdf":
        raise JobError("Only PDF files can be read so far", retry=False)
    try:
        pages = pdf.count_pages(download(job.document_id))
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
    try:
        page = pdf.read_page(download(job.document_id), job.page_number)
    except UnreadableFile as error:
        raise JobError(str(error), retry=False) from error
    bucket().blob(image_key(job.document_id, job.page_number)).upload_from_string(
        page.image, content_type="image/webp", timeout=30
    )
    bucket().blob(words_key(job.document_id, job.page_number)).upload_from_string(
        WORDS.dump_json(page.words), content_type="application/json", timeout=30
    )

    def save(db: Connection) -> None:
        db.execute(
            "INSERT INTO pages (owner_id, document_id, page_number, text, text_source, width, "
            "height) VALUES (%s, %s, %s, %s, 'digital', %s, %s) "
            "ON CONFLICT (document_id, page_number) DO UPDATE SET text = excluded.text, "
            "text_source = excluded.text_source, width = excluded.width, height = excluded.height",
            [
                job.owner_id,
                job.document_id,
                job.page_number,
                page.text,
                page.width,
                page.height,
            ],
        )
        add(db, job.owner_id, job.document_id, EXTRACT, [job.page_number or 0])

    return save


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
