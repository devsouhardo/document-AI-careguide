import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import NotFound

from app.db import Connection
from app.documents import deletion, kinds, uploads
from app.main import app
from app.settings import ROOT, get_settings
from app.storage import bucket
from tests.auth import headers

client = TestClient(app)
PDF = (ROOT / "fixtures" / "sample.pdf").read_bytes()


@pytest.fixture(autouse=True)
def workers(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Counts the workers that would have started."""
    started: list[bool] = []
    monkeypatch.setattr(uploads, "start_worker", lambda: started.append(True))
    return started


def about(name: str, data: bytes) -> dict[str, Any]:
    digest = hashlib.sha256(data).hexdigest()
    return {"filename": name, "size_bytes": len(data), "sha256": digest}


def begin(*files: tuple[str, bytes], person: str = "ana") -> list[dict[str, Any]]:
    body = {"files": [about(name, data) for name, data in files]}
    response = client.post("/documents", json=body, headers=headers(person))
    assert response.status_code == 201, response.text
    answer: list[dict[str, Any]] = response.json()
    return answer


def send(begun: dict[str, Any], data: bytes) -> int:
    link = begun["upload"]
    return httpx.put(link["url"], content=data, headers=link["headers"]).status_code


def complete(document: str, person: str = "ana") -> Any:
    return client.post(f"/documents/{document}/complete", headers=headers(person))


def upload(name: str, data: bytes) -> dict[str, Any]:
    [begun] = begin((name, data))
    assert send(begun, data) == 200
    answer: dict[str, Any] = complete(begun["id"]).json()
    return answer


def stored(document: str) -> bool:
    return bool(bucket().blob(f"documents/{document}/original").exists())


def test_a_file_is_uploaded_and_processing_starts(db: Connection, workers: list[bool]) -> None:
    document = upload("March.PDF", PDF)

    assert (document["filename"], document["status"]) == ("March.PDF", "processing")
    assert workers == [True]
    assert db.execute("SELECT kind, owner_id FROM jobs").fetchall() == [
        {"kind": "open_file", "owner_id": "ana"}
    ]


def test_one_bad_file_leaves_the_others_alone(db: Connection) -> None:
    files = [(f"{n}.pdf", PDF + bytes([n])) for n in range(5)]
    begun = begin(*files)
    assert len({one["id"] for one in begun}) == 5

    statuses = []
    for n, (one, (_, data)) in enumerate(zip(begun, files, strict=True)):
        # The third browser sends something else of the same size.
        send(one, data if n != 2 else b"x" * len(data))
        statuses.append(complete(one["id"]).json()["status"])

    assert statuses == ["processing", "processing", "failed", "processing", "processing"]


def test_files_that_cannot_be_taken_say_why_without_stopping_the_rest(db: Connection) -> None:
    answers = client.post(
        "/documents",
        json={
            "files": [
                about("notes.docx", b"x"),
                about("empty.pdf", b""),
                about("huge.pdf", b"x") | {"size_bytes": kinds.MOST_BYTES + 1},
                about("good.pdf", PDF),
            ]
        },
        headers=headers(),
    ).json()

    assert [bool(one["upload"]) for one in answers] == [False, False, False, True]
    assert "isn't supported" in answers[0]["error"]
    assert "empty" in answers[1]["error"]
    assert "larger than 50 MB" in answers[2]["error"]


def test_the_link_is_for_one_file_size_and_type_for_a_short_time(db: Connection) -> None:
    [first, second] = begin(("a.pdf", PDF), ("b.csv", b"a,b"))
    url = httpx.URL(first["upload"]["url"])

    assert first["id"] in url.path
    assert second["id"] not in url.path
    assert url.params["X-Goog-Expires"] == "900"
    signed = url.params["X-Goog-SignedHeaders"].split(";")
    assert set(signed) == {
        "content-type",
        "host",
        "x-goog-content-length-range",
        "x-goog-if-generation-match",
    }
    assert first["upload"]["headers"] == {
        "Content-Type": "application/pdf",
        "x-goog-content-length-range": f"{len(PDF)},{len(PDF)}",
        "x-goog-if-generation-match": "0",
    }


def test_another_person_cannot_complete_it(db: Connection, workers: list[bool]) -> None:
    [begun] = begin(("a.pdf", PDF))
    send(begun, PDF)

    assert complete(begun["id"], person="ben").status_code == 404
    assert workers == []


@pytest.mark.parametrize(
    ("promised", "sent", "name", "reason"),
    [
        (PDF, PDF[:-1], "a.pdf", "different size"),
        (PDF, b"%PDF-" + b"x" * (len(PDF) - 5), "a.pdf", "isn't the one you chose"),
        (b"MZ pretending", b"MZ pretending", "a.pdf", "is a program, not a PDF"),
        (b"x" * 9, b"x" * 9, "a.pdf", "isn't really a PDF"),
        (PDF, PDF, "a.xlsx", "isn't really a XLSX"),
        (b"a\0b", b"a\0b", "a.csv", "isn't really a CSV"),
    ],
)
def test_the_stored_file_is_checked(
    db: Connection, workers: list[bool], promised: bytes, sent: bytes, name: str, reason: str
) -> None:
    [begun] = begin((name, promised))
    # Straight into storage, past the checks Google makes on the link itself.
    bucket().blob(f"documents/{begun['id']}/original").upload_from_string(sent)
    document = complete(begun["id"]).json()

    assert document["status"] == "failed"
    assert reason in document["error"]
    assert not stored(begun["id"])
    assert workers == []


def test_completing_before_the_file_arrives_can_be_tried_again(db: Connection) -> None:
    [begun] = begin(("a.pdf", PDF))

    assert complete(begun["id"]).status_code == 409
    send(begun, PDF)
    assert complete(begun["id"]).json()["status"] == "processing"


def test_completing_twice_changes_nothing(db: Connection, workers: list[bool]) -> None:
    [begun] = begin(("a.pdf", PDF))
    send(begun, PDF)
    answers: list[Any] = []
    calls = [
        threading.Thread(target=lambda: answers.append(complete(begun["id"]))) for _ in range(4)
    ]
    for call in calls:
        call.start()
    for call in calls:
        call.join()

    assert [answer.json()["status"] for answer in answers] == ["processing"] * 4
    assert workers == [True]
    assert db.execute("SELECT count(*) AS n FROM jobs").fetchone() == {"n": 1}


def test_a_worker_that_cannot_start_can_be_tried_again(
    db: Connection, workers: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError

    [begun] = begin(("a.pdf", PDF))
    send(begun, PDF)
    with monkeypatch.context() as patch:
        patch.setattr(uploads, "start_worker", broken)
        assert complete(begun["id"]).status_code == 503

    assert complete(begun["id"]).json()["status"] == "processing"
    assert workers == [True]


def test_the_same_file_again_names_the_first(db: Connection) -> None:
    first = upload("a.pdf", PDF)
    [again] = begin(("renamed.pdf", PDF))
    [theirs] = begin(("a.pdf", PDF), person="ben")

    assert again["upload"] is None
    assert again["error"] == "You already uploaded this file"
    assert again["duplicate_of"] == first["id"]
    # Another person's copy is their own business, and must not give this one away.
    assert theirs["upload"]


def test_a_file_that_failed_can_be_uploaded_again(db: Connection) -> None:
    upload("a.pdf", PDF)
    db.execute("UPDATE documents SET status = 'failed'")

    assert begin(("a.pdf", PDF))[0]["upload"]


def test_unfinished_uploads_are_removed(db: Connection) -> None:
    [old, new] = begin(("old.pdf", PDF), ("new.pdf", PDF + b" "))
    send(old, PDF)
    db.execute(
        "UPDATE documents SET created_at = now() - interval '25 hours' WHERE id = %s", [old["id"]]
    )

    assert deletion.clean_up() == 1
    assert not stored(old["id"])
    assert db.execute("SELECT filename FROM documents").fetchall() == [{"filename": "new.pdf"}]
    with pytest.raises(NotFound):
        bucket().blob(f"documents/{new['id']}/original").delete()


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\bills\\a.pdf", "a.pdf"),
        ("a\u202efdp.exe.pdf", "afdp.exe.pdf"),
        ("a\nb.pdf", "ab.pdf"),
    ],
)
def test_file_names_are_only_names(db: Connection, name: str, shown: str) -> None:
    [begun] = begin((name, PDF))

    assert begun["filename"] == shown
    assert f"/documents/{begun['id']}/original?" in begun["upload"]["url"]


@pytest.mark.parametrize(
    "file",
    [
        {"filename": "a.pdf", "size_bytes": 1, "sha256": "no"},
        {"filename": "a.pdf", "size_bytes": -1, "sha256": "a" * 64},
        {"filename": "/", "size_bytes": 1, "sha256": "a" * 64},
        {"filename": "a" * 256, "size_bytes": 1, "sha256": "a" * 64},
    ],
)
def test_nonsense_is_refused(file: dict[str, Any]) -> None:
    response = client.post("/documents", json={"files": [file]}, headers=headers())
    assert response.status_code == 422


def test_one_person_can_only_upload_so_many_files_a_day(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "files_a_day_each", 2)
    begun = begin(*((f"{n}.pdf", PDF + bytes([n])) for n in range(3)))

    assert [bool(one["upload"]) for one in begun] == [True, True, False]
    assert begun[2]["error"] == "You've reached today's limit of 2 files. Upload it tomorrow"
    assert begin(("a.pdf", PDF), person="ben")[0]["upload"]


def test_beginning_again_goes_on_with_the_unfinished_upload(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "files_a_day_each", 1)
    [first] = begin(("a.pdf", PDF))
    db.execute("UPDATE documents SET created_at = now() - interval '23 hours 59 minutes'")

    [again] = begin(("a.pdf", PDF))

    assert again["id"] == first["id"]
    assert send(again, PDF) == 200
    # It counts from now, or it would be removed as unfinished in a minute.
    assert db.execute(
        "SELECT now() - created_at < '1 minute' AS new FROM documents"
    ).fetchall() == [{"new": True}]
    # The file is there, but nobody heard of it. It can't be sent twice, and doesn't have to be.
    [arrived] = begin(("a.pdf", PDF))
    assert (arrived["id"], arrived["upload"], arrived["error"]) == (first["id"], None, None)
    assert complete(first["id"]).json()["status"] == "processing"
    assert begin(("a.pdf", PDF))[0]["duplicate_of"] == first["id"]


def test_only_the_very_same_upload_is_gone_on_with(db: Connection) -> None:
    [first] = begin(("a.pdf", PDF))
    others = [
        begin(("b.pdf", PDF))[0],
        begin(("a.pdf", PDF + b" "))[0],
        begin(("a.pdf", PDF), person="ben")[0],
    ]
    assert len({first["id"], *(one["id"] for one in others)}) == 4


def test_the_same_upload_begun_twice_at_once_is_one(db: Connection) -> None:
    with ThreadPoolExecutor(4) as pool:
        begun = [*pool.map(lambda _: begin(("a.pdf", PDF))[0]["id"], range(8))]
    assert len(set(begun)) == 1


def test_an_unknown_document_is_not_found(db: Connection) -> None:
    assert complete(str(uuid4())).status_code == 404
