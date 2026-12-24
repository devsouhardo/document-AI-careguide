"""Makes the snapshot that the demo account is put back to, in `api/demo`. See docs/demo.md.

    make demo-snapshot

It runs the whole local system over three drawn files, with the replies saved in `evals/runs`, and
answers some of the questions. Run it again after a change that reads files differently.
"""

import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import requests
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

DATABASE = "careguide_demo"
# The name in the demo, and the drawn file. The last one is the newest, so it comes first in the
# list, where the page points at its questions.
FILES = (
    ("ledger.xlsx", "sample.xlsx"),
    ("supplier-invoices.pdf", "sample.pdf"),
    ("mixed-15-pages.pdf", "mixed-15.pdf"),
)
# How many invoices of the last file somebody has checked already.
CHECKED = 3


def main() -> None:
    from scripts.e2e_api import use_saved_replies

    from app.settings import get_settings

    server = get_settings().database_url
    if not get_settings().storage_emulator_url:
        raise SystemExit("This only runs on local storage")
    with psycopg.connect(server, autocommit=True, connect_timeout=10) as db:
        db.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {DATABASE}")
    os.environ |= {
        "DATABASE_URL": make_conninfo(server, dbname=DATABASE),
        "DEMO_OWNER": "",
        "OCR_PROCESSOR": "projects/p/locations/us/processors/saved",
        # Not a key. Without one, nothing would ask for the vectors of the search.
        "GEMINI_API_KEY": "saved",
        "AI_LIMITS": json.dumps({name: (100_000, 100_000) for name in get_settings().ai_limits}),
    }
    get_settings.cache_clear()
    use_saved_replies()
    _use_saved_vectors()
    _read_and_answer()
    _save()


def _use_saved_vectors() -> None:
    from evals.search.measure import saved_ask

    from app.search import embeddings

    embeddings.ask = saved_ask()


def _read_and_answer() -> None:
    from app import worker
    from app.auth import token as sign_in
    from app.db.migrate import migrate
    from app.demo.samples import OWNER
    from app.documents import uploads
    from app.main import app
    from app.search import index
    from app.settings import ROOT
    from tests.auth import Keys, headers

    migrate(os.environ["DATABASE_URL"])
    sign_in.signing_keys = Keys  # type: ignore[assignment]
    uploads.start_worker = lambda: None  # type: ignore[attr-defined]
    index.start_worker = lambda: None  # type: ignore[attr-defined]
    api = TestClient(app)

    def ask(method: str, path: str, body: Any = None) -> Any:
        answer = api.request(method, path, json=body, headers=headers(OWNER))
        if not answer.is_success:
            raise SystemExit(f"{method} {path}: {answer.text}")
        return answer.json()

    ids = []
    for name, drawn in FILES:
        data = (ROOT / "fixtures" / drawn).read_bytes()
        about = {
            "filename": name,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        [begun] = ask("POST", "/documents", {"files": [about]})
        link = begun["upload"]
        requests.put(link["url"], data, headers=link["headers"], timeout=30).raise_for_status()
        ask("POST", f"/documents/{begun['id']}/complete")
        worker.run()
        ids.append(begun["id"])
    sheet, invoices, mixed = ids
    for file in (sheet, invoices):
        _accept(ask, file)
    _accept(ask, mixed, CHECKED)
    ask("POST", "/comparisons", {"left_document_id": invoices, "right_document_id": sheet})
    # Changed values may need another vector.
    worker.run()
    for file in ids:
        now = ask("GET", f"/documents/{file}")
        print(f"{now['filename']}: {now['status']}, {now['to_review']} questions")


def _accept(ask: Any, file: str, most: int | None = None) -> None:
    """Say that what was read from the first invoices is right."""
    found = ask("GET", f"/documents/{file}/results")["invoices"]
    for invoice in found[:most]:
        while asked := _first_open(invoice):
            field, line = asked
            change = {
                "revision": invoice["revision"],
                "field": field,
                "line": line,
                "action": "accept",
            }
            invoice = ask("PATCH", f"/invoices/{invoice['id']}", change)


def _first_open(invoice: dict[str, Any]) -> tuple[str, int | None] | None:
    lines = invoice["line_items"]
    for name, value in invoice.items():
        if isinstance(value, dict) and value.get("status") == "needs_review":
            return name, None
    for number, line in enumerate(lines if isinstance(lines, list) else [], start=1):
        for name, value in line.items():
            if isinstance(value, dict) and value.get("status") == "needs_review":
                return name, number
    return None


def _save() -> None:
    from app.demo.samples import FILES as OBJECTS
    from app.demo.samples import FOLDER, ROWS, TABLES
    from app.storage import bucket, folder

    shutil.rmtree(FOLDER, ignore_errors=True)
    OBJECTS.mkdir(parents=True)
    tables: dict[str, list[dict[str, Any]]] = {}
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as db:
        for name in TABLES:
            rows = db.execute(f"SELECT to_jsonb(one) AS row FROM {name} one").fetchall()  # noqa: S608
            tables[name] = [_tidy(name, one["row"]) for one in rows]
        compared = db.execute(
            "SELECT left_document_id, right_document_id FROM comparisons"
        ).fetchall()
    for row in tables["documents"]:
        place = folder(row["id"])
        for blob in bucket().list_blobs(prefix=place):
            path = OBJECTS / row["id"] / blob.name.removeprefix(place)
            path.parent.mkdir(parents=True, exist_ok=True)
            blob.download_to_filename(path)
    whole = {
        "taken_at": datetime.now(UTC).isoformat(),
        "compared": [[str(one) for one in two.values()] for two in compared],
        "tables": tables,
    }
    ROWS.write_text(json.dumps(whole, ensure_ascii=False, separators=(",", ":")) + "\n")
    size = sum(path.stat().st_size for path in Path(FOLDER).rglob("*") if path.is_file())
    print(f"Saved in {FOLDER}, {size / 1e6:.1f} MB")


def _tidy(table: str, row: dict[str, Any]) -> dict[str, Any]:
    if table == "processing_history":
        # Postgres gives these numbers itself.
        del row["id"]
    return row


if __name__ == "__main__":
    main()
