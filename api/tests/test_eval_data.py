"""Checks on the labelled files. They need no AI and never look at a result."""

import re
from collections import Counter
from dataclasses import replace

import pytest
from evals.files import DATA, LabelledFile, every_file, files, lock, shared

EVERY = every_file()


def test_the_sets_have_the_agreed_sizes() -> None:
    assert Counter(one.set for one in EVERY) == {"tuning": 20, "unseen": 30}
    assert len({one.file for one in EVERY}) == len(EVERY)


def test_at_least_half_of_the_unseen_set_is_real() -> None:
    unseen = files("unseen")
    assert sum(one.real == "yes" for one in unseen) * 2 >= len(unseen)


def test_the_unseen_set_has_every_kind_of_file() -> None:
    unseen = files("unseen")
    assert {one.kind for one in unseen} == {"digital", "scan", "photo", "spreadsheet"}
    assert any(len(one.label().invoices) > 1 for one in unseen)


def test_the_sets_share_no_layout_and_no_file() -> None:
    assert shared(EVERY) == set()


def test_sharing_is_noticed() -> None:
    tuning, unseen = files("tuning")[0], files("unseen")[0]
    same_layout = replace(unseen, layout=tuning.layout)
    same_file = replace(tuning, set="unseen", layout="another")

    assert shared([tuning, same_layout]) == {f"layout {tuning.layout}"}
    assert len(shared([tuning, same_file])) == 1


@pytest.mark.parametrize("one", EVERY, ids=lambda one: one.file)
def test_every_file_has_a_valid_label(one: LabelledFile) -> None:
    assert one.path.stat().st_size > 0
    assert one.label().invoices


def test_every_file_is_listed_with_a_source_and_licence() -> None:
    listed = {one.path for one in EVERY} | {one.label_path for one in EVERY}
    stored = {path for name in ("tuning", "unseen") for path in (DATA / name).iterdir()}
    assert stored <= listed

    rows = re.findall(r"^\| `([\w-]+)` \| .+ \| (.+) \|$", (DATA / "SOURCES.md").read_text(), re.M)
    licences = dict(rows)
    for one in EVERY:
        assert licences.get(one.source), one.file
        assert one.original or one.source == "careguide", one.file


def test_the_unseen_set_has_not_changed() -> None:
    assert (DATA / "unseen.lock").read_text() == lock()
