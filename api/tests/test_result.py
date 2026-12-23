import json
from copy import deepcopy
from decimal import Decimal
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schema.result import Amount, CalendarDate, DocumentResult, EmptyValue, PrintedValue
from app.settings import ROOT

AMOUNT: TypeAdapter[Any] = TypeAdapter(Amount)

PASS = {"name": "position", "result": "pass", "confirms": True, "detail": None}
FAIL = {"name": "sum", "result": "fail", "confirms": True, "detail": "Adds up to 940.00"}
NOT_CHECKED = {"name": "label", "result": "not_checked", "confirms": True, "detail": "No label"}
FORMAT_PASS = {"name": "format", "result": "pass", "confirms": False, "detail": None}

PLACE = {
    "kind": "page",
    "page": 1,
    "box": {"left": 0.1, "top": 0.1, "right": 0.2, "bottom": 0.2},
}
PRINTED = {
    "kind": "printed",
    "printed": "0.00",
    "value": "0.00",
    "label": "Tax",
    "place": PLACE,
    "checks": [PASS],
}
EMPTY: dict[str, Any] = {
    "kind": "empty",
    "reason": "not_printed",
    "printed": None,
    "label": None,
    "place": None,
    "checks": [],
}
CALCULATED = {"kind": "calculated", "value": "940.00", "reason": "not_printed"}


def without(data: dict[str, Any], key: str) -> dict[str, Any]:
    return {name: item for name, item in data.items() if name != key}


@pytest.fixture
def example() -> dict[str, Any]:
    page = (ROOT / "docs" / "result-format.md").read_text()
    data: dict[str, Any] = json.loads(page.split("```json\n")[1].split("```")[0])
    return data


def test_documented_example_is_valid_and_survives_a_round_trip(example: dict[str, Any]) -> None:
    result = DocumentResult.model_validate(example)

    assert result.model_dump(mode="json") == example
    assert DocumentResult.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("version", [None, 0, 2, "1"])
def test_result_needs_a_known_schema_version(example: dict[str, Any], version: object) -> None:
    example["schema_version"] = version
    with pytest.raises(ValidationError):
        DocumentResult.model_validate(example)
    with pytest.raises(ValidationError):
        DocumentResult.model_validate(without(example, "schema_version"))


@pytest.mark.parametrize("path", [[], ["invoices", 0], ["invoices", 0, "tax"]])
def test_unknown_fields_are_rejected(example: dict[str, Any], path: list[Any]) -> None:
    target: Any = example
    for step in path:
        target = target[step]
    target["note"] = "surprise"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        DocumentResult.model_validate(example)


def test_every_field_must_be_present(example: dict[str, Any]) -> None:
    for field in example["invoices"][0].keys() - {"pages", "checks"}:
        broken = deepcopy(example)
        del broken["invoices"][0][field]
        with pytest.raises(ValidationError, match="Field required"):
            DocumentResult.model_validate(broken)


def test_results_saved_before_pages_and_invoice_checks_still_load(example: dict[str, Any]) -> None:
    for field in ("pages", "checks"):
        del example["invoices"][0][field]
    (invoice,) = DocumentResult.model_validate(example).invoices
    assert (invoice.pages, invoice.checks, invoice.extras) == ((), (), ())


def test_no_lines_needs_a_reason(example: dict[str, Any]) -> None:
    example["invoices"][0]["line_items"] = []
    with pytest.raises(ValidationError):
        DocumentResult.model_validate(example)

    example["invoices"][0]["line_items"] = EMPTY
    assert isinstance(DocumentResult.model_validate(example).invoices[0].line_items, EmptyValue)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(None, id="null"),
        pytest.param(without(EMPTY, "reason"), id="missing without a reason"),
        pytest.param(EMPTY | {"reason": "dunno"}, id="unknown reason"),
        pytest.param(EMPTY | {"value": "0"}, id="empty with a value"),
        pytest.param(EMPTY | {"reason": "unclear"}, id="unclear without its text"),
        pytest.param(EMPTY | {"printed": "5.00"}, id="not printed, yet has text"),
        pytest.param(PRINTED | {"value": None}, id="printed without a value"),
        pytest.param(PRINTED | {"printed": " "}, id="blank text"),
        pytest.param(without(PRINTED, "place"), id="value without evidence"),
        pytest.param(PRINTED | {"place": None}, id="value with null evidence"),
        pytest.param(PRINTED | {"place": PLACE | {"page": 0}}, id="page zero"),
        pytest.param(CALCULATED | {"place": PLACE}, id="calculated with evidence"),
        pytest.param(CALCULATED | {"checks": [PASS]}, id="calculated with checks"),
        pytest.param(PRINTED | {"checks": [FAIL | {"detail": None}]}, id="unexplained failure"),
        pytest.param(
            PRINTED | {"checks": [NOT_CHECKED | {"detail": None}]}, id="unexplained not_checked"
        ),
    ],
)
def test_invalid_values_are_rejected(data: object) -> None:
    with pytest.raises(ValidationError):
        AMOUNT.validate_python(data)
    with pytest.raises(ValidationError):
        AMOUNT.validate_json(json.dumps(data))


