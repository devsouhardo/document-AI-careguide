"""Everything a person or a later step can see of a file, in a form that two runs can share."""

import json
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from psycopg import sql

from app.db import Connection
from app.main import app
from app.search import embeddings
from app.storage import bucket
from tests.auth import headers
from tests.crash.stage import vector_of

# These differ between any two runs. Only whether they are set is compared.
IDS = {"id", "document_id", "invoice_id", "line_item_id", "evidence_id", "correction_id"} | {
    "claim_id",
    "because_of",
}
TIMES = {"created_at", "finished_at", "run_after", "claimed_until", "paused_until", "at"} | {
    "fresh_since",
    "kept_until",
    "replaced_at",
    "dismissed_at",
}
# Not about one file. The tests look at the counts themselves.
SHARED = {"schema_migrations", "usage_counts", "ai_limits", "access_keys", "agent_calls"}

type Seen = dict[str, Any]


def look(db: Connection, document: UUID) -> Seen:
    """Every table, every answer of the API and every stored object."""
    seen = tables(db)
    client = TestClient(app)
    for path in ("", "/status", "/results", "/sheets"):
        response = client.get(f"/documents/{document}{path}", headers=headers())
        assert response.status_code == 200, response.text
        seen[f"GET{path}"] = _plain(response.json())
    seen["vectors"] = vectors(db)
    seen["storage"] = {
        blob.name: blob.md5_hash for blob in bucket().list_blobs(prefix=f"documents/{document}/")
    }
    # The file's ID is also inside the names of what is stored.
    without_id: Seen = json.loads(json.dumps(seen, default=str).replace(str(document), "<file>"))
    return without_id


def vectors(db: Connection) -> list[str]:
    """Whether each invoice has a vector, and if it is that of the text it has now. The tables hold
    the numbers too, but a stale one could be the same in two runs."""
    rows = db.execute(
        "SELECT embedding::real[] AS vector, supplier, customer, ARRAY(SELECT description "
        "FROM line_items WHERE invoice_id = invoices.id AND description IS NOT NULL "
        "ORDER BY position) AS lines FROM invoices ORDER BY position"
    ).fetchall()
    found = []
    for row in rows:
        request = embeddings.for_invoice(row["supplier"], row["customer"], row["lines"])
        if row["vector"] is None:
            found.append("missing" if request else "nothing to go by")
        else:
            pairs = zip(row["vector"], vector_of(request or {}), strict=True)
            found.append("its own" if all(abs(a - b) < 1e-5 for a, b in pairs) else "stale")
    return found


def tables(db: Connection) -> Seen:
    """Every table of the database, also one that is added later."""
    seen: Seen = {}
    names = db.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
    for name in sorted({row["tablename"] for row in names} - SHARED):
        rows = db.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(name))).fetchall()
        if name == "jobs":
            # A stop uses up a try. `tries` is for that.
            rows = [{key: one for key, one in row.items() if key != "attempts"} for row in rows]
        seen[name] = sorted((_plain(row) for row in rows), key=repr)
    return seen


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: one is not None if key in IDS | TIMES else _plain(one)
            for key, one in value.items()
        }
    return [_plain(one) for one in value] if isinstance(value, list) else value


def without_failures(seen: Seen) -> Seen:
    """Leave out the record of what went wrong on the way, which a run without trouble lacks."""
    left_out = ("_retry", "paused")
    return seen | {
        "ai_calls": [row for row in seen["ai_calls"] if row["outcome"] == "ok"],
        "processing_history": [
            row for row in seen["processing_history"] if not row["event"].endswith(left_out)
        ],
    }


def tries(db: Connection) -> dict[tuple[str, int | None], int]:
    rows = db.execute("SELECT kind, page_number, attempts FROM jobs").fetchall()
    return {(row["kind"], row["page_number"]): row["attempts"] for row in rows}


def counted(db: Connection) -> dict[str, int]:
    """Our own count of what was used, by name. Midnight may have passed, so of all days."""
    rows = db.execute(
        "SELECT name, sum(used)::integer AS used FROM usage_counts GROUP BY name"
    ).fetchall()
    return {row["name"]: row["used"] for row in rows}
