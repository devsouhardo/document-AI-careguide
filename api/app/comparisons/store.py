"""Reads both files at one moment, and keeps the answer with what it was made from."""

import hashlib
import json
from collections import Counter
from typing import Any
from uuid import UUID

from app import results
from app.comparisons.compare import compare
from app.comparisons.model import Compared, Side
from app.db import Connection
from app.extraction.tables import HARMLESS
from app.schema.result import Model

# Raise it when the same two files would now get another answer. Older answers are then outdated.
VERSION = 2


class Source(Model):
    """One file as it was when it was compared."""

    # Changes whenever the file is read again or a value of it is corrected.
    fingerprint: str
    unread: list[str]


class Saved(Model):
    """What `comparisons.result` holds. It never changes. What a person decides about a match is in
    `match_decisions`, and the answer with those decisions in `comparisons.decided`."""

    left: Source
    right: Source
    compared: Compared


def source(db: Connection, document: UUID) -> Source:
    """What a comparison depends on, without loading every value."""
    missing = unread(db, document)
    made_of = [
        VERSION,
        [[str(invoice), revision] for invoice, revision in results.revisions(db, document)],
        missing,
    ]
    digest = hashlib.sha256(json.dumps(made_of).encode()).hexdigest()
    return Source(fingerprint=digest, unread=missing)


def unread(db: Connection, document: UUID) -> list[str]:
    """The parts of a file that may hold an invoice nobody has read."""
    pages = db.execute(
        "SELECT page_number, detail FROM page_outcomes WHERE document_id = %(document)s "
        "AND (outcome = 'failed' OR (outcome = 'flagged' AND NOT EXISTS ("
        "SELECT 1 FROM invoices WHERE document_id = %(document)s AND page_number = ANY(pages)))) "
        "ORDER BY page_number",
        {"document": document},
    ).fetchall()
    found = [f"Page {page['page_number']}: {page['detail']}" for page in pages]
    for sheet in db.execute(
        "SELECT name, state, why, rows_skipped FROM sheets WHERE document_id = %s "
        "ORDER BY position",
        [document],
    ):
        name = f"Sheet {sheet['name']}" if sheet["name"] else "The table"
        if sheet["state"] != "used" and sheet["why"] not in HARMLESS:
            found.append(f"{name}: {sheet['why']}")
        rows = Counter(row["why"] for row in sheet["rows_skipped"] if row["why"] not in HARMLESS)
        found += [
            f"{name}, {count} {'row' if count == 1 else 'rows'}: {why}"
            for why, count in rows.items()
        ]
    return found


def wait_for_turn(db: Connection, owner: str, left: UUID, right: UUID) -> None:
    """Hold this until the answer is saved, so that two equal requests don't both make one. It
    lasts as long as the transaction, which must not be the one that reads: that one would still
    see the time before the wait."""
    db.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))",
        [json.dumps(["comparison", owner, str(left), str(right)])],
    )


def make(db: Connection, owner: str, left: UUID, right: UUID) -> tuple[UUID, bool]:
    """Compare two files that have been read. The same two unchanged files give the same answer,
    so that one is used again. Also says whether it is a new one."""
    one, other = source(db, left), source(db, right)
    known = db.execute(
        "SELECT id FROM comparisons WHERE left_document_id = %s AND right_document_id = %s "
        "AND result #>> '{left,fingerprint}' = %s AND result #>> '{right,fingerprint}' = %s "
        "ORDER BY created_at DESC LIMIT 1",
        [left, right, one.fingerprint, other.fingerprint],
    ).fetchone()
    if known:
        return known["id"], False
    compared = compare(results.load(db, left), results.load(db, right), one.unread, other.unread)
    saved = Saved(left=one, right=other, compared=compared)
    row = db.execute(
        "INSERT INTO comparisons (owner_id, left_document_id, right_document_id, result) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        [owner, left, right, saved.model_dump_json()],
    ).fetchone()
    assert row  # noqa: S101 - RETURNING gives one
    return row["id"], True


def outdated(db: Connection, saved: Saved, files: dict[Side, dict[str, Any]]) -> str | None:
    """Why the answer no longer fits the files, or None while it does."""
    for side, file in files.items():
        if file["status"] != "done":
            return f"The {side} file is being read again"
        was = saved.left if side == "left" else saved.right
        if source(db, file["id"]) != was:
            return f"The {side} file was read again or corrected since"
    return None


def decisions(db: Connection, comparison: UUID) -> list[dict[str, Any]]:
    """What a person said and hasn't taken back."""
    return db.execute(
        "SELECT left_position, right_position, same, created_at FROM match_decisions "
        "WHERE comparison_id = %s AND undone_at IS NULL ORDER BY left_position, right_position",
        [comparison],
    ).fetchall()


def decide(
    db: Connection, comparison: dict[str, Any], left: int, right: int, same: bool | None
) -> None:
    """Save whether these two are the same invoice, or take that back, and work out the answer
    again. The files must be locked and as they were when compared."""
    if same is None:
        db.execute(
            "UPDATE match_decisions SET undone_at = now() WHERE comparison_id = %s "
            "AND left_position = %s AND right_position = %s AND undone_at IS NULL",
            [comparison["id"], left, right],
        )
    else:
        db.execute(
            "INSERT INTO match_decisions (owner_id, comparison_id, left_position, right_position, "
            "same, created_by) VALUES (%s, %s, %s, %s, %s, %s)",
            [comparison["owner_id"], comparison["id"], left, right, same, comparison["owner_id"]],
        )
    said = {
        (row["left_position"] - 1, row["right_position"] - 1): row["same"]
        for row in decisions(db, comparison["id"])
    }
    answer = None
    if said:
        saved = Saved.model_validate(comparison["result"], strict=False)
        answer = compare(
            results.load(db, comparison["left_document_id"]),
            results.load(db, comparison["right_document_id"]),
            saved.left.unread,
            saved.right.unread,
            said,
        ).model_dump_json()
    db.execute("UPDATE comparisons SET decided = %s WHERE id = %s", [answer, comparison["id"]])


def is_open(compared: Compared, left: int, right: int) -> bool:
    """Whether these two are a question: an unsure match, or one of several that fit."""
    for one in compared.invoices:
        here, there = one.left and one.left.position, one.right and one.right.position
        if one.status == "unsure" and (
            (here, there) == (left, right)
            or (here == left and right in one.candidates)
            or (there == right and left in one.candidates)
        ):
            return True
    return False
