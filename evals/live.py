"""Measures one file that the live site has read, and saves it in evals/runs.

It only looks: the connection can't write. evals/README.md says how to run it.
"""

import json
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from evals.run import RUNS
from evals.score import Label, score, summarize
from psycopg.rows import dict_row

from app import results
from app.documents import progress
from app.jobs.queue import EMBED
from app.schema.result import DocumentResult
from app.settings import ROOT, get_settings


def measure(db: psycopg.Connection[dict[str, Any]], document: UUID) -> dict[str, Any]:
    file = db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone()
    if file is None or file["status"] == "processing":
        raise SystemExit("There is no such file, or it is still being read")
    tasks = db.execute(
        "SELECT kind, page_number, status, attempts, created_at, finished_at FROM jobs "
        "WHERE document_id = %s AND kind <> %s ORDER BY finished_at",
        # The search gets its vectors after the file is finished.
        [document, EMBED],
    ).fetchall()
    calls = db.execute(
        "SELECT model, outcome, count(*) AS requests, sum(input_tokens)::int AS input_tokens, "
        "sum(output_tokens)::int AS output_tokens, round(avg(duration_ms))::int AS average_ms, "
        "max(duration_ms) AS slowest_ms FROM ai_calls WHERE document_id = %s "
        "GROUP BY model, outcome ORDER BY model, outcome",
        [document],
    ).fetchall()
    scans = db.execute(
        "SELECT count(*) AS pages FROM ocr_results WHERE document_id = %s", [document]
    ).fetchone()
    answers = ROOT / "fixtures" / f"{file['filename']}.answers.json"
    label = Label.from_result(DocumentResult.model_validate_json(answers.read_text()))
    scores = score(label, results.load(db, document))
    total = summarize({file["filename"]: scores})
    pages = progress.pages(db, document)
    return {
        "file": file["filename"],
        "read_at": tasks[0]["created_at"].isoformat(timespec="seconds"),
        "status": file["status"],
        "error": file["error"],
        "seconds": seconds(file, tasks),
        "failed_tries": sum(task["attempts"] - 1 for task in tasks),
        "ai_requests": calls,
        "scans_sent": (scans or {"pages": 0})["pages"],
        "pages": [
            {name: page[name] for name in ("page", "state", "outcome", "detail")} for page in pages
        ],
        "to_review": progress.to_review(db, [document])[document],
        # Counts only. A range needs more than one file.
        "values": total.values,
        "right": total.outcomes["right"].part,
        "silent_errors": [total.silent.part, total.silent.whole],
        "sent_to_review": [total.review.part, total.review.whole],
        "mistakes": [
            {"field": one.field, "outcome": one.outcome, "silent": one.silent, "cause": one.cause}
            | {"label": text(one.label), "found": text(one.found)}
            for one in scores
            if one.outcome != "right"
        ],
    }


def seconds(file: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """When each stage's first and last task was done, in seconds after the reading began. A worker
    does several tasks at once, so stages overlap and their times can't be added up."""
    begun: datetime = tasks[0]["created_at"]
    last: datetime = tasks[-1]["finished_at"]
    ends: dict[str, list[float]] = {}
    for task in tasks:
        after = (task["finished_at"] - begun).total_seconds()
        ends.setdefault(task["kind"], []).append(round(after, 1))
    return {
        "upload": round((begun - file["created_at"]).total_seconds(), 1),
        # Includes starting the worker.
        "reading": round((last - begun).total_seconds(), 1),
        "stages": {
            kind: {"tasks": len(done), "first_done": done[0], "last_done": done[-1]}
            for kind, done in ends.items()
        },
    }


def text(value: object) -> str | None:
    return None if value is None else str(value)


def main(document: str) -> None:
    url = get_settings().database_url
    with psycopg.connect(url, row_factory=dict_row, connect_timeout=20) as db:
        db.read_only = True
        found = measure(db, UUID(document))
    name = found["file"].removesuffix(".pdf")
    # With the time, so that a second run on the same day doesn't replace the first.
    day, time = found["read_at"][:10], found["read_at"][11:16].replace(":", "")
    path = RUNS / f"live-{day}-{time}-{name}.json"
    path.write_text(json.dumps(found, indent=1, ensure_ascii=False, default=str) + "\n")
    print(json.dumps(found, indent=1, ensure_ascii=False, default=str))
    print(f"\nSaved in {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1])
