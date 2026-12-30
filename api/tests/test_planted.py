"""Every kind of mistake that the checks once noticed must still be noticed. No AI is asked."""

import json
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from evals.planted import plant
from evals.planted.plant import SAVED, Count, Document
from evals.score import Label

from app.checks import sums
from app.extraction.assemble import ReadPage, assemble
from tests.test_evidence import PAGE, RIGHT, ROWS, copied, printed, problem, read, swapped
from tests.test_sums import invoice

HOW = "If this is meant to be, look at `make planted`, then save it with `make planted SAVE=1`"


def test_no_kind_of_mistake_gets_through_again() -> None:
    """One test, because measuring takes a while and test workers can't share it."""
    before = json.loads(SAVED.read_text())
    report = plant.measure(plant.documents())

    worse = {}
    for kind, fields in before["kinds"].items():
        for field, (noticed, planted) in fields.items():
            now = report.kinds.get(kind, {}).get(field, Count())
            if now.planted == 0 or now.planted - now.noticed > planted - noticed:
                worse[f"{kind}, {field}"] = now
    assert not worse, f"{HOW}\n" + "\n".join(report.missed)

    alarms = {
        field: f"{now[0]} right values of {now[1]} are flagged, was {before['false_alarms'][field]}"
        for field, now in report.alarms.items()
        if now[0] > before["false_alarms"][field][0]
    }
    assert not alarms, HOW
    every = [count.planted for fields in report.kinds.values() for count in fields.values()]
    assert sum(every) > 1000


def test_a_change_that_changes_nothing_is_not_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The generator itself must not claim a mistake where there is none."""
    page = ReadPage(1, " ".join(w.text for w in printed()), printed(), copied(ROWS, None, RIGHT))
    right = assemble([page])
    document = Document("a.pdf", Label.from_result(right), (page,), frozenset())

    def nothing(document: Document, index: int) -> Iterator[plant.Mistake]:
        yield plant.Mistake("wrong digit", "total", document, page, 0, "the same")
        wrong = copied(ROWS, None, RIGHT | {"total": "1,400.00"})
        yield plant.Mistake("wrong digit", "total", document, replace(page, reply=wrong), 0, "")

    monkeypatch.setattr(plant, "mistakes", nothing)
    assert plant._measure(document, 0).kinds == {"wrong digit": {"total": Count(1, 1)}}


# --- What the planted mistakes led to -----------------------------------------------------------


def test_a_number_nobody_read_is_noticed_under_another_heading() -> None:
    page = swapped("Qty", "Amount")
    page = tuple(tuple((at, "Total" if at == 0.8 and text == "Amount" else text)
                 for at, text in row) for row in page)  # fmt: skip
    found = read(page, rows=(("Copy paper", None, "42.00", "840.00"), ROWS[1]))

    assert isinstance(found.line_items, tuple)
    assert problem(found.line_items[0].quantity, "label_absent") == "The line also shows 20"


def test_a_cent_too_much_is_wrong_when_nothing_was_rounded() -> None:
    exact = sums.check(invoice([(2, "1.50", "3.00"), (1, "4.00", "4.00")], subtotal="7.01"))
    rounded = sums.check(invoice([(3, "1.333", "4.00"), (1, "4.00", "4.00")], subtotal="8.01"))

    assert problem(exact.subtotal, "lines_add_up")
    assert problem(rounded.subtotal, "lines_add_up") is None


def test_a_made_up_number_does_not_say_how_numbers_are_written() -> None:
    page = swapped("1,250.00", "1.250")
    rows: Any = ()
    alone = {**dict.fromkeys(RIGHT), "total": "1.250"}
    assert read(page, rows=rows, **alone).total.kind == "empty"

    # `99,50` isn't printed. It would make `1.250` twelve hundred and fifty.
    found = read(page, rows=rows, **alone | {"subtotal": "99,50"})
    assert getattr(found.total, "value", None) != Decimal(1250)


def test_two_invoices_on_a_page_cannot_share_a_date() -> None:
    first, second = (copied(ROWS, None, RIGHT).invoices[0] for _ in range(2))
    both = copied(ROWS, None, RIGHT).model_copy(update={"invoices": (first, second)})
    words = printed(PAGE)

    found = assemble([ReadPage(1, " ".join(word.text for word in words), words, both)])

    for one in found.invoices:
        assert problem(one.invoice_date, "position")


@pytest.mark.parametrize("field", ["invoice_number", "invoice_date"])
@pytest.mark.parametrize(("sure", "status"), [(0.94, "needs_review"), (0.99, "confirmed")])
def test_a_number_or_date_on_a_scan_needs_an_ocr_that_is_certain(
    field: str, sure: float, status: str
) -> None:
    words = [word.model_copy(update={"confidence": sure}) for word in printed()]
    text = " ".join(word.text for word in words)

    (found,) = assemble([ReadPage(1, text, words, copied(ROWS, None, RIGHT))]).invoices

    assert getattr(found, field).status == status
    assert found.total.status == "confirmed"
