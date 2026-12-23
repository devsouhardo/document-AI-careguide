"""Plants mistakes in correct readings and counts what the checks notice. README.md explains it."""

import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import partial
from itertools import chain
from pathlib import Path
from typing import Any

from evals import run as evals
from evals.files import files
from evals.score import Label, Score, score

from app.extraction import values
from app.extraction.assemble import ReadPage, assemble, join, parts_of
from app.extraction.reply import PageReply
from app.files.page import Word
from app.schema.result import HEADER, LINE, DocumentResult, Invoice

FOLDER = Path(__file__).parent
SAVED = FOLDER / "counts.json"
REPORT = """# Planted mistakes

Made by `make planted SAVE=1`. [README.md](README.md) explains it.

{table}
"""
# For each kind and field, on each page. Enough for hundreds in all, and still quick.
MOST = 2
# Few receipts have lines without column headings, so every mistake in one is planted.
ON_RECEIPTS = ("receipt, ",)

SUMS = ("subtotal", "tax", "total")
NUMBERS = ("quantity", "unit_price", "amount")
EMPTY = {"printed": None, "why_empty": "not_printed"}
AMOUNT = re.compile(r"\d[\d.,]*[.,]\d\d")

type Reply = dict[str, Any]


@dataclass(frozen=True)
class Document:
    name: str
    label: Label
    pages: tuple[ReadPage, ...]
    # Pages whose words come from OCR.
    scans: frozenset[int]


@dataclass(frozen=True)
class Mistake:
    kind: str
    field: str
    document: Document
    # The changed page, and its place in the file.
    page: ReadPage
    index: int
    what: str
    # For a mistake that leaves the value right: the text that must be flagged all the same.
    doubt: str | None = None


# --- Correct readings --------------------------------------------------------------------------


def documents() -> list[Document]:
    """Every tuning file as the AI and OCR really read it. Spreadsheets are read without either."""
    chosen = [one for one in files("tuning") if one.kind != "spreadsheet"]
    found: dict[str, list[ReadPage]] = {one.file: [] for one in chosen}
    scans: dict[str, set[int]] = {one.file: set() for one in chosen}
    for page in evals.read(chosen):
        reply = json.loads(page.saved.read_text()) if page.request else {"problem": "empty"}
        if reply["problem"]:
            continue
        copied = PageReply.model_validate_json(reply["text"])
        name, content = page.file.file, page.content
        found[name].append(ReadPage(page.number, content.text, content.words, copied))
        if content.source == "ocr":
            scans[name].add(page.number)
    return [
        Document(one.file, one.label(), tuple(found[one.file]), frozenset(scans[one.file]))
        for one in chosen
    ]


# --- Planting ----------------------------------------------------------------------------------


def mistakes(document: Document, index: int) -> Iterator[Mistake]:
    """One change each to one page of a file. The same ones every time."""
    page = document.pages[index]
    dice = random.Random(f"{document.name} {page.number}")  # noqa: S311 - no secret
    groups: dict[tuple[str, str], list[Mistake]] = {}

    def plant(
        kind: str,
        field: str,
        change: Callable[[Reply], object],
        words: Sequence[Word] | None = None,
        doubt: str | None = None,
        what: str = "",
    ) -> None:
        reply = json.loads(page.reply.model_dump_json())
        change(reply)
        changed = replace(page, reply=PageReply.model_validate(reply))
        if words is not None:
            changed = replace(changed, words=words, text=" ".join(word.text for word in words))
        what = f"page {page.number}: {what}"
        one = Mistake(kind, field, document, changed, index, what, doubt)
        groups.setdefault((kind, field), []).append(one)

    for place, invoice in enumerate(json.loads(page.reply.model_dump_json())["invoices"]):
        _plant_values(plant, place, invoice, page, page.number in document.scans, dice)
        _plant_lines(plant, place, invoice)
    _plant_merges(plant, document, index)
    # Last, so that the choice of the others stays the same.
    _plant_receipts(plant, page)
    for (kind, _), group in groups.items():
        if kind.startswith(ON_RECEIPTS):
            yield from group
        else:
            yield from dice.sample(group, min(MOST, len(group)))


type Plant = Callable[..., None]


