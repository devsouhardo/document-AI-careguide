"""Runs known searches over the drawn test files and reports what they find. See README.md."""

import base64
import json
import struct
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from app import corrections
from app.db import Connection
from app.extraction import gemini
from app.extraction.gemini import Answer
from app.schema.result import DocumentResult, EmptyValue, Invoice
from app.search import Search, embeddings, find
from app.settings import ROOT, get_settings

FOLDER = Path(__file__).parent
SEARCHES, VECTORS, SAVED = (FOLDER / f"{name}.json" for name in ("searches", "vectors", "results"))
# Together 24 invoices from 9 suppliers. The other test files repeat these.
FILES = ("sample.pdf", "mixed-10.pdf", "mixed-15.pdf")
OWNER, STRANGER = "owner", "stranger"


def known_searches() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(SEARCHES.read_text())
    return found


def answers(name: str) -> DocumentResult:
    return DocumentResult.model_validate_json(
        (ROOT / "fixtures" / f"{name}.answers.json").read_bytes()
    )


# --- The vectors, asked for once ---------------------------------------------------------------


def about(invoice: Invoice) -> dict[str, Any]:
    """The same request that the worker makes for this invoice."""
    lines = invoice.line_items if isinstance(invoice.line_items, tuple) else ()
    request = embeddings.for_invoice(
        getattr(invoice.supplier, "value", None),
        getattr(invoice.customer, "value", None),
        [line.description.value for line in lines if not isinstance(line.description, EmptyValue)],
    )
    assert request  # noqa: S101 - every drawn invoice has a supplier
    return request


def wanted() -> dict[str, dict[str, Any]]:
    """Every request that the searches need, by its fingerprint."""
    requests = [about(one) for name in FILES for one in answers(name).invoices]
    requests += [embeddings.for_query(one["q"]) for one in known_searches() if "q" in one]
    return {gemini.fingerprint(one, embeddings.MODEL): one for one in requests}


def ask_missing() -> int:
    """Ask live AI for the vectors that aren't saved, and drop those that nothing needs now."""
    needed = wanted()
    saved: dict[str, str] = json.loads(VECTORS.read_text()) if VECTORS.exists() else {}
    saved = {key: vector for key, vector in saved.items() if key in needed}
    asked = 0
    for key, request in needed.items():
        if key in saved:
            continue
        answer = embeddings.ask(request)
        asked += 1
        if answer.outcome != "ok" or not answer.text:
            raise SystemExit(f"{answer.problem}. {asked} requests were sent")
        numbers = json.loads(answer.text)
        saved[key] = base64.b64encode(struct.pack(f"<{len(numbers)}f", *numbers)).decode()
        VECTORS.write_text(json.dumps(saved, indent=0, sort_keys=True) + "\n")
    return asked


def saved_ask() -> Any:
    """Stands in for the AI. A text without a saved vector gets none, never an invented one."""
    saved: dict[str, str] = json.loads(VECTORS.read_text())

    def ask(request: dict[str, Any], timeout: float = 0) -> Answer:
        packed = saved.get(gemini.fingerprint(request, embeddings.MODEL))
        if packed is None:
            return Answer("error", problem="There is no saved vector for this")
        data = base64.b64decode(packed)
        return Answer("ok", json.dumps(struct.unpack(f"<{len(data) // 4}f", data)))

    return ask


# --- The files and the searches -----------------------------------------------------------------


def fill(db: Connection, owner: str) -> dict[UUID, str]:
    """Save the files as if they had been read, with a vector for each invoice. Returns the name of
    each invoice, such as "sample.pdf 2"."""
    ask, names = saved_ask(), {}
    for file in FILES:
        row = db.execute(
            "INSERT INTO documents (owner_id, filename, content_type, size_bytes, storage_key, "
            "status) VALUES (%s, %s, 'application/pdf', 1, gen_random_uuid()::text, 'done') "
            "RETURNING id",
            [owner, file],
        ).fetchone()
        assert row  # noqa: S101 - it was just added
        result = answers(file)
        corrections.save_result(db, owner, row["id"], result)
        ids = db.execute(
            "SELECT id FROM invoices WHERE document_id = %s ORDER BY position", [row["id"]]
        ).fetchall()
        for number, (one, invoice) in enumerate(zip(ids, result.invoices, strict=True), start=1):
            names[one["id"]] = f"{file} {number}"
            db.execute(
                "UPDATE invoices SET embedding = %s::vector WHERE id = %s",
                [ask(about(invoice)).text, one["id"]],
            )
    return names


def run(names: dict[UUID, str], known: dict[str, Any]) -> list[str]:
    asked = {name: known[name] for name in Search.model_fields if name in known}
    found = find(OWNER, Search.model_validate({**asked, "limit": 50}))
    return [names[one.invoice_id] for one in found.results]


def measure(db: Connection) -> list[dict[str, Any]]:
    """What each search finds, and how much of it the words alone would have found.

    Someone else has the same files, so a search that forgets the owner would find them twice."""
    names = fill(db, OWNER)
    fill(db, STRANGER)
    report = []
    for known in known_searches():
        with _saved_ai("saved"):
            found = run(names, known)
        with _saved_ai(""):
            alone = run(names, known)
        right = set(known["right"])
        report.append(
            {name: known[name] for name in known if name != "right"}
            | {
                "right": len(right),
                "found": len(right & set(found)),
                "found_by_words_alone": len(right & set(alone)),
                "others": len(set(found) - right),
                # Every right one before any other.
                "right_first": set(found[: len(right)]) == right,
                "results": found,
            }
        )
    return report


@contextmanager
def _saved_ai(key: str) -> Iterator[None]:
    """The saved vectors with any key, and no AI without one."""
    settings, ask = get_settings(), embeddings.ask
    before = settings.gemini_api_key
    settings.gemini_api_key = key
    embeddings.ask = saved_ask()
    try:
        yield
    finally:
        settings.gemini_api_key = before
        embeddings.ask = ask


def table(report: list[dict[str, Any]]) -> str:
    lines = [
        "| Kind | Search | Right ones found | By words alone | Right ones first | Others |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for one in report:
        filters = [f"{name} {one[name]}" for name in Search.model_fields if name in one][
            ("q" in one) :
        ]
        what = ", ".join([*([f"“{one['q']}”"] if "q" in one else []), *filters])
        lines.append(
            f"| {one['kind']} | {what} | {one['found']} of {one['right']} "
            f"| {one['found_by_words_alone']} | {'yes' if one['right_first'] else '**no**'} "
            f"| {one['others']} |"
        )
    return "\n".join(lines)


def main() -> None:
    if "--ask" in sys.argv:
        print(ask_missing(), "AI requests")
        return
    # Imported here, because it only works with a local database.
    import os

    from app.db import connect
    from app.db.migrate import migrate
    from tests.conftest import drop, rebuild

    name = "careguide_searches"
    os.environ["DATABASE_URL"] = rebuild(name)
    get_settings.cache_clear()
    try:
        migrate(os.environ["DATABASE_URL"])
        with connect(autocommit=True) as db:
            report = measure(db)
    finally:
        drop(name)
    print(table(report))
    if "--save" in sys.argv:
        SAVED.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
