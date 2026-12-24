"""Reads the unseen files with the whole system and live AI, once. evals/README.md explains it.

It runs the real upload, worker, database and storage, one file after another. Each file is scored
as soon as it is finished. Then values are corrected and every file is read again, to see whether
a correction is lost.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any, cast
from uuid import UUID

import psycopg
import requests
from evals.files import LabelledFile, files
from evals.run import RUNS, current_commit, read_sheets
from evals.score import Pages, score
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import results, worker
from app.corrections.router import Change, decide_value, found
from app.db import Connection, connect
from app.db.migrate import migrate
from app.documents import again, progress, uploads
from app.extraction import gemini, reread
from app.jobs.queue import EMBED
from app.schema.result import PrintedValue
from app.settings import ROOT, get_settings

DATABASE, OWNER = "careguide_final", "final"
# What a person writes in place of what was read. None of the files has these.
CORRECTIONS = {"supplier": "Corrected By Hand", "invoice_date": "2001-02-03", "total": "98765.43"}
LINE_CORRECTION = "Corrected line"


def main() -> None:
    commit = current_commit()
    use_database(commit)
    # This process is the worker.
    uploads.start_worker = lambda: None  # type: ignore[attr-defined]
    unseen = files("unseen")
    traps = [
        LabelledFile("trap", str(path.relative_to(ROOT)), "", "trap", "no", "careguide", "")
        for path in sorted((ROOT / "fixtures").glob("trap-*.pdf"))
    ]
    everything = [*unseen, *traps]
    for one in everything:
        if not finished(one):
            read(one)
            print(".", end="", flush=True)
    rows = [row_of(one) for one in everything]
    with connect() as db:
        whole = {
            "commit": commit,
            "date": started(db),
            "models": [gemini.MODEL, reread.SECOND, reread.HARDEST],
            "prompts": [gemini.PROMPT, gemini.SCAN_PROMPT],
            "requests": requests_made(db),
            "files": rows,
        }
    path = RUNS / f"final-{whole['date']}-{commit[:7]}.json"
    path.write_text(json.dumps(whole, indent=1, ensure_ascii=False) + "\n")
    print(f"\nSaved in {path.relative_to(ROOT)}")


def use_database(commit: str) -> None:
    """One database for each commit, so an interrupted run goes on, and never at other code."""
    server = get_settings().database_url
    if conninfo_to_dict(server).get("host") not in ("localhost", "127.0.0.1"):
        raise SystemExit("This run fills a database of its own, so it only uses a local one")
    name = f"{DATABASE}_{commit[:7]}"
    with psycopg.connect(server, autocommit=True, connect_timeout=10) as db:
        if not db.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
            db.execute(f"CREATE DATABASE {name}".encode())
    settings = get_settings()
    settings.database_url = make_conninfo(server, dbname=name)
    settings.demo_owner = ""
    if not (settings.gemini_api_key and settings.ocr_processor):
        raise SystemExit("This run needs GEMINI_API_KEY and OCR_PROCESSOR")
    migrate(settings.database_url)
    with connect() as db:
        # What each file got before its values were corrected.
        db.execute(
            "CREATE TABLE IF NOT EXISTS final_scores (file text PRIMARY KEY, row jsonb NOT NULL)"
        )


def finished(one: LabelledFile) -> bool:
    with connect() as db:
        return bool(db.execute("SELECT 1 FROM final_scores WHERE file = %s", [one.file]).fetchone())


def read(one: LabelledFile) -> None:
    document = upload(one)
    work(document)
    row = measured(one, document)
    row["corrections"] = corrections(document)
    with connect() as db:
        db.execute("INSERT INTO final_scores VALUES (%s, %s)", [one.file, json.dumps(row)])


def upload(one: LabelledFile) -> UUID:
    """As the website does it. A file that was interrupted is found again."""
    data = one.path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    with connect() as db:
        known = db.execute(
            "SELECT id FROM documents WHERE sha256 = %s AND status <> 'uploading'", [digest]
        ).fetchone()
        if known:
            return UUID(str(known["id"]))
        begun = uploads.begin(db, OWNER, one.path.name, len(data), digest)
    if "error" in begun:
        raise SystemExit(f"{one.file}: {begun['error']}")
    link = begun["upload"]
    if link:
        requests.put(link["url"], data=data, headers=link["headers"], timeout=60).raise_for_status()
    with connect() as db:
        document = db.execute("SELECT * FROM documents WHERE id = %s", [begun["id"]]).fetchone()
    uploads.complete(cast(dict[str, Any], document))
    return cast(UUID, begun["id"])


def work(document: UUID) -> None:
    worker.run()
    with connect() as db:
        file = db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone()
    if file and file["status"] == "processing":
        raise SystemExit(
            f"\nPaused: {file['paused_why']}, until {file['paused_until']}. "
            "Run the same command after that to go on"
        )


def measured(one: LabelledFile, document: UUID) -> dict[str, Any]:
    with connect() as db:
        file = cast(
            dict[str, Any],
            db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone(),
        )
        result = results.load(db, document)
        texts: dict[int, Any] = {
            row["page_number"]: (row["text_source"], row["text"])
            for row in db.execute("SELECT * FROM pages WHERE document_id = %s", [document])
        }
        tries = db.execute(
            "SELECT coalesce(sum(attempts - 1), 0)::int AS failed FROM jobs "
            "WHERE document_id = %s AND kind <> %s",
            [document, EMBED],
        ).fetchone()
        events = db.execute(
            "SELECT event, count(*) FROM processing_history WHERE document_id = %s "
            "AND event IN ('paused', 'reread_given_up') GROUP BY 1",
            [document],
        ).fetchall()
        pages = progress.pages(db, document)
        questions = progress.to_review(db, [document])[document]
    if one.kind == "spreadsheet":
        texts = {1: ("digital", read_sheets(one)[1])}
    scores = [asdict(value) for value in score(one.label(), result, cast(Pages, texts))]
    for value in scores:
        # Nobody may learn from a mistake here, so what the values were isn't kept.
        del value["label"], value["found"]
    return {
        "status": file["status"],
        "pages": file["page_count"] or 0,
        "pages_failed": sum(page["state"] == "failed" for page in pages),
        "seconds": round((file["finished_at"] - file["created_at"]).total_seconds(), 1),
        "failed_tries": tries["failed"] if tries else 0,
        "events": {row["event"]: row["count"] for row in events},
        "questions": questions,
        "scores": scores,
    }


def corrections(document: UUID) -> dict[str, int]:
    """Correct values as a person would, read the whole file again, and look for each one. The
    AI's saved replies are used again, so this costs no requests."""
    with connect() as db:
        invoices = found(db, document)
    made = 0
    for invoice in invoices:
        for line, field, value in to_correct(invoice):
            with connect() as db:
                [now] = found(db, document, [invoice.id])
            change = Change(
                revision=now.revision, field=field, line=line, action="change", value=value
            )
            decide_value(invoice.id, change, OWNER)
            made += 1
    if not made:
        return {"made": 0, "kept": 0, "shown_as_lost": 0, "lost": 0}
    with connect() as db:
        file = db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone()
        try:
            again.begin(db, cast(dict[str, Any], file), "all", fresh=False)
        except HTTPException as error:
            raise SystemExit(f"\nThis file can't be read again: {error.detail}") from error
    work(document)
    with connect() as db:
        kept = sum(1 for _ in corrected(found(db, document)))
        shown = db.execute(
            "SELECT count(*) AS count FROM corrections WHERE document_id = %s AND NOT placed",
            [document],
        ).fetchone()
    waiting = shown["count"] if shown else 0
    return {
        "made": made,
        "kept": kept,
        "shown_as_lost": waiting,
        "lost": made - kept - waiting,
    }


