"""Reads the tuning scans from the picture alone, and from the picture with OCR's text.
README.md has the result and the decision."""

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from evals import run as evals
from evals.files import LabelledFile, files
from evals.score import Label, Score, score, summarize

from app.extraction import gemini
from app.extraction.assemble import ReadPage, assemble
from app.extraction.reply import PageReply
from app.schema.result import DocumentResult

SAVED = Path(__file__).parent / "results.json"
ALONE, WITH_TEXT = "picture alone", "picture and OCR text"


@dataclass(frozen=True)
class Asked(evals.Page):
    """A page asked about in one of the two ways."""

    way: str = ALONE

    @property
    def prompt(self) -> str:
        return gemini.SCAN_PROMPT if self.way == ALONE else gemini.PROMPT


def scans() -> list[evals.Page]:
    chosen = [one for one in files("tuning") if one.kind != "spreadsheet"]
    return [page for page in evals.read(chosen) if page.content.source == "ocr" and page.request]


def asked(page: evals.Page, way: str) -> Asked:
    text = None if way == ALONE else page.content.text
    request = gemini.build(text, page.content.image)
    return Asked(page.file, page.number, page.content, request, way)


def label(one: LabelledFile, page: int) -> Label:
    """The answers for the invoices on this page."""
    if not one.file.startswith("fixtures/"):
        return one.label()
    whole = DocumentResult.model_validate_json(one.label_path.read_bytes())
    mine = tuple(invoice for invoice in whole.invoices if page in invoice.pages)
    return Label.from_result(whole.model_copy(update={"invoices": mine}))


def scored(page: Asked) -> list[Score]:
    reply = json.loads(page.saved.read_text())
    copied = PageReply(invoices=())
    if not reply["problem"]:
        copied = PageReply.model_validate_json(reply["text"])
    content = page.content
    result = assemble([ReadPage(page.number, content.text, content.words, copied)])
    return score(label(page.file, page.number), result)


# --- Comparing ---------------------------------------------------------------------------------

MEASURES: Mapping[str, Callable[[Score], bool]] = {
    "silent errors": lambda one: one.silent,
    "wrong values": lambda one: one.outcome != "right",
    "sent to review": lambda one: one.flagged,
}


def chance(differences: Sequence[int]) -> float:
    """How often a difference this large appears if the way of reading makes no difference.

    Values of one document go wrong together, so each document counts as a whole: its two results
    are swapped in every possible way."""
    real = abs(sum(differences))
    changed = [one for one in differences if one]
    totals = [
        abs(sum(sign * one for sign, one in zip(signs, changed, strict=True)))
        for signs in product((1, -1), repeat=len(changed))
    ]
    return sum(total >= real for total in totals) / len(totals)


def compare(both: Mapping[str, Mapping[str, Sequence[Score]]]) -> dict[str, object]:
    names = sorted(both[ALONE])
    found: dict[str, object] = {
        "documents": len(names),
        "values": {way: sum(map(len, scores.values())) for way, scores in both.items()},
    }
    for measure, test in MEASURES.items():
        counts = {way: [sum(map(test, both[way][name])) for name in names] for way in both}
        pairs = zip(counts[ALONE], counts[WITH_TEXT], strict=True)
        found[measure] = {way: sum(some) for way, some in counts.items()} | {
            "chance": round(chance([one - other for one, other in pairs]), 3)
        }
    return found


def main() -> None:
    pages = scans()
    every = {way: [asked(page, way) for page in pages] for way in (ALONE, WITH_TEXT)}
    print(evals.ask_missing([one for some in every.values() for one in some]), "AI calls")
    both = {
        way: {f"{one.file.file} page {one.number}": scored(one) for one in some}
        for way, some in every.items()
    }
    for way, scores in both.items():
        print(f"\n{way}\n{summarize(scores)}")
        for name, some in scores.items():
            for one in some:
                if one.outcome != "right":
                    flag = "flagged" if one.flagged else "SILENT"
                    print(f"  {flag} {name} {one.field}: {one.found}, printed {one.label}")
    found = compare(both)
    print(json.dumps(found, indent=1))
    if "--save" in sys.argv:
        SAVED.write_text(json.dumps(found, indent=1) + "\n")


if __name__ == "__main__":
    main()
