"""How known invoices are grouped when they share a file. No AI is asked."""

import json
from dataclasses import asdict
from pathlib import Path

from evals.grouping import measure
from evals.grouping.pieces import FILE, draw


def test_mixed_files_are_grouped_as_well_as_before() -> None:
    counts, silent = measure.measure()

    assert not silent, "A wrong grouping has no flag"
    assert sum(one.pages_lost for one in counts.values()) == 0
    before = json.loads(measure.SAVED.read_text())
    assert {kind: asdict(one) for kind, one in counts.items()} == before, (
        "If grouping got better, save it with `make grouping SAVE=1`"
    )


def test_the_pages_are_still_the_ones_that_were_read(tmp_path: Path) -> None:
    draw(tmp_path / "again.pdf")
    assert (tmp_path / "again.pdf").read_bytes() == FILE.read_bytes(), (
        "Read the new pages with `doppler run -- make grouping ASK=1 SAVE=1`"
    )
