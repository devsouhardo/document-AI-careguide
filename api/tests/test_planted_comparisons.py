"""No difference between two files may be taken for a match. No AI is asked."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from evals.comparisons import measure
from evals.comparisons.cases import (
    PDF,
    WRITTEN,
    Case,
    Planted,
    Shape,
    bills,
    books,
    cases,
    write,
)
from evals.comparisons.measure import SAVED, Compare, problems, score
from evals.score import HEADER, LINE, Label, read

from app.comparisons import compare
from app.comparisons.model import Compared
from app.files.sheets import XLSX
from app.schema.result import DocumentResult
from tests.test_comparisons import FIXTURES, approve, asked, reads
from tests.test_documents import known

__all__ = ["reads"]
HOW = (
    "If this is meant to be, look at `make comparisons`, then save it with "
    "`make comparisons SAVE=1`"
)


def test_no_planted_difference_is_taken_for_a_match() -> None:
    """One test, because measuring takes a while and test workers can't share it."""
    report = measure.measure()
    assert not report.missed
    assert not report.made_up.total()
    assert not problems(report, json.loads(SAVED.read_text())), HOW
    assert report.planted.total() > 5000


# --- The scorer itself ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def few() -> list[Case]:
    """One case of every kind."""
    every = cases("sample", books()["sample"])
    return list(
        {(case.kind, *(one.field for one in case.planted)): case for case in every}.values()
    )


def quick(few: list[Case], compare: Compare = compare) -> measure.Report:
    return measure.count(few, compare, {"every value confirmed": 0.0}, {"a PDF": PDF})


@pytest.fixture(scope="module")
def right(few: list[Case]) -> measure.Report:
    return quick(few)


def test_what_is_written_can_be_read_back() -> None:
    """Otherwise a mistake here would look like one of the comparison."""
    for invoices in books().values():
        for writes in WRITTEN:
            for bill, found in zip(invoices, write(invoices, writes=writes).invoices, strict=True):
                lines = found.line_items if isinstance(found.line_items, tuple) else ()
                pairs = [(bill.values[name], getattr(found, name)) for name in HEADER]
                for line, item in zip(bill.lines, lines, strict=True):
                    pairs += [(line.values[name], getattr(item, name)) for name in LINE]
                for value, seen in pairs:
                    assert seen.status == "confirmed"
                    if WRITTEN[writes].loud and isinstance(value, str):
                        assert read(seen)
                    else:
                        assert read(seen) == value


def changed(answer: Compared, change: Callable[[Any], Any]) -> Compared:
    some = (change(one) for one in answer.invoices)
    return answer.model_copy(update={"invoices": tuple(one for one in some if one)})


def all_matched(one: Any) -> Any:
    empty = dict.fromkeys(("differences", "doubts", "reasons", "lines"), ())
    return one.model_copy(update={"status": "matched"} | empty)


def called_matched(one: Any) -> Any:
    """What differs is still listed, but nobody opens an invoice that is matched."""
    return one.model_copy(update={"status": "matched"}) if one.status == "different" else one


def without_lines(one: Any) -> Any:
    left = one.differences or one.doubts or one.reasons
    status = one.status if left or one.status.startswith("missing") else "matched"
    return one.model_copy(update={"status": status, "lines": ()})


def without_missing(one: Any) -> Any:
    return None if one.status.startswith("missing") else one


def without_the_first_difference(one: Any) -> Any:
    return one.model_copy(update={"differences": one.differences[1:]})


def not_compared(one: Any) -> Any:
    """A PDF has every field, so this is no excuse."""
    names = tuple(finding.field for finding in one.differences)
    return one.model_copy(update={"differences": (), "not_compared": names})


def only_certain(one: Any) -> Any:
    return one if one.status != "unsure" else all_matched(one)


@pytest.mark.parametrize(
    "broken",
    [
        all_matched,
        called_matched,
        without_lines,
        without_missing,
        without_the_first_difference,
        not_compared,
        only_certain,
    ],
)
def test_the_scorer_notices_what_is_hidden(
    few: list[Case], right: measure.Report, broken: Any
) -> None:
    wrong = quick(few, lambda *both: changed(compare(*both), broken))
    assert not right.missed
    assert wrong.missed
    assert problems(wrong, measure.as_json(right))


