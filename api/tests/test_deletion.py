"""A deleted file is gone everywhere, whoever or whatever deleted it, and whatever goes wrong."""

import hashlib
import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from time import sleep
from typing import Any
from uuid import UUID, uuid4

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from google.cloud.storage import Blob
from pydantic import ValidationError

from app import storage, worker
from app.db import Connection, connect
from app.documents import deletion
from app.files import steps as files
from app.files.sheets import CSV
from app.jobs import add
from app.jobs.queue import EMBED
from app.main import app
from app.mcp import keys
from app.mcp import server as agents
from app.settings import ROOT, Settings, get_settings
from tests.auth import headers
from tests.crash.look import SHARED, look, tables
from tests.crash.stage import SHEET, Point, Stage, Stop, add_file
from tests.test_corrections import decide, invoices, read
from tests.test_database import add_document, count
from tests.test_documents import done, known
from tests.test_pdf import upload
from tests.test_reprocess import again
from tests.test_suppliers import accept, named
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


def an_agent() -> keys.Caller:
    made = keys.make_key(keys.NewKey(name="Claude Code", access="full"), "ana")
    who = keys.caller(made.key, "here")
    assert who
    return who


def suggested(invoice: dict[str, Any]) -> dict[str, Any]:
    """Another value for the first one of these that is open."""
    fields = ("customer", "invoice_number", "tax", "total")
    field = next(name for name in fields if invoice[name]["status"] == "needs_review")
    about = {"invoice_id": invoice["id"], "revision": invoice["revision"], "line": None}
    return about | {"field": field, "value": "123", "reason": "It says so"}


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
    who = an_agent()
    for one in (paper, sheet):
        assert not agents.call(who, "get_document", {"document_id": str(one)}).is_error
        said = agents.call(who, "suggest_correction", suggested(invoices(one)[0]))
        assert not said.is_error, said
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
    assert {row["name"] for row in names} <= {
        "document_ai",
        "pages:ana",
        "agents:ana",
        "suggestions:ana",
        *get_settings().ai_limits,
    }
    left = db.execute("SELECT * FROM deletions").fetchall()
    assert {row["document_id"] for row in left} == {paper, sheet}
    assert all(row["erased_at"] for row in left)
    # And that an agent asked something, but not about which file.
    calls = db.execute("SELECT * FROM agent_calls JOIN access_keys ON key_id = access_keys.id")
    kept = str(calls.fetchall())
    assert "get_document" in kept
    assert not [one for one in (paper, sheet) if str(one) in kept]
    assert {
        "ai_limits",
        "usage_counts",
        "schema_migrations",
        "access_keys",
        "agent_calls",
    } == SHARED


@pytest.mark.parametrize("how", ["asked", "old"])
def test_answers_that_rest_on_each_other_go_too(db: Connection, how: str) -> None:
    """Some decisions rest on an answer that was taken back, and others on one that still counts."""
    private = "Verysecret Name Ltd"
    gone, stays = add_stored(db), add_stored(db)
    for one in (gone, stays):
        read(db, one, named(*[private] * 4))
        accept(one, *invoices(one))
    decide(invoices(gone)[0], "supplier", value="Somebody Else Ltd")
    accept(gone, *invoices(gone)[1:])
    assert count(db, "corrections") == 4 + 4 + 1 + 3
    before = db.execute("SELECT * FROM corrections WHERE document_id = %s", [stays]).fetchall()

    if how == "asked":
        assert delete(gone) == 204
    else:
        age(db, gone, days=7, minutes=1)
        worker.run({})

    assert db.execute("SELECT * FROM corrections").fetchall() == before
    assert not any(name.startswith(storage.folder(gone)) for name in stored())
    assert delete(stays) == 204
    # Nothing that survives holds a word of the files.
    left = {name: found for name, found in tables(db).items() if found}
    assert private not in str(left) and "Somebody Else" not in str(left)
    assert count(db, "corrections") == 0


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


