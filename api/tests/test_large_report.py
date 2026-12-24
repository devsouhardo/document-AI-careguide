"""The published numbers of the run with 1,000 pages are those that were saved."""

import json

from evals.large import measure


def test_the_report_shows_the_saved_run() -> None:
    assert measure.REPORT.read_text() == measure.written(json.loads(measure.SAVED.read_text()))
