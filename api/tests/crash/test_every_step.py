"""Stop the worker at every point of every step. The file must end as if nothing had happened."""

from collections.abc import Callable
from dataclasses import dataclass

import pytest

from app import worker
from app.db import Connection
from app.extraction import steps as extraction
from app.files import steps as files
from app.jobs import queue
from app.mcp import server as agents
from tests.crash.conftest import Whole
from tests.crash.look import Seen, counted, look, tables, tries
from tests.crash.stage import OCR, Point, Stage, Stop, abandon, add_file
from tests.test_corrections import decide, invoices
from tests.test_database import count
from tests.test_deletion import an_agent, suggested
from tests.test_reprocess import again


@dataclass(frozen=True)
class Case:
    # The file in stage.py that needs this step.
    file: str
    # Whether the step sends paid requests, so that it can also stop between a reply and its save.
    pays: bool = False


# A new step needs a line here, and a page or file in stage.py that makes it run.
CASES = {
    files.OPEN: Case("pages"),
    files.READ: Case("pages", pays=True),
    files.SCAN: Case("pages", pays=True),
    files.EXTRACT: Case("pages", pays=True),
    files.SHEETS: Case("sheet", pays=True),
    files.CHECK: Case("pages"),
    extraction.REREAD: Case("pages", pays=True),
    extraction.CHECK_AGAIN: Case("pages"),
    extraction.REREAD_HARD: Case("pages", pays=True),
    files.BUILD: Case("pages"),
    queue.EMBED: Case("pages", pays=True),
}
PAYING = [kind for kind, case in CASES.items() if case.pays]
STOPS = [
    (kind, point)
    for kind, case in CASES.items()
    for point in Point
    if case.pays or point != Point.REPLY
]


def test_every_step_has_its_stopping_points(uninterrupted: Callable[[str], Whole]) -> None:
    assert CASES.keys() == worker.STEPS.keys(), "Add the new step to CASES"
    # The table can't be wrong about what the steps do.
    whole = {file: uninterrupted(file) for file in ("pages", "sheet")}
    assert set().union(*(one.askers for one in whole.values())) == set(PAYING)
    for kind, case in CASES.items():
        assert kind in {done for done, _ in whole[case.file].tries}, kind


def test_the_uninterrupted_run_is_a_good_one(uninterrupted: Callable[[str], Whole]) -> None:
    """Otherwise all runs could be broken in the same way."""
    seen = uninterrupted("pages").seen
    assert (seen["GET"]["status"], seen["GET"]["error"]) == ("done", None)
    assert [one["pages"] for one in seen["GET/results"]["invoices"]] == [[1], [2], [3], [4]]
    assert {row["outcome"] for row in seen["page_outcomes"]} <= {"used", "flagged"}
    totals = [one["total"]["printed"] for one in seen["GET/results"]["invoices"]]
    assert totals[1:] == ["26.00", "840.00", "$5,000.00"]
    sheet = uninterrupted("sheet").seen
    assert (sheet["GET"]["status"], sheet["GET"]["error"]) == ("done", None)
    assert [one["total"]["value"] for one in sheet["GET/results"]["invoices"]] == ["12.50", "8.00"]
    # The last two pages have only numbers on them.
    assert seen["vectors"] == ["its own"] * 2 + ["nothing to go by"] * 2
    assert sheet["vectors"] == ["its own"] * 2


@pytest.mark.parametrize(("kind", "point"), STOPS)
def test_a_stop_changes_nothing(
    db: Connection,
    stage: Stage,
    uninterrupted: Callable[[str], Whole],
    kind: str,
    point: Point,
) -> None:
    file = CASES[kind].file
    whole = uninterrupted(file)
    document = add_file(db, file)
    stopped = stage.stop_at(kind, point)

    stage.run_to_the_end(db)

    assert stopped
    if point != Point.REPLY:
        assert stopped == {page for done, page in whole.tries if done == kind}
    assert look(db, document) == whole.seen

    # Only a reply that was lost is paid for again, once for each stop.
    repeated = len(stopped) if point == Point.REPLY else 0
    assert stage.paid.total() == whole.paid.total() + repeated
    used = counted(db)
    # What was paid twice is in our own counts, so the limits still hold.
    services = {name if name != "document_ai" else OCR: used[name] for name in used}
    pages = services.pop("pages:ana", 0)
    assert services == stage.paid
    # A page is counted for its person at the start of the first try. A stop before that saves
    # them one page of the day's limit.
    free = len(stopped) if (kind, point) == (files.READ, Point.CLAIMED) else 0
    assert pages == whole.counted.get("pages:ana", 0) - free

    # A stop uses up one try of its own task, and none of another's.
    for task, used_up in tries(db).items():
        most = 1 if task[0] == kind and task[1] in stopped else 0
        assert 0 <= used_up - whole.tries[task] <= most, task