def _plant_values(
    plant: Plant, at: int, invoice: Reply, page: ReadPage, scan: bool, dice: random.Random
) -> None:
    def put(line: int | None, new: Mapping[str, str | None]) -> Callable[[Reply], None]:
        """Set the printed text of some fields. Their labels stay as the AI gave them."""

        def change(reply: Reply) -> None:
            whole = reply["invoices"][at]
            row = whole if line is None else whole["lines"][line]
            for name, text in new.items():
                row[name] |= {"printed": text, "why_empty": None} if text else EMPTY

        return change

    rows: list[tuple[int | None, Reply, tuple[str, ...]]] = [(None, invoice, HEADER)]
    rows += [(number, line, LINE) for number, line in enumerate(invoice["lines"])]
    amounts = sorted({text for word in page.words for text in AMOUNT.findall(word.text)})
    for line, row, names in rows:
        for name in names:
            text = row[name]["printed"]
            if not text:
                continue
            field = name if line is None else f"line_items.{name}"
            plant("removed value", field, put(line, {name: None}), what=f"without {text}")
            if name in (*SUMS, "amount", "unit_price"):
                for other in amounts:
                    if other not in text:
                        what = f"{other} instead of {text}"
                        plant("another number", field, put(line, {name: other}), what=what)
            if name in (*SUMS, *NUMBERS, "invoice_number", "invoice_date"):
                wrong = _wrong_digit(text, dice)
                if not wrong:
                    continue
                what = f"{wrong} instead of {text}"
                plant("wrong digit", field, put(line, {name: wrong}), what=what)
                if not scan or not (misread := _misread(page.words, text, wrong)):
                    continue
                plant(
                    "wrong digit in both readings",
                    field,
                    put(line, {name: wrong}),
                    misread,
                    what=what,
                )
                plant("wrong digit in OCR", field, put(line, {}), misread, doubt=text, what=what)
        pairs = (
            (("subtotal", "total"), ("subtotal", "tax"), ("tax", "total"), ("supplier", "customer"))
            if line is None
            else (("quantity", "unit_price"), ("unit_price", "amount"), ("quantity", "amount"))
        )
        for one, two in pairs:
            texts = row[one]["printed"], row[two]["printed"]
            if texts[0] != texts[1]:
                field = f"{one} and {two}"
                plant(
                    "swapped fields",
                    field,
                    put(line, {one: texts[1], two: texts[0]}),
                    what=" and ".join(map(str, texts)),
                )
    if day := invoice["invoice_date"]["printed"]:
        for other in _dates(page.words, day):
            plant(
                "another date",
                "invoice_date",
                put(None, {"invoice_date": other}),
                what=f"{other} instead of {day}",
            )
    if number := invoice["invoice_number"]["printed"]:
        for word in page.words:
            other = word.text.strip(".,:;()")
            if re.search(r"\d", other) and len(other) > 3 and other not in number:
                plant(
                    "another number",
                    "invoice_number",
                    put(None, {"invoice_number": other}),
                    what=f"{other} instead of {number}",
                )


def _plant_lines(plant: Plant, at: int, invoice: Reply) -> None:
    for number, line in enumerate(invoice["lines"]):
        if not line["amount"]["printed"]:
            continue
        name = line["description"]["printed"]
        plant(
            "dropped line",
            "line_items",
            lambda reply, n=number: reply["invoices"][at]["lines"].pop(n),
            what=str(name),
        )
        plant(
            "repeated line",
            "line_items",
            lambda reply, n=number, one=line: reply["invoices"][at]["lines"].insert(n, one),
            what=str(name),
        )


def _plant_merges(plant: Plant, document: Document, index: int) -> None:
    """Two invoices read as one, on one page or over two."""
    here = document.pages[index].reply.invoices
    for number in range(1, len(here)):

        def join(reply: Reply, n: int = number) -> None:
            second = reply["invoices"].pop(n)
            first = reply["invoices"][n - 1]
            first["lines"] += second["lines"]
            # Totals stand at the end, so the last ones are what an AI would take.
            first.update({name: second[name] for name in SUMS})

        plant("merged invoices", "on one page", join, what=f"invoice {number} and the next")
    if index and here and document.pages[index - 1].reply.invoices:

        def behead(reply: Reply) -> None:
            for name in ("invoice_number", "invoice_date", "supplier", "customer"):
                reply["invoices"][0][name] |= EMPTY

        plant("merged invoices", "over two pages", behead, what="joined with the page before")


def _put_in_line(at: int, number: int, new: Mapping[str, str | None]) -> Callable[[Reply], None]:
    def change(reply: Reply) -> None:
        for name, text in new.items():
            whole = {"printed": text, "why_empty": None} if text else EMPTY
            reply["invoices"][at]["lines"][number][name] |= whole

    return change


