"""A worker that can be stopped at chosen points, with an AI and an OCR service that count."""

import base64
import hashlib
import io
import json
import shutil
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from enum import StrEnum
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import UUID

import psycopg
import pypdfium2 as pdfium
import pytest
from psycopg.pq import TransactionStatus
from reportlab.pdfgen.canvas import Canvas

from app import worker
from app.db import Connection
from app.extraction import gemini, reread
from app.extraction.headings import HeadingReply
from app.files import apart, ocr, pdf, route, steps
from app.files.sheets import CSV
from app.jobs import Job, Save, Step, queue
from app.search import embeddings
from app.settings import ROOT, get_settings
from tests.test_database import add_document
from tests.test_extraction import body, said
from tests.test_pdf import upload
from tests.test_reread import receipt
from tests.test_route import HEIGHT, LINES, WIDTH, ocr_says, scanned, seen, write

OCR = "ocr"


class Point(StrEnum):
    """Where a worker can stop while it does a task, in order."""

    CLAIMED = "after the claim, before the work"
    REPLY = "between a paid reply and saving it"
    WORKED = "after the slow part, before the save"
    SAVING = "inside the save, before the commit"
    SAVED = "right after the commit"


class Stop(BaseException):
    """Ends a worker without a word, as a crash does. No step may catch it."""


# --- The files ----------------------------------------------------------------------------------


@cache
def pages_file() -> tuple[bytes, dict[str, int]]:
    """Four pages that together need every step for pages, and the fingerprint of each picture.

    1 is a plain invoice. 2 is a receipt that the models read differently. 3 says another total
    than the AI sees, so it is scanned. 4 is a scan.
    """
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        path = folder / "drawn.pdf"
        canvas = Canvas(str(path), pagesize=(WIDTH, HEIGHT), invariant=1)
        write(canvas, (*LINES[:3], "Total due 340.00", *["Terms and conditions apply here"] * 8))
        canvas.showPage()
        canvas.drawImage(scanned(folder), 0, 0, WIDTH, HEIGHT)
        canvas.save()
        whole = pdfium.PdfDocument.new()
        whole.import_pages(pdfium.PdfDocument(ROOT / "fixtures" / "sample.pdf"), [0, 4])
        whole.import_pages(pdfium.PdfDocument(path))
        file = io.BytesIO()
        whole.save(file)
        path.write_bytes(file.getvalue())
        pictures = {_digest(pdf.read_page(path, page).image): page for page in range(1, 5)}
    return file.getvalue(), pictures


# Nobody knows what the second heading means, so the AI is asked.
SHEET = b'Invoice no.,Damage,Supplier\nA-1,12.50,"Acme"\nA-2,8.00,"Bolt"\n'


def add_file(db: Connection, name: str) -> UUID:
    """Queue one of the two files, as the only thing in the database."""
    db.execute("TRUNCATE documents, deletions, usage_counts, ai_limits CASCADE")
    document = add_document(db)
    db.execute("UPDATE documents SET status = 'processing' WHERE id = %s", [document])
    if name == "sheet":
        db.execute("UPDATE documents SET content_type = %s WHERE id = %s", [CSV, document])
    upload(db, document, SHEET if name == "sheet" else pages_file()[0])
    return document


