from decimal import Decimal
from pathlib import Path
from uuid import UUID

import psycopg
import pytest

from app.db import Connection, connect, diagram
from app.db.migrate import files, migrate

HASH = "a" * 64


def add_document(db: Connection, owner: str = "ana") -> UUID:
    row = db.execute(
        "INSERT INTO documents (owner_id, filename, content_type, size_bytes, storage_key) "
        "VALUES (%s, 'a.pdf', 'application/pdf', 1, gen_random_uuid()::text) RETURNING id",
        [owner],
    ).fetchone()
    assert row
    return UUID(str(row["id"]))


def add_invoice(db: Connection, document: UUID, owner: str = "ana", total: object = None) -> UUID:
    row = db.execute(
        "INSERT INTO invoices (owner_id, document_id, position, schema_version, total) "
        "VALUES (%s, %s, 1, 1, %s) RETURNING id",
        [owner, document, total],
    ).fetchone()
    assert row
    return UUID(str(row["id"]))


def count(db: Connection, table: str) -> int:
    row = db.execute(
        psycopg.sql.SQL("SELECT count(*) AS n FROM {}").format(psycopg.sql.Identifier(table))
    ).fetchone()
    assert row
    return int(row["n"])


def test_the_previous_version_upgrades_to_the_same_schema(
    empty_database: str, database: str
) -> None:
    names = [path.name for path in files()]

    assert migrate(empty_database, files()[:-1]) == names[:-1]
    assert migrate(empty_database) == names[-1:]
    assert migrate(empty_database) == []
    assert diagram.draw(empty_database) == diagram.draw(database)


def test_an_applied_migration_cannot_change(empty_database: str, tmp_path: Path) -> None:
    step = tmp_path / "0001_example.sql"
    step.write_text("CREATE TABLE example (id integer)")
    migrate(empty_database, [step])
    step.write_text("CREATE TABLE example (id bigint)")

    with pytest.raises(RuntimeError, match="changed after it was applied"):
        migrate(empty_database, [step])


def test_a_failed_migration_leaves_nothing_behind(empty_database: str, tmp_path: Path) -> None:
    good, bad = tmp_path / "0001_good.sql", tmp_path / "0002_bad.sql"
    good.write_text("CREATE TABLE example (id integer)")
    bad.write_text("CREATE TABLE example (id integer)")

    with pytest.raises(psycopg.errors.DuplicateTable):
        migrate(empty_database, [good, bad])
    assert migrate(empty_database, [good]) == ["0001_good.sql"]


def test_the_documented_diagram_matches_the_migrations(database: str) -> None:
    assert diagram.written() == diagram.draw(database), "Run `make db-diagram`"


@pytest.mark.parametrize(
    "amount", ["0.10", "0.00", "1250.00", "-12345678901234567890.123", "0.1000000000000000001"]
)
def test_money_comes_back_digit_for_digit(db: Connection, amount: str) -> None:
    invoice = add_invoice(db, add_document(db), total=Decimal(amount))

    row = db.execute("SELECT total, tax FROM invoices WHERE id = %s", [invoice]).fetchone()

    assert row
    assert isinstance(row["total"], Decimal)
    assert str(row["total"]) == amount
    assert row["tax"] is None


@pytest.mark.parametrize("amount", ["NaN", "Infinity"])
def test_money_must_be_a_number(db: Connection, amount: str) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        add_invoice(db, add_document(db), total=Decimal(amount))


def test_only_positions_and_sizes_are_floating_point(db: Connection) -> None:
    rows = db.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND data_type IN ('real', 'double precision')"
    ).fetchall()

    allowed = {"width", "height", "box_left", "box_top", "box_right", "box_bottom", "quality"}
    assert {row["column_name"] for row in rows} == allowed


def test_every_table_has_a_required_owner(db: Connection) -> None:
    rows = db.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' "
        "AND table_name NOT IN ('schema_migrations', 'usage_counts', 'ai_limits', 'deletions') "
        "AND table_name NOT IN (SELECT table_name FROM information_schema.columns "
        "WHERE column_name = 'owner_id' AND is_nullable = 'NO')"
    ).fetchall()

    assert rows == []


def test_a_row_cannot_join_another_persons_document(db: Connection) -> None:
    document = add_document(db, "ana")

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        add_invoice(db, document, owner="ben")


def test_corrections_outlive_reprocessing_but_not_the_document(db: Connection) -> None:
    document = add_document(db)
    invoice = add_invoice(db, document)
    db.execute(
        "INSERT INTO corrections (owner_id, document_id, invoice_id, field, created_by) "
        "VALUES ('ana', %s, %s, 'total', 'ana')",
        [document, invoice],
    )

    db.execute("DELETE FROM invoices WHERE id = %s", [invoice])
    assert count(db, "corrections") == 1

    db.execute("DELETE FROM documents WHERE id = %s", [document])
    assert count(db, "corrections") == 0


def test_a_usable_reply_is_saved_once(db: Connection) -> None:
    document = add_document(db)
    save = (
        "INSERT INTO ai_calls (owner_id, document_id, page_number, model, prompt_version, "
        "request_hash, outcome, reply) VALUES ('ana', %s, 1, 'm', 'v1', %s, %s, '{}')"
    )

    db.execute(save, [document, HASH, "invalid"])
    db.execute(save, [document, HASH, "ok"])
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(save, [document, HASH, "ok"])


def test_connections_commit_on_success_and_undo_on_error(db: Connection) -> None:
    with connect() as other:
        add_document(other)
    with pytest.raises(ZeroDivisionError), connect() as other:
        add_document(other)
        raise ZeroDivisionError

    assert count(db, "documents") == 1