def to_correct(invoice: Any) -> Iterator[tuple[int | None, str, str]]:
    for field, value in CORRECTIONS.items():
        yield None, field, value
    if isinstance(invoice.line_items, tuple) and invoice.line_items:
        yield 1, "description", LINE_CORRECTION


def corrected(invoices: Any) -> Iterator[str]:
    """Every correction that is in its place, confirmed by a person."""
    for invoice in invoices:
        for line, field, value in to_correct(invoice):
            there = getattr(invoice if line is None else invoice.line_items[line - 1], field)
            if isinstance(there, PrintedValue) and str(there.value) == value and there.decision:
                yield field


def row_of(one: LabelledFile) -> dict[str, Any]:
    with connect() as db:
        saved = db.execute("SELECT row FROM final_scores WHERE file = %s", [one.file]).fetchone()
    assert saved  # noqa: S101 - every file was read before this
    row: dict[str, Any] = {"file": one.file, "set": one.set, "kind": one.kind, "real": one.real}
    return {**row, **saved["row"]}


def started(db: Connection) -> str:
    row = db.execute("SELECT min(created_at)::date::text AS day FROM documents").fetchone()
    return str(row["day"]) if row else ""


def requests_made(db: Connection) -> dict[str, dict[str, int]]:
    made: dict[str, Counter[str]] = {}
    for row in db.execute("SELECT model, outcome FROM ai_calls"):
        made.setdefault(row["model"], Counter())[row["outcome"]] += 1
    scans = db.execute("SELECT count(*) AS pages FROM ocr_results").fetchone()
    return {model: dict(counts) for model, counts in made.items()} | {
        "Document AI": {"pages": scans["pages"] if scans else 0}
    }


if __name__ == "__main__":
    main()