@cache
def _opened(work: Callable[..., Any], content: bytes, *more: object) -> Any:
    """What the helper process makes of a file. The same file always opens the same way, so each
    test process opens it only once, and the tests take half the time."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "file"
        path.write_bytes(content)
        return _open(work, path, *more)


_open, _choose = apart.run, cache(route.choose)


def _digest(image: bytes) -> str:
    return hashlib.sha256(image).hexdigest()


# --- The database -------------------------------------------------------------------------------


class Kept(psycopg.Connection[Any]):
    """Goes back on the shelf instead of closing. One run opens over 100 connections, and that
    would be half of its time. psycopg still commits or rolls back at the end of each `with`."""

    shelf: ClassVar[list[Kept]] = []

    def close(self) -> None:
        if not self.closed and self.info.transaction_status == TransactionStatus.IDLE:
            self.shelf.append(self)
        else:
            super().close()

    @classmethod
    def clear(cls) -> None:
        while cls.shelf:
            super(Kept, cls.shelf.pop()).close()


def _connect(url: str, **options: Any) -> Any:
    if options.get("autocommit"):
        return psycopg.Connection.connect(url, **options)
    try:
        # One step, so two threads never get the same one.
        return Kept.shelf.pop()
    except IndexError:
        return Kept.connect(url, **options)


# --- The services -------------------------------------------------------------------------------


def _ai_says(request: dict[str, Any], model: str, shape: Any) -> gemini.Answer:
    if shape is HeadingReply:
        columns = {"columns": [{"column": "B", "field": "total"}]}
        return gemini.understand(200, said(json.dumps(columns)), shape)
    picture = base64.b64decode(request["contents"][0]["parts"][0]["inlineData"]["data"])
    match pages_file()[1][_digest(picture)]:
        case 1:
            return gemini.understand(200, body("normal"))
        case 2:
            total = "24.00" if model == reread.SECOND else "26.00"
            return gemini.understand(200, said(receipt(total=total).model_dump_json()))
        case 3:
            return seen("840.00")
        case _:
            return seen("$5,000.00")


def vector_of(request: dict[str, Any]) -> list[float]:
    """Another one for every text, so that a vector shows which text it was made from."""
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).digest()
    return [(one - 127.5) / 128 for one in digest * (embeddings.SIZE // len(digest))]


def _ocr_says(image: bytes) -> dict[str, Any]:
    return ocr_says("840.00" if pages_file()[1][_digest(image)] == 3 else "$5,000.00")


def _not_here(path: Path) -> None:
    raise AssertionError("Only the helper process may open a PDF: PDFium allows no threads")


class Stage:
    """Everything a test can see and change while the real steps run."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # What each service was really asked, so what would have been paid for.
        self.paid: Counter[str] = Counter()
        # The steps that asked a service.
        self.askers: set[str] = set()
        # Called at every point of every task. A test sets it to stop the worker or to interfere.
        self.happens: Callable[[Point, Job], None] = lambda point, job: None
        # May replace what a service answers. An OCR answer is a dict, an AI answer an `Answer`.
        self.instead: Callable[[Job], Any] = lambda job: None
        self._lock = threading.Lock()
        self._of_thread = threading.local()

        # PDFium crashes when two threads use it. So the file is drawn now, before there are any,
        # and from here on nothing in this process may open a PDF. The app has a helper for that.
        pages_file()
        monkeypatch.setattr(pdf, "_open", _not_here)

        close, finish = queue._close_document, queue.finish

        def closing(db: Connection, job: Job) -> None:
            close(db, job)
            self.happens(Point.SAVING, job)

        def finishing(job: Job, save: Save) -> bool:
            saved = finish(job, save)
            if saved:
                self.happens(Point.SAVED, job)
            return saved

        def ask(request: dict[str, Any], shape: Any, model: str) -> gemini.Answer:
            answer: gemini.Answer = self._answer(model, lambda: _ai_says(request, model, shape))
            return answer

        def embed(request: dict[str, Any], timeout: float = 0) -> gemini.Answer:
            body = {"embedding": {"values": vector_of(request)}}
            answer: gemini.Answer = self._answer(
                embeddings.MODEL, lambda: embeddings.understand(body)
            )
            return answer

        monkeypatch.setattr(embeddings, "ask", embed)
        monkeypatch.setattr(get_settings(), "gemini_api_key", "a key")
        monkeypatch.setattr("app.db.psycopg", SimpleNamespace(connect=_connect))
        monkeypatch.setattr(
            apart, "run", lambda work, path, *more: _opened(work, path.read_bytes(), *more)
        )
        monkeypatch.setattr(route, "choose", _choose)
        monkeypatch.setattr(queue, "_close_document", closing)
        monkeypatch.setattr(worker, "finish", finishing)
        monkeypatch.setattr(gemini, "ask", ask)
        monkeypatch.setattr(ocr, "ask", lambda image: self._answer(OCR, lambda: _ocr_says(image)))
        monkeypatch.setattr(get_settings(), "ocr_processor", "projects/p/locations/us/processors/x")

    def _answer(self, service: str, usual: Callable[[], Any]) -> Any:
        job: Job = self._of_thread.job
        with self._lock:
            self.paid[service] += 1
            self.askers.add(job.kind)
        answer = self.instead(job) or usual()
        self.happens(Point.REPLY, job)
        return answer

    def run(self, threads: int = 1) -> int:
        """One worker, on a machine that has none of the earlier one's files."""
        shutil.rmtree(steps._folder, ignore_errors=True)
        return worker.run({kind: self._watched(kind) for kind in worker.STEPS}, threads=threads)

    def _watched(self, kind: str) -> Step:
        step = worker.STEPS[kind]

        def watched(job: Job) -> Save:
            self._of_thread.job = job
            self.happens(Point.CLAIMED, job)
            save = step(job)
            self.happens(Point.WORKED, job)
            return save

        return watched

    def run_to_the_end(self, db: Connection) -> None:
        """Start a new worker after each stop, until one ends by itself."""
        for _ in range(30):
            try:
                self.run()
            except Stop:
                abandon(db)
            else:
                return
        pytest.fail("The work never ends")

    def stop_at(self, kind: str, point: Point) -> set[int | None]:
        """Stop once at this point of every task of this kind. Returns the pages it stopped at."""
        stopped: set[int | None] = set()

        def happens(now: Point, job: Job) -> None:
            if (job.kind, now) == (kind, point) and job.page_number not in stopped:
                stopped.add(job.page_number)
                raise Stop

        self.happens = happens
        return stopped


def abandon(db: Connection) -> None:
    """Make every claim look as if its worker died a while ago."""
    db.execute(
        "UPDATE jobs SET claimed_until = now() - interval '1 second' WHERE claim_id IS NOT NULL"
    )
