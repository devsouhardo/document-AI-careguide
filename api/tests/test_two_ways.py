"""The comparison of two ways to read a scan. The replies are saved, so no AI is asked."""

import json

import pytest
from evals.readings import compare


@pytest.mark.parametrize(
    ("differences", "share"),
    [((), 1), ((0, 0), 1), ((1,), 1), ((1, -1), 1), ((1, 1, 1), 0.25), ((3, 3, 3, 3, 3), 2 / 32)],
)
def test_a_difference_in_few_documents_can_be_chance(
    differences: tuple[int, ...], share: float
) -> None:
    assert compare.chance(differences) == share


def test_both_ways_read_the_same_pages() -> None:
    saved = json.loads(compare.SAVED.read_text())
    pages = compare.scans()

    assert len(pages) == saved["documents"]
    for way in (compare.ALONE, compare.WITH_TEXT):
        asked = [compare.asked(page, way) for page in pages]
        assert all(one.saved.exists() for one in asked)
        # Only one of the two may show the AI what OCR read.
        parts = [one.request["contents"][0]["parts"] for one in asked if one.request]
        assert {len(some) for some in parts} == {1 if way == compare.ALONE else 2}