@pytest.mark.parametrize("kind", CASES)
def test_a_save_is_all_or_nothing(db: Connection, stage: Stage, kind: str) -> None:
    """Most saves could be repeated without harm, so the end alone wouldn't show half of one."""
    add_file(db, CASES[kind].file)
    before: list[Seen] = []

    def happens(point: Point, job: queue.Job) -> None:
        if (job.kind, point) == (kind, Point.WORKED):
            before.append(tables(db))
        elif (job.kind, point) == (kind, Point.SAVING):
            raise Stop

    stage.happens = happens
    with pytest.raises(Stop):
        stage.run()

    assert [tables(db)] == before


# --- A correction in the middle ------------------------------------------------------------------

# How the file ends when a correction is made during each step, and nothing stops.
_corrected: dict[str, object] = {}


@pytest.mark.parametrize("point", [Point.WORKED, Point.SAVED])
@pytest.mark.parametrize("kind", [*queue.IN_TURN, files.SHEETS, queue.EMBED])
def test_a_correction_during_a_step_is_kept(
    db: Connection, stage: Stage, monkeypatch: pytest.MonkeyPatch, kind: str, point: Point
) -> None:
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    if kind not in _corrected:
        _corrected[kind] = _correct_during(db, stage, kind, None)

    seen = _correct_during(db, stage, kind, point)

    assert seen == _corrected[kind]


def _correct_during(db: Connection, stage: Stage, kind: str, stop: Point | None) -> object:
    """A person changes a value after the step has read everything and before it saves."""
    # Vectors are saved one by one, right after each reply.
    moment = Point.REPLY if kind == queue.EMBED else Point.WORKED
    document = add_file(db, CASES[kind].file)
    if kind == files.SHEETS:
        # A spreadsheet has nothing to correct until it is read for a second time.
        stage.happens = lambda point, job: None
        stage.run()
        again(document, what="all")
    stopping = stage.stop_at(kind, stop) if stop else set()
    stops = stage.happens if stop else lambda point, job: None
    corrected: list[bool] = []

    def happens(point: Point, job: queue.Job) -> None:
        if (job.kind, point) == (kind, moment) and not corrected:
            decide(invoices(document)[0], "supplier", value="Somebody Else Ltd")
            corrected.append(True)
        stops(point, job)

    stage.happens = happens
    stage.run_to_the_end(db)

    assert corrected
    assert bool(stopping) == (stop is not None)
    first = invoices(document)[0]["supplier"]
    assert first["value"] == "Somebody Else Ltd"
    assert first["decision"]["by"] == "ana"
    rows = db.execute("SELECT placed, invoice_id IS NULL AS lost FROM corrections").fetchall()
    assert rows == [{"placed": True, "lost": False}]
    seen = look(db, document)
    assert seen["vectors"][0] == "its own"
    assert set(seen["vectors"]) <= {"its own", "nothing to go by"}
    return seen


# --- A suggestion in the middle ------------------------------------------------------------------


@pytest.mark.parametrize("point", [Point.WORKED, Point.SAVING, Point.SAVED])
def test_suggestions_go_in_the_same_moment_as_the_invoices_they_are_about(
    db: Connection, stage: Stage, monkeypatch: pytest.MonkeyPatch, point: Point
) -> None:
    """A stop never leaves one beside a value that was read later."""
    monkeypatch.setattr("app.documents.start_worker", lambda: None)
    document = add_file(db, "sheet")
    stage.run()
    who, before = an_agent(), invoices(document)
    for one in before:
        assert not agents.call(who, "suggest_correction", suggested(one)).is_error
    again(document, what="all")
    # Nothing new is taken in the meantime.
    refused = agents.call(who, "suggest_correction", suggested(before[0]) | {"value": "9"})
    assert refused.is_error and "being read" in str(refused.content)
    stage.stop_at(files.SHEETS, point)

    with pytest.raises(Stop):
        stage.run()

    left = 0 if point == Point.SAVED else len(before)
    assert count(db, "suggestions") == left
    assert [len(one["suggestions"]) for one in invoices(document)] == [bool(left)] * len(before)
    abandon(db)
    stage.run_to_the_end(db)
    assert count(db, "suggestions") == 0
