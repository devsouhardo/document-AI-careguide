"""Compares results with labels, value by value. evals/README.md explains the numbers."""

import random
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from functools import cache
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from app.schema.result import (
    CalendarDate,
    Currency,
    DocumentResult,
    EmptyValue,
    ExactDecimal,
    Invoice,
    LineItem,
    PrintedValue,
    Text,
)

type Outcome = Literal["right", "missed", "wrong", "invented"]
type Cause = Literal["file_text", "ocr", "reading", "grouping", "checks", "not_known"]
type Value = str | date | Decimal
type Pages = Mapping[int, tuple[Literal["digital", "ocr"], str]]
"""The text each page gave, and where it came from. Used only to find causes."""

OUTCOMES: tuple[Outcome, ...] = ("right", "missed", "wrong", "invented")


# --- Labels ------------------------------------------------------------------------------------


class _Label(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LineLabel(_Label):
    description: Text | None
    quantity: ExactDecimal | None
    unit_price: ExactDecimal | None
    amount: ExactDecimal | None


class InvoiceLabel(_Label):
    """What a person sees on the page. Null means the value isn't printed, or isn't clear."""

    invoice_number: Text | None
    invoice_date: CalendarDate | None
    supplier: Text | None
    customer: Text | None
    currency: Currency | None
    subtotal: ExactDecimal | None
    tax: ExactDecimal | None
    total: ExactDecimal | None
    # Null when the invoice has no lines.
    line_items: tuple[LineLabel, ...] | None


HEADER = tuple(name for name in InvoiceLabel.model_fields if name != "line_items")
LINE = tuple(LineLabel.model_fields)


class Label(_Label):
    """The right answers for one file."""

    invoices: tuple[InvoiceLabel, ...]
    # Fields nobody labelled, such as `invoice_date` or `line_items.quantity`. Never scored.
    not_labelled: frozenset[str] = frozenset()

    @model_validator(mode="after")
    def _known_fields(self) -> Self:
        known = {*HEADER, "line_items", *(f"line_items.{name}" for name in LINE)}
        if unknown := self.not_labelled - known:
            raise ValueError(f"no such fields: {', '.join(sorted(unknown))}")
        for name in self.not_labelled & set(HEADER):
            if any(getattr(invoice, name) is not None for invoice in self.invoices):
                raise ValueError(f"{name} has a value, so it is labelled")
        return self

    @classmethod
    def from_result(cls, result: DocumentResult) -> Self:
        """Turn the answers beside a generated file into a label."""

        def row(item: Invoice | LineItem, names: Iterable[str]) -> dict[str, Any]:
            return {name: read(getattr(item, name)) for name in names}

        invoices = []
        for invoice in result.invoices:
            lines = invoice.line_items
            rows = [row(line, LINE) for line in lines] if isinstance(lines, tuple) else None
            invoices.append(row(invoice, HEADER) | {"line_items": rows})
        return cls.model_validate({"invoices": invoices})


def read(value: Any) -> Value | None:
    """What the system read. A value we calculated wasn't read, so it counts as empty."""
    return value.value if isinstance(value, PrintedValue) else None


# --- Comparing one value -----------------------------------------------------------------------

DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-")


def tidy(text: str) -> str:
    """The same text whatever its case, spacing or kind of dash."""
    plain = unicodedata.normalize("NFKC", text).translate(DASHES).casefold()
    return " ".join(plain.split())


def loose(text: str) -> str:
    """For names and descriptions, where punctuation says nothing: `ACME, Inc.` is `Acme Inc`."""
    return " ".join(re.sub(r"[^\w\s]", " ", tidy(text)).split())


def same(field: str, label: Value, found: Value) -> bool:
    if isinstance(label, str) and isinstance(found, str):
        if field == "invoice_number":
            return tidy(label).replace(" ", "") == tidy(found).replace(" ", "")
        return loose(label) == loose(found)
    return type(label) is type(found) and label == found


def outcome(field: str, label: Value | None, found: Value | None) -> Outcome:
    if label is None:
        return "right" if found is None else "invented"
    if found is None:
        return "missed"
    return "right" if same(field, label, found) else "wrong"


@dataclass(frozen=True)
class Score:
    """One value of one document, compared."""

    field: str
    outcome: Outcome
    # Whether the system asked a person to look at it.
    flagged: bool
    cause: Cause | None = None
    label: Value | None = None
    found: Value | None = None

    @property
    def silent(self) -> bool:
        return self.outcome != "right" and not self.flagged


# --- Comparing one document --------------------------------------------------------------------


def score(label: Label, result: DocumentResult, pages: Pages | None = None) -> list[Score]:
    """Compare every labelled value of one file with what the system found."""
    pairs = _pair_invoices(label, result.invoices)
    scores: list[Score] = []
    for wanted, got in pairs:
        # An invoice joined, split or overlooked while others were found was grouped wrongly.
        alone = (wanted is None or got is None) and bool(label.invoices and result.invoices)
        scores += _score_invoice(label, wanted, got, pages, grouped_wrong=alone)
    return scores


def _score_invoice(
    label: Label,
    wanted: InvoiceLabel | None,
    got: Invoice | None,
    pages: Pages | None,
    grouped_wrong: bool,
) -> Iterator[Score]:
    def one(
        field: str, right: Value | None, value: Any, name: str, flagged: bool
    ) -> Iterator[Score]:
        found = read(value)
        # Nothing to miss and nothing made up. When both sides exist, an empty match counts.
        if right is None and found is None and (wanted is None or value is None):
            return
        status = getattr(value, "status", None)
        flag = flagged if status is None else status == "needs_review"
        # A person who is sent to an invoice as a whole looks at all of it.
        flag = flag or bool(got and any(check.result == "fail" for check in got.checks))
        how = outcome(name, right, found)
        why = None if how == "right" else _cause(right, value, pages, grouped_wrong)
        yield Score(field, how, flag, why, right, found)

    for name in HEADER:
        if name not in label.not_labelled:
            # Nobody was asked to look at an invoice that isn't there, so it isn't flagged.
            yield from one(name, getattr(wanted, name, None), getattr(got, name, None), name, False)

    if "line_items" in label.not_labelled:
        return
    right_lines = (wanted.line_items if wanted else None) or ()
    found = got.line_items if got else ()
    if isinstance(found, EmptyValue) and wanted and not right_lines:
        yield Score("line_items", "right", found.status == "needs_review")
        return
    flagged = isinstance(found, EmptyValue) and found.status == "needs_review"
    found_lines = found if isinstance(found, tuple) else ()
    for right_line, line in _pair(right_lines, found_lines, _line_likeness, last=True):
        for name in LINE:
            field = f"line_items.{name}"
            if field not in label.not_labelled:
                value = getattr(line, name, None)
                right = getattr(right_line, name, None)
                if right_line is None and read(value) is None:
                    continue
                yield from one(field, right, value, name, flagged)


def _pair_invoices(
    label: Label, found: Sequence[Invoice]
) -> list[tuple[InvoiceLabel | None, Invoice | None]]:
    if len(label.invoices) == len(found) == 1:
        # One each: the same invoice, however badly it was read.
        return [(label.invoices[0], found[0])]
    return _pair(label.invoices, found, _invoice_likeness)


def _pair[L, F](
    labels: Sequence[L],
    found: Sequence[F],
    likeness: Callable[[L, F], float],
    last: bool = False,
) -> list[tuple[L | None, F | None]]:
    """Match by content, most alike first. Order only settles ties. With `last`, the only ones
    left on each side are the same one, however badly it was read."""
    options = sorted(
        (
            (likeness(right, item), -abs(i - j), -i, -j)
            for i, right in enumerate(labels)
            for j, item in enumerate(found)
        ),
        reverse=True,
    )
    matched: dict[int, int] = {}
    used: set[int] = set()
    for alike, _, i, j in options:
        if alike > 0 and -i not in matched and -j not in used:
            matched[-i] = -j
            used.add(-j)
    left = [i for i in range(len(labels)) if i not in matched]
    over = [j for j in range(len(found)) if j not in used]
    if last and len(left) == len(over) == 1:
        matched[left[0]] = over[0]
        used.add(over[0])
    pairs: list[tuple[L | None, F | None]] = [
        (right, found[matched[i]] if i in matched else None) for i, right in enumerate(labels)
    ]
    return pairs + [(None, item) for j, item in enumerate(found) if j not in used]


def _agree(field: str, label: Value | None, value: Any) -> bool:
    found = read(value)
    return label is not None and found is not None and same(field, label, found)


def _invoice_likeness(label: InvoiceLabel, found: Invoice) -> float:
    weights = {"invoice_number": 5, "total": 3, "invoice_date": 1, "supplier": 1, "subtotal": 1}
    alike: float = sum(
        weight
        for name, weight in weights.items()
        if _agree(name, getattr(label, name), getattr(found, name))
    )
    lines = found.line_items if isinstance(found.line_items, tuple) else ()
    pairs = [
        1 for right in label.line_items or () for line in lines if _line_likeness(right, line) >= 4
    ]
    return alike + min(len(pairs), 3)


@cache
def _closeness(one: str, two: str) -> float:
    return SequenceMatcher(None, loose(one), loose(two)).ratio()


def _line_likeness(label: LineLabel, found: LineItem) -> float:
    alike = 0.0
    words = read(found.description)
    if label.description and isinstance(words, str):
        close = _closeness(label.description, words)
        alike += 4 * close if close >= 0.6 else 0
    for name, weight in (("amount", 2), ("unit_price", 1), ("quantity", 0.5)):
        alike += weight if _agree(name, getattr(label, name), getattr(found, name)) else 0
    # The same quantity alone, usually 1, says nothing.
    return alike if alike > 0.5 else 0


# --- Causes ------------------------------------------------------------------------------------


def _cause(right: Value | None, value: Any, pages: Pages | None, grouped_wrong: bool) -> Cause:
    """The first step that lost the right value."""
    text = getattr(value, "printed", None)
    if right is not None and text and shows(text, right):
        return "checks"  # The AI copied the right text, and our own code made something else of it
    if right is not None and pages is not None:
        if not any(shows(page, right) for _, page in pages.values()):
            sources = {source for source, _ in pages.values()}
            return "ocr" if "ocr" in sources else "file_text"
    if grouped_wrong:
        return "grouping"
    return "not_known" if pages is None else "reading"


NUMBER = re.compile(r"\d[\d.,' \u00a0]*")
DATES = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y")


def shows(text: str, value: Value) -> bool:
    """Whether this text holds the value, in any usual way of writing it."""
    if isinstance(value, Decimal):
        return any(value.copy_abs() in _amounts(run) for run in NUMBER.findall(text))
    if isinstance(value, date):
        flat = _flat_date(text)
        short = [form.replace("%Y", "%y") for form in DATES]
        return any(
            f" {_flat_date(value.strftime(form))} " in f" {flat} " for form in [*DATES, *short]
        )
    return loose(value).replace(" ", "") in loose(text).replace(" ", "")


def _flat_date(text: str) -> str:
    words = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", tidy(text))
    return " ".join(part.lstrip("0") for part in re.split(r"[\s./,\-]+", words) if part)


def _amounts(run: str) -> set[Decimal]:
    """Every number this could be: `1.234,50`, `1,234.50` and, side by side, `2 42.00`."""
    found = set()
    for piece in (run, *run.split()):
        digits = re.sub(r"[' \u00a0]", "", piece).strip(".,")
        for thousands, point in ((",", "."), (".", ",")):
            plain = digits.replace(thousands, "").replace(point, ".")
            if re.fullmatch(r"\d+(\.\d+)?", plain):
                found.add(Decimal(plain))
    return found


# --- Adding up documents -----------------------------------------------------------------------


@dataclass(frozen=True)
class Share:
    """`part` out of `whole`, and the range the true share is likely in."""

    part: int
    whole: int
    low: float
    high: float

    def __str__(self) -> str:
        if not self.whole:
            return "none to count"
        return (
            f"{self.part / self.whole:.1%} ({self.part} of {self.whole}, "
            f"range {self.low:.1%} to {self.high:.1%})"
        )


@dataclass(frozen=True)
class Summary:
    documents: int
    values: int
    outcomes: Mapping[Outcome, Share]
    # Wrong, missed or invented without a flag, out of all values without a flag.
    silent: Share
    review: Share
    causes: Mapping[Cause, int]
    fields: Mapping[str, Mapping[Outcome, int]]

    def __str__(self) -> str:
        rows = [f"{self.documents} documents, {self.values} values", ""]
        rows += [f"  {name:<14} {share}" for name, share in self.outcomes.items()]
        rows += [
            "",
            f"  {'silent errors':<14} {self.silent}",
            f"  {'sent to review':<14} {self.review}",
        ]
        if self.causes:
            causes = ", ".join(f"{name} {count}" for name, count in self.causes.items())
            rows += ["", f"  causes: {causes}"]
        rows += ["", f"  {'field':<24}" + "".join(f"{name:>10}" for name in OUTCOMES)]
        for field, counts in self.fields.items():
            rows.append(f"  {field:<24}" + "".join(f"{counts[name]:>10}" for name in OUTCOMES))
        return "\n".join(rows)


def summarize(documents: Mapping[str, Sequence[Score]]) -> Summary:
    """Add up the scores of many files, given by file name."""
    files = [documents[name] for name in sorted(documents)]
    every = [one for scores in files for one in scores]

    def out_of_all(test: Callable[[Score], bool]) -> Share:
        return share([(sum(map(test, scores)), len(scores)) for scores in files])

    fields: dict[str, Counter[Outcome]] = {}
    for one in every:
        fields.setdefault(one.field, Counter())[one.outcome] += 1
    return Summary(
        documents=len(files),
        values=len(every),
        outcomes={name: out_of_all(lambda s, name=name: s.outcome == name) for name in OUTCOMES},  # type: ignore[misc]
        silent=share(
            [
                (sum(s.silent for s in scores), sum(not s.flagged for s in scores))
                for scores in files
            ]
        ),
        review=out_of_all(lambda s: s.flagged),
        causes=dict(Counter(s.cause for s in every if s.cause).most_common()),
        fields=fields,
    )


def share(files: Sequence[tuple[int, int]], rounds: int = 2000) -> Share:
    """Add up (part, whole) for each file, with a 95% range.

    Mistakes cluster: one bad scan spoils twenty values. So whole files are redrawn, not values.
    """
    part, whole = sum(p for p, _ in files), sum(w for _, w in files)
    if not whole:
        return Share(0, 0, 0, 1)
    counted = [pair for pair in files if pair[1]]
    # Redrawing files that never show a mistake can't show one either. With n files and none
    # affected, up to this share of files could still be, so say that instead of "0% to 0%".
    unseen = 1 - 0.05 ** (1 / len(counted))
    if part == 0:
        return Share(0, whole, 0, unseen)
    if part == whole:
        return Share(part, whole, 1 - unseen, 1)
    dice = random.Random(17)  # noqa: S311 - the same range every time
    shares = []
    for _ in range(rounds):
        drawn = dice.choices(counted, k=len(counted))
        shares.append(sum(p for p, _ in drawn) / sum(w for _, w in drawn))
    shares.sort()
    return Share(part, whole, shares[int(rounds * 0.025)], shares[int(rounds * 0.975) - 1])