def test_an_upload_finished_at_the_last_moment_is_kept(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    [begun] = begin(("a.pdf", PDF))
    send(begun, PDF)
    age(db, begun["id"], hours=25)
    find = deletion._too_old

    def found_then_finished(but: list[UUID]) -> UUID | None:
        found = find(but)
        db.execute("UPDATE documents SET status = 'processing'")
        return found

    monkeypatch.setattr(deletion, "_too_old", found_then_finished)
    assert deletion.clean_up() == 0
    assert (count(db, "documents"), count(db, "deletions"), len(stored())) == (1, 0, 1)


def test_only_files_that_are_gone_are_counted(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    broken, *_ = [add_stored(db) for _ in range(3)]
    db.execute("UPDATE documents SET created_at = now() - interval '8 days'")
    real = storage.empty

    def empty(place: str) -> None:
        if str(broken) in place:
            raise OSError
        real(place)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "empty", empty)
        assert deletion.clean_up() == 2
    assert "Deleted files: 2, failed: 1" in caplog.text
    assert deletion.clean_up() == 1

    # Emptying the folders once more deletes no file.
    caplog.clear()
    db.execute("UPDATE deletions SET deleted_at = now() - interval '25 hours'")
    assert deletion.clean_up() == 0
    assert (count(db, "deletions"), "Deleted files" in caplog.text) == (0, False)


# --- At the same moment as something else -------------------------------------------------------


def delete_during(document: UUID, act: Callable[[], Any]) -> Any:
    """Delete the file in a transaction that ends only once `act` waits for it."""
    with ThreadPoolExecutor(1) as pool:
        with connect() as deleting, connect(autocommit=True) as watching:
            deletion.forget(deleting, document)
            acting = pool.submit(act)
            _until_waiting(watching, acting)
        return acting.result()


def _until_waiting(db: Connection, acting: Future[Any]) -> None:
    for _ in range(500):
        if (
            acting.done()
            or db.execute(
                "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() "
                "AND wait_event_type = 'Lock'"
            ).fetchone()
        ):
            return
        sleep(0.01)


# What a person can do to a file, and what is deleted under it.
WRITES = [
    "compare",
    "compare_right",
    "decide",
    "correct",
    "accept",
    "accept_suggestion",
    "dismiss_suggestion",
    "accept_supplier",
    "join",
    "read_again",
    "complete",
]


@pytest.mark.parametrize("write", WRITES)
def test_a_change_to_a_file_that_is_being_deleted_finds_nothing(db: Connection, write: str) -> None:
    left, right = (done(db, result=known()) for _ in range(2))
    if write == "accept_supplier":
        read(db, left, named("Acme Ltd", "Acme Ltd"))
    db.execute("UPDATE documents SET page_count = 5")
    two = {"left_document_id": str(left), "right_document_id": str(right)}
    first = invoices(left)[0]
    if write == "decide":
        compared = client.post("/comparisons", json=two, headers=headers()).json()["id"]
    if write == "complete":
        upload(db, left, b"x")
        db.execute("DELETE FROM jobs")
        db.execute(
            "UPDATE documents SET status = 'uploading', size_bytes = 1, sha256 = %s WHERE id = %s",
            [hashlib.sha256(b"x").hexdigest(), left],
        )
        db.execute("UPDATE documents SET filename = 'a.csv' WHERE id = %s", [left])
    suggestion = ""
    if write.endswith("suggestion"):
        assert not agents.call(an_agent(), "suggest_correction", suggested(first)).is_error
        suggestion = invoices(left)[0]["suggestions"][0]["id"]
    if write == "read_again":
        add(db, "ana", left, files.OPEN)
    method, path, body = {
        "compare": ("POST", "/comparisons", two),
        "compare_right": ("POST", "/comparisons", two),
        "decide": (
            "PUT",
            f"/comparisons/{compared if write == 'decide' else ''}/decisions",
            {"left": 1, "right": 1, "same": True},
        ),
        "correct": (
            "PATCH",
            f"/invoices/{first['id']}",
            {"revision": 1, "field": "supplier", "action": "change", "value": "Acme"},
        ),
        "accept": (
            "POST",
            f"/invoices/{first['id']}/accept",
            {"revision": 1, "values": [{"line": 1, "field": "quantity"}]},
        ),
        "accept_suggestion": (
            "PATCH",
            f"/invoices/{first['id']}",
            {
                "revision": 1,
                "field": "customer",
                "action": "change",
                "value": "123",
                "suggestion": suggestion,
            },
        ),
        "dismiss_suggestion": ("DELETE", f"/suggestions/{suggestion}", None),
        "accept_supplier": (
            "POST",
            f"/documents/{left}/accept-supplier",
            {"invoices": [{"id": one["id"], "revision": 1} for one in invoices(left)]},
        ),
        "join": ("PUT", f"/documents/{left}/pages/2/start", {"choice": "join"}),
        "read_again": ("POST", f"/documents/{left}/reprocess", {"what": "all"}),
        "complete": ("POST", f"/documents/{left}/complete", None),
    }[write]

    answer = delete_during(
        right if write == "compare_right" else left,
        lambda: client.request(method, path, json=body, headers=headers()),
    )

    assert (answer.status_code, answer.json()) == (404, {"detail": "Not found"})
    assert (count(db, "corrections"), count(db, "comparisons"), count(db, "documents")) == (0, 0, 1)


def test_a_suggestion_for_a_file_that_is_being_deleted_finds_nothing(db: Connection) -> None:
    document = done(db, result=known())
    who, asked = an_agent(), suggested(invoices(document)[0])

    answer = delete_during(document, lambda: agents.call(who, "suggest_correction", asked))

    assert answer.is_error and "Not found" in answer.content[0].text
    assert (count(db, "suggestions"), count(db, "documents")) == (0, 0)


@pytest.mark.parametrize("kind", [files.READ, files.EXTRACT, EMBED])
def test_a_reply_that_is_saved_while_its_file_is_deleted_is_dropped(
    db: Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    ending: list[threading.Thread] = []
    with monkeypatch.context() as patch:
        stage = Stage(patch)
        document = add_file(db, "pages")

        def happens(now: Point, job: Any) -> None:
            if (now, job.kind) != (Point.REPLY, kind) or ending:
                return
            deleting = connect(autocommit=True)
            deleting.execute("BEGIN")
            deletion.forget(deleting, document)

            def end() -> None:
                _until_waiting(db, Future())
                deleting.execute("COMMIT")
                deleting.close()

            ending.append(threading.Thread(target=end))
            ending[0].start()

        stage.happens = happens
        stage.run()
        ending[0].join()
    deletion.clean_up()

    assert {table: found for table, found in rows(db).items() if found} == {}
    assert stored() == set()
    assert "ForeignKeyViolation" not in caplog.text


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

    def forget(db: Connection, document: UUID, **how: bool) -> None:
        if document == documents[1]:
            raise OSError("the database is down")
        real_forget(db, document, **how)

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


@pytest.mark.parametrize("point", [Point.CLAIMED, Point.WORKED, Point.SAVED])
def test_deleting_while_answers_are_put_back_leaves_nothing(
    db: Connection, monkeypatch: pytest.MonkeyPatch, point: Point
) -> None:
    """The same while a file with answers that rest on each other is read for a second time."""
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    stage = Stage(monkeypatch)
    document = add_file(db, "pages")
    stage.run()
    one, other = invoices(document)[:2]
    answer = decide(one, "supplier", action="accept")["supplier"]["decision"]["id"]
    covered = decide(other, "supplier", action="accept")["supplier"]["decision"]["id"]
    db.execute("UPDATE corrections SET because_of = %s WHERE id = %s", [answer, covered])
    again(document, what="all")
    # Every step but the one that puts the file together had its turn in the test above.
    deleted = _delete_at(stage, document, point, set(worker.STEPS) - {files.BUILD})

    stage.run()

    assert deleted == [files.BUILD]
    assert {table: found for table, found in rows(db).items() if found} == {}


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