def test_missing_tax_is_not_zero() -> None:
    missing = AMOUNT.validate_python(EMPTY)
    zero = AMOUNT.validate_python(PRINTED)

    assert missing != zero
    assert "value" not in missing.model_dump()
    assert zero.value == Decimal("0.00")


@pytest.mark.parametrize("value", [1250.1, 1250, True, "1,250.00", "1e3", "NaN", " 1", ""])
def test_money_must_be_an_exact_decimal_string(value: object) -> None:
    with pytest.raises(ValidationError):
        AMOUNT.validate_python(PRINTED | {"value": value})
    with pytest.raises(ValidationError):
        AMOUNT.validate_json(json.dumps(PRINTED | {"value": value}))


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (Decimal("0.10"), "0.10"),
        (Decimal("1E+3"), "1000"),
        (Decimal("-12345678901234567890.123"), "-12345678901234567890.123"),
    ],
)
def test_money_keeps_every_digit(value: Decimal, text: str) -> None:
    dumped = AMOUNT.validate_python(PRINTED | {"value": value}).model_dump(mode="json")

    assert dumped["value"] == text
    assert AMOUNT.validate_python(dumped).value == value


@pytest.mark.parametrize("value", [0, "1700000000", "03/04/2026", "2026-02-30"])
def test_dates_are_never_guessed(value: object) -> None:
    with pytest.raises(ValidationError):
        PrintedValue[CalendarDate].model_validate(PRINTED | {"value": value})


@pytest.mark.parametrize(
    ("checks", "status"),
    [
        ([], "needs_review"),
        ([NOT_CHECKED], "needs_review"),
        ([NOT_CHECKED, NOT_CHECKED], "needs_review"),
        ([FORMAT_PASS], "needs_review"),
        ([FORMAT_PASS, NOT_CHECKED], "needs_review"),
        ([PASS, FAIL], "needs_review"),
        ([PASS], "confirmed"),
        ([PASS, NOT_CHECKED], "confirmed"),
    ],
)
@pytest.mark.parametrize("base", [PRINTED, EMPTY], ids=["printed", "empty"])
def test_status_comes_from_the_checks(
    base: dict[str, Any], checks: list[dict[str, Any]], status: str
) -> None:
    assert AMOUNT.validate_python(base | {"checks": checks}).status == status


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(CALCULATED, id="calculated"),
        pytest.param(PRINTED | {"place": PLACE | {"box": None}}, id="not found on the page"),
        pytest.param(EMPTY | {"reason": "unreadable", "checks": [PASS]}, id="unreadable"),
        pytest.param(EMPTY | {"reason": "not_read", "checks": [PASS]}, id="not read"),
    ],
)
def test_some_values_always_need_review(data: dict[str, Any]) -> None:
    assert AMOUNT.validate_python(data).status == "needs_review"


def test_a_false_status_is_rejected() -> None:
    with pytest.raises(ValidationError, match="status must be needs_review"):
        AMOUNT.validate_python(PRINTED | {"checks": [NOT_CHECKED], "status": "confirmed"})


def test_replacing_the_checks_updates_the_status() -> None:
    value = AMOUNT.validate_python(PRINTED)

    assert value.status == "confirmed"
    assert value.model_copy(update={"checks": ()}).status == "needs_review"


def test_a_spreadsheet_value_points_to_its_cell() -> None:
    cell = {"kind": "cell", "sheet": "March", "cell": "C7"}

    assert AMOUNT.validate_python(PRINTED | {"place": cell}).status == "confirmed"
    with pytest.raises(ValidationError):
        AMOUNT.validate_python(PRINTED | {"place": cell | {"cell": "7C"}})
