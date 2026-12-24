"""The published numbers are those of the saved run, and that run keeps no unseen value."""

import json

import pytest
from evals.final import report
from evals.run import RUNS as SAVED

RUNS = sorted(SAVED.glob("final-*.json"))


@pytest.mark.skipif(not RUNS, reason="There is no saved run yet")
def test_the_report_shows_the_last_saved_run() -> None:
    assert report.REPORT.read_text() == report.render(report.newest())


def test_no_value_of_an_unseen_file_is_saved() -> None:
    for path in RUNS:
        for file in json.loads(path.read_text())["files"]:
            assert not any({"label", "found"} & one.keys() for one in file["scores"])


def test_a_kept_promise_has_to_be_counted() -> None:
    def file(kind: str, lost: int = 0, **score: object) -> dict[str, object]:
        one = {"field": "total", "outcome": "right", "flagged": False} | score
        return {"set": kind, "scores": [one], "corrections": {"lost": lost}}

    kept = report.promises({"files": [file("unseen"), file("trap")]})
    assert "Not kept" not in kept
    broken = [
        file("unseen", outcome="invented", flagged=True),
        file("trap", outcome="missed"),
        file("unseen", lost=1),
    ]
    assert report.promises({"files": broken}).count("**Not kept**") == 3