def _plant_receipts(plant: Plant, page: ReadPage) -> None:
    """What could go wrong in lines without column headings, where only the layout tells."""
    invoices = json.loads(page.reply.model_dump_json())["invoices"]
    for at, invoice in enumerate(invoices):
        if any(invoice["columns"].values()):
            continue
        lines = invoice["lines"]

        put = partial(_put_in_line, at)
        for number, line in enumerate(lines):
            name, count, price, amount = (
                line[field]["printed"] for field in ("description", *NUMBERS)
            )
            others = [one for other, one in enumerate(lines) if other != number]
            for other in sorted({one["quantity"]["printed"] or "" for one in others} - {count, ""}):
                what = f"{other} instead of {count}, from another line"
                change = put(number, {"quantity": other})
                plant("receipt, wrong quantity", "line_items.quantity", change, what=what)
            wrong = {one["description"]["printed"] or "" for one in others}
            words = (name or "").split()
            if len(words) > 1:
                wrong |= {" ".join(words[1:]), " ".join(words[:-1])}
            if count:
                wrong.add(f"{count} {name}")
            for text in sorted(wrong - {name, ""}):
                what = f"{text} instead of {name}"
                change = put(number, {"description": text})
                plant("receipt, wrong description", "line_items.description", change, what=what)
            for text in sorted({count or "", amount or ""} - {price, ""}):
                what = f"{text} instead of {price}"
                change = put(number, {"unit_price": text})
                plant("receipt, wrong unit price", "line_items.unit_price", change, what=what)
            if count and not price:
                change = put(number, {"unit_price": count, "quantity": None})
                what = f"the quantity {count} read as the unit price"
                plant("receipt, wrong unit price", "quantity and unit_price", change, what=what)
            for to in range(len(invoices)):
                if to == at:
                    continue
                size = len(invoices[to]["lines"])
                for place in (0, size):

                    def move(reply: Reply, n: int = number, f: int = at, t: int = to,
                             p: int = place, keep: bool = False) -> None:  # fmt: skip
                        source = reply["invoices"][f]["lines"]
                        reply["invoices"][t]["lines"].insert(
                            p, source[n] if keep else source.pop(n)
                        )

                    what = f"{name}, to place {place + 1} of invoice {to + 1}"
                    plant("receipt, line of the other one", "moved", move, what=what)
                    copy = partial(move, keep=True)
                    plant("receipt, line of the other one", "copied", copy, what=what)


def _wrong_digit(text: str, dice: random.Random) -> str | None:
    places = [at for at, sign in enumerate(text) if sign.isascii() and sign.isdigit()]
    if not places:
        return None
    at = dice.choice(places)
    # Never a zero, which can turn 1.5 into 01.5 or 1.50 into 1.5 and change nothing.
    digit = dice.choice([one for one in "123456789" if one != text[at]])
    return text[:at] + digit + text[at + 1 :]


def _misread(words: Sequence[Word], right: str, wrong: str) -> list[Word] | None:
    """OCR's words with the same wrong digit, or None when the text isn't one of its words."""
    if not any(word.text == right for word in words):
        return None
    return [
        word.model_copy(update={"text": wrong}) if word.text == right else word for word in words
    ]


def _dates(words: Sequence[Word], but: str) -> list[str]:
    texts = [word.text for word in words]
    found = {}
    for start in range(len(texts)):
        for length in (1, 2, 3):
            text = " ".join(texts[start : start + length]).strip(",;")
            try:
                found[values.day(text)] = text
            except values.Unclear:
                continue
    try:
        found.pop(values.day(but), None)
    except values.Unclear:
        return []
    return list(found.values())


# --- Counting ----------------------------------------------------------------------------------


@dataclass
class Count:
    planted: int = 0
    noticed: int = 0


@dataclass
class Report:
    kinds: dict[str, dict[str, Count]]
    # Right values that are flagged although nothing was planted, by field, out of all.
    alarms: dict[str, tuple[int, int]]
    missed: list[str]


def _mistakes_in(scores: Sequence[Score]) -> Counter[tuple[str, str, str, bool]]:
    return Counter(
        (one.field, str(one.label), str(one.found), one.silent)
        for one in scores
        if one.outcome != "right"
    )


def measure(every: Sequence[Document]) -> Report:
    """Pages don't depend on each other, so they are done side by side."""
    documents, places = zip(
        *((one, index) for one in every for index in range(len(one.pages))), strict=True
    )
    with ProcessPoolExecutor() as pool:
        return _together([_untouched(one) for one in every], pool.map(_measure, documents, places))


def _together(*several: Iterable[Report]) -> Report:
    whole = Report({}, {}, [])
    for report in chain(*several):
        for kind, fields in report.kinds.items():
            for field, count in fields.items():
                into = whole.kinds.setdefault(kind, {}).setdefault(field, Count())
                into.planted += count.planted
                into.noticed += count.noticed
        for field, (some, of) in report.alarms.items():
            old = whole.alarms.get(field, (0, 0))
            whole.alarms[field] = (old[0] + some, old[1] + of)
        whole.missed += report.missed
    return Report(
        kinds={kind: dict(sorted(fields.items())) for kind, fields in sorted(whole.kinds.items())},
        alarms=dict(sorted(whole.alarms.items())),
        missed=sorted(whole.missed),
    )


