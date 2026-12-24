"""A deleted file is gone everywhere, whoever or whatever deleted it, and whatever goes wrong."""

import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from google.cloud.storage import Blob
from pydantic import ValidationError

from app import storage, worker
from app.db import Connection
from app.documents import deletion
from app.files import steps as files
from app.files.sheets import CSV
from app.main import app
from app.settings import ROOT, Settings, get_settings
from tests.auth import headers
from tests.crash.look import SHARED, look, tables
from tests.crash.stage import SHEET, Point, Stage, Stop, add_file
from tests.test_corrections import decide, invoices
from tests.test_database import add_document, count
from tests.test_pdf import upload
from tests.test_reprocess import again
from tests.test_uploads import PDF, begin, send

client = TestClient(app)


@pytest.fixture(autouse=True)
def own_bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A bucket for each test, so that an object in an unexpected place is noticed too."""
    name = f"deletion-{uuid4()}"
    storage.bucket().client.create_bucket(name)
    monkeypatch.setattr(get_settings(), "bucket", name)
    storage.bucket.cache_clear()
    yield
    storage.empty("")
    storage.bucket().delete()
    storage.bucket.cache_clear()


@pytest.fixture(autouse=True)
def started(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """A worker that is started empties the folders at once, before anything else goes on."""
    starts: list[bool] = []

    def start() -> None:
        starts.append(True)
        deletion.clean_up()

    monkeypatch.setattr("app.documents.start_worker", start)
    return starts


def delete(document: UUID | str, person: str = "ana") -> int:
    return client.delete(f"/documents/{document}", headers=headers(person)).status_code


def stored() -> set[str]:
    return {blob.name for blob in storage.bucket().list_blobs()}


def rows(db: Connection) -> dict[str, int]:
    """How many rows each table has, also one that is added later."""
    return {name: len(found) for name, found in tables(db).items() if name != "deletions"}


def age(db: Connection, document: UUID | str, **how: float) -> None:
    db.execute(
        "UPDATE documents SET created_at = now() - %s WHERE id = %s", [timedelta(**how), document]
    )


def add_stored(db: Connection, owner: str = "ana") -> UUID:
    document = add_document(db, owner)
    upload(db, document, b"a file", owner)
    db.execute("DELETE FROM jobs")
    db.execute("UPDATE documents SET status = 'done' WHERE id = %s", [document])
    return document


def add_everything(
    db: Connection, stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> tuple[UUID, UUID]:
    """Two files that leave something in every table and in every kind of stored object."""
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    paper = add_file(db, "pages")
    sheet = add_document(db)
    db.execute(
        "UPDATE documents SET status = 'processing', content_type = %s WHERE id = %s", [CSV, sheet]
    )
    upload(db, sheet, SHEET)
    stage.run()
    decide(invoices(paper)[0], "supplier", value="Somebody Else Ltd")
    again(paper, what="all")
    stage.run()
    chosen = client.put(
        f"/documents/{paper}/pages/2/start", json={"choice": "join"}, headers=headers()
    )
    assert chosen.status_code == 202, chosen.text
    stage.run()
    two = {"left_document_id": str(paper), "right_document_id": str(sheet)}
    made = client.post("/comparisons", json=two, headers=headers()).json()
    db.execute(
        "INSERT INTO match_decisions (owner_id, comparison_id, left_position, right_position, "
        "same, created_by) VALUES ('ana', %s, 1, 1, true, 'ana')",
        [made["id"]],
    )
    return paper, sheet


# --- Everything goes ---------------------------------------------------------------------------


def test_nothing_is_left_of_a_deleted_file(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        paper, sheet = add_everything(db, Stage(patch), patch)
    empty = [name for name, found in rows(db).items() if not found]
    assert empty == [], "Fill the new table in add_everything, so that this test can prove it goes"
    assert all(name.startswith((storage.folder(paper), storage.folder(sheet))) for name in stored())
    kinds = {name.removeprefix(storage.folder(paper)).split("/")[0] for name in stored()}
    assert {"original", "pages", "ocr"} <= kinds

    # One is asked for, the other is too old.
    assert delete(paper) == 204
    age(db, sheet, days=7, minutes=1)
    worker.run({})

    assert {name: found for name, found in rows(db).items() if found} == {}
    assert stored() == set()
    # What stays is a count for each limit, and the bare ID for one more day.
    names = db.execute("SELECT name FROM usage_counts").fetchall()
    assert {row["name"] for row in names} <= {"document_ai", "pages:ana", *get_settings().ai_limits}
    left = db.execute("SELECT * FROM deletions").fetchall()
    assert {row["document_id"] for row in left} == {paper, sheet}
    assert all(row["erased_at"] for row in left)
    assert {"ai_limits", "usage_counts", "schema_migrations"} == SHARED


def test_the_other_files_stay_as_they_are(db: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch:
        paper, sheet = add_everything(db, Stage(patch), patch)
    before = look(db, paper)

    assert delete(sheet) == 204

    after = look(db, paper)
    assert after["storage"] == before["storage"]
    assert after["GET/results"] == before["GET/results"]
    # The comparison holds values of both files, so it goes with either of them.
    assert (count(db, "comparisons"), count(db, "match_decisions")) == (0, 0)
    assert after["sheets"] == []


def test_only_its_owner_can_delete_it_and_only_once(db: Connection, started: list[bool]) -> None:
    document = add_stored(db)

    assert delete(document, "ben") == delete(uuid4(), "ben") == 404
    assert stored()
    assert delete(document) == 204
    assert delete(document) == 404
    assert client.get(f"/documents/{document}", headers=headers()).status_code == 404
    assert (stored(), started) == (set(), [True])


def test_the_same_file_can_be_uploaded_again(db: Connection) -> None:
    [first] = begin(("a.pdf", PDF))
    db.execute("UPDATE documents SET status = 'done'")
    assert begin(("a.pdf", PDF))[0]["duplicate_of"] == first["id"]

    delete(first["id"])

    assert begin(("a.pdf", PDF))[0]["upload"]


# --- Too old -----------------------------------------------------------------------------------


def test_old_files_go_without_anyone_asking(db: Connection) -> None:
    old, young = add_stored(db), add_stored(db, "ben")
    age(db, old, days=7, minutes=1)
    age(db, young, days=6, hours=23)

    worker.run({})

    assert db.execute("SELECT id FROM documents").fetchall() == [{"id": young}]
    assert stored() == {f"documents/{young}/original"}


def test_the_time_is_a_setting_and_everyone_is_told(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def told() -> tuple[int, str]:
        found = client.get("/documents", headers=headers()).json()
        return found["kept_days"], found["documents"][0]["kept_until"]

    document = add_stored(db)
    db.execute("UPDATE documents SET created_at = '2026-12-01T10:00:00Z'")
    assert told() == (7, "2026-12-08T10:00:00Z")
    monkeypatch.setattr(get_settings(), "files_kept_days", 30)
    assert told() == (30, "2026-12-31T10:00:00Z")

    age(db, document, days=29)
    worker.run({})
    assert count(db, "documents") == 1
    age(db, document, days=31)
    worker.run({})
    assert count(db, "documents") == 0


@pytest.mark.parametrize("days", [0, -1, ""])
def test_a_wrong_time_stops_the_app_and_deletes_nothing(
    monkeypatch: pytest.MonkeyPatch, days: object
) -> None:
    monkeypatch.setenv("FILES_KEPT_DAYS", str(days))
    with pytest.raises(ValidationError, match="files_kept_days"):
        Settings()


def test_the_buckets_own_rule_never_comes_first() -> None:
    """It deletes what is left of files that this app has lost track of, not files in use."""
    rules = json.loads((ROOT / "infra" / "file-cleanup.json").read_text())["rule"]
    # A day until the next daily start, and one more in case that one fails.
    assert [rule["action"] for rule in rules] == [{"type": "Delete"}]
    assert rules[0]["condition"]["age"] >= get_settings().files_kept_days + 2


# --- When something goes wrong -----------------------------------------------------------------


def test_one_file_that_cannot_be_deleted_does_not_stop_the_others(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    documents = [add_stored(db) for _ in range(4)]
    for number, document in enumerate(documents):
        age(db, document, days=20 - number)
    real_empty, real_forget = storage.empty, deletion.forget

    def empty(place: str) -> None:
        if str(documents[0]) in place:
            raise OSError("storage is down")
        real_empty(place)

    def forget(db: Connection, document: UUID) -> None:
        if document == documents[1]:
            raise OSError("the database is down")
        real_forget(db, document)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "empty", empty)
        patch.setattr(deletion, "forget", forget)
        worker.run({})

    assert {name.split("/")[1] for name in stored()} == {str(one) for one in documents[:2]}
    # The first can't be found any more, and is remembered. The second is still there.
    waiting = db.execute("SELECT document_id FROM deletions WHERE erased_at IS NULL").fetchall()
    assert waiting == [{"document_id": documents[0]}]
    assert db.execute("SELECT id FROM documents").fetchall() == [{"id": documents[1]}]

    worker.run({})
    assert (stored(), count(db, "documents")) == (set(), 0)


def test_an_object_that_storage_will_not_delete_is_tried_again(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = add_stored(db)
    for page in range(1, 4):
        storage.bucket().blob(files.image_key(document, page)).upload_from_string(b"page")
    stuck = files.image_key(document, 2)
    real = Blob.delete

    def delete_blob(blob: Blob, **options: Any) -> None:
        if blob.name == stuck:
            raise OSError("try later")
        real(blob, **options)

    delete(document)
    storage.bucket().blob(stuck).upload_from_string(b"page")
    db.execute("UPDATE deletions SET erased_at = NULL")
    with monkeypatch.context() as patch:
        patch.setattr(Blob, "delete", delete_blob)
        deletion.clean_up()
    assert stored() == {stuck}
    assert db.execute("SELECT erased_at FROM deletions").fetchall() == [{"erased_at": None}]

    deletion.clean_up()
    assert stored() == set()


def test_a_stop_right_after_the_database_loses_no_file(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = add_stored(db)

    def stop(place: str) -> None:
        raise Stop

    age(db, document, days=8)
    with monkeypatch.context() as patch:
        patch.setattr(storage, "empty", stop)
        with pytest.raises(Stop):
            deletion.clean_up()
    assert (count(db, "documents"), len(stored())) == (0, 1)

    deletion.clean_up()
    assert stored() == set()


def test_a_worker_that_cannot_start_leaves_the_folder_to_the_next(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError

    document = add_stored(db)
    monkeypatch.setattr("app.documents.start_worker", broken)

    assert delete(document) == 204
    assert client.get("/documents", headers=headers()).json()["documents"] == []
    worker.run({})
    assert stored() == set()


def test_many_old_files_do_not_keep_one_worker_busy(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [0.0]

    def slow(place: str) -> None:
        clock[0] += 60

    for _ in range(12):
        age(db, add_document(db), days=8)
    monkeypatch.setattr(deletion, "monotonic", lambda: clock[0])
    monkeypatch.setattr(storage, "empty", slow)

    assert deletion.clean_up(timedelta(minutes=8)) == 8
    assert deletion.clean_up(timedelta(minutes=8)) == 4
    assert count(db, "documents") == 0


def test_deleting_does_not_stop_the_reading(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> int:
        raise OSError

    monkeypatch.setattr(deletion, "clean_up", broken)
    assert worker.run({}) == 0


# --- What comes late ---------------------------------------------------------------------------


@pytest.mark.parametrize("point", [Point.CLAIMED, Point.REPLY, Point.WORKED, Point.SAVED])
@pytest.mark.parametrize("name", ["pages", "sheet"])
def test_deleting_while_a_file_is_read_leaves_nothing(
    db: Connection, monkeypatch: pytest.MonkeyPatch, name: str, point: Point
) -> None:
    """At this point of each step in turn, until every step of the file had its turn."""
    done: set[str] = set()
    for _ in worker.STEPS:
        with monkeypatch.context() as patch:
            stage = Stage(patch)
            document = add_file(db, name)
            deleted = _delete_at(stage, document, point, done)
            stage.run()
        if not deleted:
            break
        assert {table: found for table, found in rows(db).items() if found} == {}
        assert stored() == set()
    assert len(done) >= (2 if name == "sheet" else 4)


def _delete_at(stage: Stage, document: UUID, point: Point, done: set[str]) -> list[str]:
    deleted: list[str] = []

    def happens(now: Point, job: Any) -> None:
        if now == point and not deleted and job.kind not in done:
            done.add(job.kind)
            deleted.append(job.kind)
            assert delete(document) == 204

    stage.happens = happens
    return deleted


def test_a_late_page_that_cannot_be_removed_at_once_is_not_forgotten(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = add_stored(db)
    delete(document)
    storage.bucket().blob(files.image_key(document, 1)).upload_from_string(b"late")

    def broken(place: str) -> None:
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(storage, "empty", broken)
        deletion.came_late(document)
    assert stored()

    deletion.clean_up()
    assert stored() == set()


def test_a_file_that_arrives_after_its_deletion_goes_a_day_later(db: Connection) -> None:
    [begun] = begin(("a.pdf", PDF))
    delete(begun["id"])
    # The link still works for a few minutes.
    assert send(begun, PDF) == 200

    deletion.clean_up()
    assert stored()
    db.execute("UPDATE deletions SET deleted_at = now() - interval '25 hours'")
    deletion.clean_up()

    assert stored() == set()
    assert count(db, "deletions") == 0


def test_a_worker_leaves_no_copy_on_its_machine(db: Connection) -> None:
    path = files.download(add_stored(db))
    assert path.exists()

    worker.run({})

    assert not path.exists()


def test_a_link_to_a_picture_stops_working(db: Connection) -> None:
    document = add_stored(db)
    link = storage.view_link(f"{storage.folder(document)}original", timedelta(minutes=15))
    assert httpx.get(link).status_code == 200
    delete(document)
    assert httpx.get(link).status_code == 404