def always_different(one: Any) -> Any:
    return one.model_copy(update={"status": "different"}) if one.status == "matched" else one


def always_unsure(one: Any) -> Any:
    return one.model_copy(update={"status": "unsure"})


@pytest.mark.parametrize("broken", [always_different, always_unsure])
def test_the_scorer_notices_what_is_made_up(
    few: list[Case], right: measure.Report, broken: Any
) -> None:
    wrong = quick(few, lambda *both: changed(compare(*both), broken))
    assert len(wrong.false) > len(right.false)
    assert problems(wrong, measure.as_json(right))


def test_the_scorer_notices_a_match_that_nobody_confirmed(few: list[Case]) -> None:
    def trusting(left: DocumentResult, right: DocumentResult) -> Compared:
        return changed(compare(left, right), only_certain)

    equal = [case for case in few if not case.planted]
    some = {"some values not confirmed": 0.04}
    assert not [one for one in measure.count(equal, rounds=some).false if "false" in one]
    assert [one for one in measure.count(equal, trusting, some).false if "false" in one]


def test_the_scorer_notices_a_comparison_that_is_broken_inside(
    few: list[Case], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.comparisons import compare as function

    inside = function.__globals__
    was = inside["_differ"]

    def careless(name: str, one: Any, other: Any) -> bool:
        both = read(one), read(other)
        if all(isinstance(value, Decimal) for value in both):
            return abs(both[0] - both[1]) > Decimal("0.01")  # type: ignore[operator]
        return bool(was(name, one, other))

    monkeypatch.setitem(inside, "_differ", careless)
    assert {one.split(", ")[3].split(":")[0] for one in quick(few).missed} >= {"one cent"}


def test_the_scorer_notices_the_wrong_partner() -> None:
    """Everything is in the answer and looks certain, but the first two are mixed up."""
    [case] = [one for one in cases("sample", books()["sample"]) if one.kind == "nothing changed"]

    def mixed_up(left: DocumentResult, right: DocumentResult) -> Compared:
        answer = compare(left, right)
        first, second, *rest = answer.invoices
        both = (
            first.model_copy(update={"right": second.right}),
            second.model_copy(update={"right": first.right}),
        )
        return answer.model_copy(update={"invoices": (*both, *rest)})

    assert measure.run(case).untouched == ["matched"] * 4
    assert measure.run(case, compare=mixed_up).untouched == ["false", "false"] + ["matched"] * 2


# --- From the files ------------------------------------------------------------------------------


def test_the_planted_difference_from_file_to_score(reads: Callable[..., UUID]) -> None:
    """The real files, read by the real steps, and held against their known answers."""
    left, right = (bills(Label.from_result(known(name))) for name in ("sample.pdf", "sample.xlsx"))
    for one, other in zip(left, right, strict=False):
        other.origin = one
        for line, copy in zip(one.lines, other.lines, strict=True):
            copy.origin = line
    planted = (
        Planted("swapped digits", "total", left[2], right[2]),
        Planted("missing invoice", "invoice", left[3], None),
    )
    case = Case("from the files", "sample", left, right, planted)
    pdf = reads((FIXTURES / "sample.pdf").read_bytes())
    sheet = reads((FIXTURES / "sample.xlsx").read_bytes(), XLSX)

    def scored() -> measure.Scored:
        answer = asked(pdf, sheet)
        some = json.dumps({name: answer[name] for name in ("counts", "invoices")})
        return score(case, Shape(is_sheet=True), Compared.model_validate_json(some))

    # Nobody has reviewed them yet, so the differences are questions, and nothing is lost.
    assert scored() == measure.Scored(["unsure", "unsure"], ["matched", "matched"], [])
    approve(pdf)
    approve(sheet)
    assert scored() == measure.Scored(["certain", "certain"], ["matched", "matched"], [])