def _untouched(document: Document) -> Report:
    """How many right values are flagged although nothing is wrong."""
    alarms: dict[str, tuple[int, int]] = {}
    for one in score(document.label, assemble(document.pages)):
        if one.outcome == "right":
            some, of = alarms.get(one.field, (0, 0))
            alarms[one.field] = (some + one.flagged, of + 1)
    return Report({}, alarms, [])


def _measure(document: Document, index: int) -> Report:
    kinds: dict[str, dict[str, Count]] = {}
    missed = []
    parts = [parts_of(page) for page in document.pages]
    correct = join([one for page in parts for one in page])
    before = _mistakes_in(score(document.label, correct))
    for mistake in mistakes(document, index):
        changed = [*parts[: mistake.index], parts_of(mistake.page), *parts[mistake.index + 1 :]]
        result = join([one for page in changed for one in page])
        new = _mistakes_in(score(document.label, result)) - before
        noticed: bool | None
        if mistake.doubt:
            noticed = _doubted(mistake, correct, result)
        elif not new:
            # The change must really have made something wrong, or it proves nothing.
            noticed = None
        elif _shape(result) != _shape(correct):
            # An invoice or line that is gone can't carry a flag. The one left behind must.
            noticed = bool(_faults(result, mistake.page.number) - _faults(correct))
        else:
            noticed = not any(silent for *_, silent in new)
        if noticed is None:
            continue
        count = kinds.setdefault(mistake.kind, {}).setdefault(mistake.field, Count())
        count.planted += 1
        count.noticed += noticed
        if not noticed:
            missed.append(f"{mistake.kind}, {mistake.field}: {document.name} {mistake.what}")
    return Report(kinds, {}, missed)


def _doubted(mistake: Mistake, before: DocumentResult, after: DocumentResult) -> bool | None:
    """When only OCR is wrong, the value is still right. A person must look, because nobody can
    say which of the two is."""

    def flagged(result: DocumentResult) -> list[bool]:
        return [
            value.status == "needs_review"
            for invoice in result.invoices
            for field, value in _values(invoice)
            if field == mistake.field
            and value.printed == mistake.doubt
            and getattr(value.place, "page", None) == mistake.page.number
        ]

    old, new = flagged(before), flagged(after)
    return None if all(old) else sum(new) > sum(old)


def _shape(result: DocumentResult) -> list[tuple[tuple[int, ...], int]]:
    """Which pages and how many lines each invoice has."""
    return [
        (one.pages, len(one.line_items) if isinstance(one.line_items, tuple) else 0)
        for one in result.invoices
    ]


def _faults(result: DocumentResult, page: int | None = None) -> Counter[tuple[str, str | None]]:
    """Every failed check of the invoices on this page, or of all."""
    return Counter(
        (check.name, check.detail)
        for invoice in result.invoices
        if page is None or page in invoice.pages
        for checks in (invoice.checks, *(value.checks for _, value in _values(invoice)))
        for check in checks
        if check.result == "fail"
    )


def _values(invoice: Invoice) -> Iterator[tuple[str, Any]]:
    for name in HEADER:
        yield name, getattr(invoice, name)
    for line in invoice.line_items if isinstance(invoice.line_items, tuple) else ():
        for name in LINE:
            yield f"line_items.{name}", getattr(line, name)


def table(report: Report) -> str:
    rows = ["| Mistake | Where | Planted | Noticed |", "| --- | --- | --- | --- |"]
    for kind, fields in report.kinds.items():
        for field, count in fields.items():
            rows.append(f"| {kind} | `{field}` | {count.planted} | {count.noticed} |")
    planted = sum(c.planted for fields in report.kinds.values() for c in fields.values())
    rows += ["", f"{planted} mistakes in all.", "", "| Right value | Read | Flagged anyway |"]
    rows += ["| --- | --- | --- |"]
    rows += [f"| `{field}` | {of} | {some} |" for field, (some, of) in report.alarms.items()]
    return "\n".join(rows)


def as_json(report: Report) -> dict[str, Any]:
    return {
        "kinds": {
            kind: {field: [count.noticed, count.planted] for field, count in fields.items()}
            for kind, fields in report.kinds.items()
        },
        "false_alarms": {field: list(pair) for field, pair in report.alarms.items()},
        "missed": report.missed,
    }


def main() -> None:
    report = measure(documents())
    print(table(report))
    for one in report.missed:
        print("NOT NOTICED", one)
    if "--save" in sys.argv:
        SAVED.write_text(json.dumps(as_json(report), indent=1, ensure_ascii=False) + "\n")
        (FOLDER / "REPORT.md").write_text(REPORT.format(table=table(report)))


if __name__ == "__main__":
    main()
