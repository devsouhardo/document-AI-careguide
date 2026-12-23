"""The scorer is judged here, so that a surprising number can be blamed on the system."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from evals.score import (
    HEADER,
    Label,
    Score,
    Summary,
    outcome,
    score,
    share,
    shows,
    summarize,
)
from pydantic import ValidationError

from app.schema.result import DocumentResult
from app.settings import ROOT

BOX = {"left": 0.1, "top": 0.1, "right": 0.2, "bottom": 0.2}
PLACE = {"kind": "page", "page": 1, "box": BOX}
OK = [{"name": "position", "result": "pass", "confirms": True, "detail": None}]

TRUTH: dict[str, Any] = {
    "invoice_number": "INV-7",
    "invoice_date": "2026-03-14",
    "supplier": "Acme Inc",
    "customer": "Example Clinic",
    "currency": "USD",
    "subtotal": "90.00",
    "tax": None,
    "total": "90.00",
    "line_items": [
        {"description": "Paper", "quantity": "2", "unit_price": "20.00", "amount": "40.00"},
        {"description": "Ink", "quantity": "1", "unit_price": "50.00", "amount": "50.00"},
    ],
}


def printed(value: str, sure: bool = True, text: str | None = None) -> dict[str, Any]:
    checks = OK if sure else []
    return {
        "kind": "printed",
        "printed": text or value,
        "value": value,
        "label": None,
        "place": PLACE,
        "checks": checks,
    }


def empty(sure: bool = True, reason: str = "not_printed", **more: Any) -> dict[str, Any]:
    base = {"kind": "empty", "reason": reason, "printed": None, "label": None, "place": None}
    return base | {"checks": OK if sure else []} | more


def found(truth: dict[str, Any], *, sure: bool = True, **changes: Any) -> dict[str, Any]:
    """A perfect reading of an invoice, with some fields replaced."""

    def value(item: str | None) -> dict[str, Any]:
        return empty(sure) if item is None else printed(item, sure)

    invoice: dict[str, Any] = {name: value(truth[name]) for name in HEADER}
    invoice["line_items"] = [
        {name: value(item) for name, item in line.items()} for line in truth["line_items"]
    ]
    return invoice | changes


def result(*invoices: dict[str, Any]) -> DocumentResult:
    return DocumentResult.model_validate({"schema_version": 1, "invoices": invoices})


def label(*invoices: dict[str, Any], **options: Any) -> Label:
    return Label.model_validate({"invoices": invoices} | options)


def mistakes(scores: list[Score]) -> list[tuple[str, str]]:
    return [(one.field, one.outcome) for one in scores if one.outcome != "right"]


def numbers(scores: list[Score]) -> Summary:
    return summarize({"a": scores})


def test_a_perfect_reading_is_all_right() -> None:
    scores = score(label(TRUTH), result(found(TRUTH)))

    assert len(scores) == 8 + 2 * 4
    assert mistakes(scores) == []


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("total", printed("91.00"), "wrong"),
        ("total", empty(), "missed"),
        ("total", {"kind": "calculated", "value": "90.00", "reason": "not_printed"}, "missed"),
        ("tax", printed("0.00"), "invented"),
        ("invoice_date", printed("2026-03-15"), "wrong"),
    ],
)
def test_each_kind_of_mistake(field: str, value: dict[str, Any], expected: str) -> None:
    scores = score(label(TRUTH), result(found(TRUTH) | {field: value}))

    assert mistakes(scores) == [(field, expected)]


@pytest.mark.parametrize(
    ("field", "a", "b"),
    [
        ("total", Decimal("1250.00"), Decimal("1250")),
        ("supplier", "ACME, Inc.", "Acme Inc"),
        ("supplier", "Müller  GmbH", "Mu\u0308ller GmbH"),
        ("customer", "Smith & Sons", "smith   sons"),
        ("invoice_number", "INV\u20131042", "inv-1042"),
        ("invoice_number", "INV 1042", "INV1042"),
        ("description", "A4 paper (white)", "A4 PAPER, WHITE"),
    ],
)
def test_equal_values_written_differently_are_right(field: str, a: Any, b: Any) -> None:
    assert outcome(field, a, b) == outcome(field, b, a) == "right"


@pytest.mark.parametrize(
    ("field", "a", "b"),
    [
        ("total", Decimal("1250.00"), Decimal("1250.01")),
        ("total", Decimal("5"), Decimal("-5")),
        ("supplier", "Acme Inc", "Acme"),
        ("invoice_number", "INV-1042", "INV1042"),
        ("invoice_number", "0042", "42"),
        ("invoice_date", date(2026, 3, 4), date(2026, 4, 3)),
    ],
)
def test_different_values_are_wrong(field: str, a: Any, b: Any) -> None:
    assert outcome(field, a, b) == outcome(field, b, a) == "wrong"


def test_an_empty_value_on_both_sides_is_right() -> None:
    assert outcome("tax", None, None) == "right"
    assert outcome("tax", None, Decimal(0)) == "invented"


def test_a_silent_error_is_a_mistake_without_a_flag() -> None:
    changes: dict[str, Any] = {"total": printed("1.00"), "subtotal": printed("2.00", sure=False)}
    summary = numbers(score(label(TRUTH), result(found(TRUTH, **changes))))

    assert (summary.silent.part, summary.silent.whole) == (1, 15)
    assert (summary.review.part, summary.review.whole) == (1, 16)
    assert summary.outcomes["wrong"].part == 2


def test_flagging_everything_has_no_silent_errors_and_full_review() -> None:
    changes: dict[str, Any] = {
        "total": printed("1.00", sure=False),
        "tax": printed("0", sure=False),
    }
    summary = numbers(score(label(TRUTH), result(found(TRUTH, sure=False, **changes))))

    assert summary.silent.part == 0
    assert summary.review.part == summary.review.whole == 16
    assert "100.0% (16 of 16" in str(summary)
    assert "none to count" in str(summary)


OTHER = TRUTH | {"invoice_number": "INV-8", "total": "12.00", "line_items": None}


def test_a_missed_invoice_counts_against_all_its_fields() -> None:
    scores = score(label(TRUTH, OTHER), result(found(TRUTH)))
    missed = [one for one in scores if one.outcome == "missed"]

    # All eight but tax, which it doesn't have.
    assert [one.field for one in missed] == [name for name in HEADER if name != "tax"]
    assert all(one.silent for one in missed)
    assert {one.cause for one in missed} == {"grouping"}


def test_an_extra_invoice_counts_against_all_its_fields() -> None:
    extra = found(TRUTH | {"invoice_number": "X", "total": "5.00", "supplier": "Y"}, sure=False)
    scores = score(label(TRUTH), result(found(TRUTH), extra))
    invented = [one for one in scores if one.outcome == "invented"]

    assert len(invented) == 7 + 2 * 4
    assert all(one.flagged for one in invented)


def test_finding_nothing_misses_everything() -> None:
    scores = score(label(TRUTH), result())

    assert {one.outcome for one in scores} == {"missed"}
    assert len(scores) == 7 + 2 * 4


def test_a_file_without_invoices_found_empty_has_nothing_to_count() -> None:
    assert score(label(), result()) == []
    assert str(numbers([]).silent) == "none to count"


def test_invoices_match_by_content_not_order() -> None:
    second = OTHER | {"line_items": TRUTH["line_items"][:1]}

    assert mistakes(score(label(TRUTH, second), result(found(second), found(TRUTH)))) == []


def test_a_single_badly_read_invoice_is_wrong_not_missing() -> None:
    bad: dict[str, Any] = {
        name: printed("X") for name in ("invoice_number", "supplier", "customer")
    }
    bad |= {"total": printed("1"), "subtotal": printed("2"), "invoice_date": printed("2020-01-01")}
    scores = score(label(TRUTH), result(found(TRUTH, **bad)))

    assert {how for _, how in mistakes(scores)} == {"wrong"}


def test_lines_match_by_content_not_order() -> None:
    swapped = found(TRUTH)
    swapped["line_items"].reverse()

    assert mistakes(score(label(TRUTH), result(swapped))) == []


def test_a_dropped_line_does_not_spoil_the_ones_after_it() -> None:
    dropped = found(TRUTH)
    del dropped["line_items"][0]
    scores = score(label(TRUTH), result(dropped))

    assert mistakes(scores) == [
        (f"line_items.{name}", "missed")
        for name in ("description", "quantity", "unit_price", "amount")
    ]


def test_an_extra_line_is_invented() -> None:
    extra = found(TRUTH)
    line = {"description": "Total", "quantity": None, "unit_price": None, "amount": "90.00"}
    extra["line_items"] += found(TRUTH | {"line_items": [line]})["line_items"]

    assert mistakes(score(label(TRUTH), result(extra))) == [
        ("line_items.description", "invented"),
        ("line_items.amount", "invented"),
    ]


def test_a_misread_line_is_wrong_in_one_place() -> None:
    misread = found(TRUTH)
    misread["line_items"][1]["amount"] = printed("60.00")

    assert mistakes(score(label(TRUTH), result(misread))) == [("line_items.amount", "wrong")]


def test_no_lines_on_either_side_is_right() -> None:
    bare = found(TRUTH | {"line_items": []}, line_items=empty())
    scores = score(label(TRUTH | {"line_items": None}), result(bare))

    assert mistakes(scores) == []
    assert scores[-1].field == "line_items"


def test_lines_the_system_said_it_could_not_read_are_flagged() -> None:
    bare = found(TRUTH | {"line_items": []}, line_items=empty(sure=False, reason="unreadable"))
    scores = score(label(TRUTH), result(bare))
    lines = [one for one in scores if one.field.startswith("line_items")]

    assert len(lines) == 8
    assert all(one.outcome == "missed" and one.flagged for one in lines)


def test_fields_nobody_labelled_are_not_scored() -> None:
    partial = TRUTH | {"invoice_date": None, "supplier": None}
    skip = ["invoice_date", "supplier", "line_items.quantity"]
    scores = score(label(partial, not_labelled=skip), result(found(TRUTH)))

    assert mistakes(scores) == []
    assert not {one.field for one in scores} & set(skip)
    with pytest.raises(ValidationError, match="no such fields"):
        label(TRUTH, not_labelled=["totl"])
    with pytest.raises(ValidationError, match="so it is labelled"):
        label(TRUTH, not_labelled=["total"])


PAGE = "Acme Inc INV-7 14 March 2026 Bill to Example Clinic USD Paper 2 20.00 40.00 Total 90.00"


@pytest.mark.parametrize(
    ("changes", "pages", "cause"),
    [
        ({"total": printed("91.00")}, {1: ("digital", PAGE)}, "reading"),
        ({"total": printed("91.00")}, {1: ("digital", "Acme")}, "file_text"),
        ({"total": printed("91.00")}, {1: ("ocr", "Total 9O.OO")}, "ocr"),
        ({"total": printed("91.00")}, None, "not_known"),
        ({"total": printed("9000", text="90.00")}, {1: ("digital", PAGE)}, "checks"),
        (
            {"invoice_date": empty(False, "unclear", printed="14/03/2026", place=PLACE)},
            {1: ("digital", PAGE)},
            "checks",
        ),
        ({"tax": printed("0.00")}, {1: ("digital", PAGE)}, "reading"),
    ],
)
def test_each_mistake_has_a_cause(changes: dict[str, Any], pages: Any, cause: str) -> None:
    scores = score(label(TRUTH), result(found(TRUTH, **changes)), pages)

    assert [one.cause for one in scores if one.outcome != "right"] == [cause]
    assert numbers(scores).causes == {cause: 1}


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("Total: 1,234.50", Decimal("1234.5"), True),
        ("Total: 1.234,50 EUR", Decimal("1234.50"), True),
        ("Paper 2 42.00 84.00", Decimal("42"), True),
        ("Total: 1,234.50", Decimal("234.50"), False),
        ("(15.00)", Decimal("-15"), True),
        ("March 4th, 2026", date(2026, 3, 4), True),
        ("04.03.2026", date(2026, 3, 4), True),
        ("4/3/26", date(2026, 3, 4), True),
        ("5 March 2026", date(2026, 3, 4), False),
        ("14 March 2026", date(2026, 3, 4), False),
        ("ACME,\nInc.", "Acme Inc", True),
        ("Acme", "Acme Inc", False),
    ],
)
def test_finding_a_value_in_text(text: str, value: Any, expected: bool) -> None:
    assert shows(text, value) is expected


def test_the_range_treats_a_document_as_one_unit() -> None:
    clustered = share([(10, 10)] + [(0, 10)] * 9)
    spread = share([(1, 10)] * 10)

    assert clustered.part == spread.part == 10
    assert spread.low == spread.high == 0.1
    assert clustered.low == 0
    assert clustered.high >= 0.3


def test_seeing_no_mistakes_is_not_proof_there_are_none() -> None:
    assert share([(0, 50)] * 20).high == pytest.approx(0.139, abs=0.001)
    assert share([(50, 50)] * 20).low == pytest.approx(0.861, abs=0.001)


def test_the_range_is_the_same_every_time() -> None:
    files = [(n % 3, 10) for n in range(12)]
    assert share(files) == share(files)


@pytest.mark.parametrize("name", ["sample.pdf", "sample.xlsx", "mixed-10.pdf", "mixed-15.pdf"])
def test_answers_score_full_marks_against_themselves(name: str) -> None:
    path = ROOT / "fixtures" / f"{name}.answers.json"
    answers = DocumentResult.model_validate_json(path.read_text())
    scores = score(Label.from_result(answers), answers)

    assert mistakes(scores) == []
    assert len(scores) > 40


def test_the_planted_difference_is_found() -> None:
    pdf, sheet = (
        DocumentResult.model_validate_json((ROOT / "fixtures" / f"{name}.answers.json").read_text())
        for name in ("sample.pdf", "sample.xlsx")
    )
    three = pdf.model_copy(update={"invoices": pdf.invoices[:3]})

    assert mistakes(score(Label.from_result(three), sheet)) == [("total", "wrong")]
