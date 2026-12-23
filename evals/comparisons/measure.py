"""Plants differences between two files and counts what the comparison says. See README.md."""

import json
import random
import sys
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args

from evals.comparisons.cases import (
    PDF,
    SHAPES,
    Bill,
    Case,
    Line,
    Planted,
    Shape,
    books,
    cases,
    write,
)

from app.comparisons import compare
from app.comparisons.model import Compared, ComparedInvoice, ComparedLine
from app.schema.result import DocumentResult

FOLDER = Path(__file__).parent
SAVED = FOLDER / "counts.json"

# Why an equal invoice may be a question. Without a reason here, it is a mistake.
QUESTIONS = {
    "invoice number after the word Invoice": "`NW-1042` and `Invoice NW-1042` have other letters. "
    "So have `INV-1` and `CR-1`, and two confirmed numbers with other letters are never taken for "
    "the same. Left as it is: to skip the word would also match `INV-1` with `Invoice 1`, which "
    "the comparison asks about on purpose",
    "invoice number with spaces": "The number is written differently and one invoice prints no "
    "supplier. Only supplier, date and total together can then prove that it is the same",
    "invoice number without its letters": "The same invoice without a supplier",
    "the same invoice twice in both files": "Two that are equal fit two others equally well, and "
    "none is chosen. An invoice that is in a file twice is worth a look",
}

type Compare = Callable[[DocumentResult, DocumentResult], Compared]
type Outcome = Literal["certain", "unsure", "not_compared", "matched", "not_shown"]
OUTCOMES: tuple[Outcome, ...] = get_args(Outcome.__value__)
# Nobody would find these. The others send a person there, or say what they left out.
MISSED: tuple[Outcome, ...] = ("matched", "not_shown")

type Untouched = Literal["matched", "unsure", "false"]
type Side = Literal["left", "right"]

# How many pieces each book is cut into, to share them out evenly.
PARTS = 6
ROUNDS = {"every value confirmed": 0.0, "some values not confirmed": 0.04}


# --- Scoring one answer --------------------------------------------------------------------------


@dataclass
class Scored:
    # In the order of what was planted.
    planted: list[Outcome]
    # What became of each invoice that is the same in both files.
    untouched: list[Untouched]
    # Certain differences that nobody planted, in invoices that do have a planted one.
    made_up: list[str]


class Answer:
    """Finds what a comparison says about the invoices and lines that were given to it."""

    def __init__(self, case: Case, shape: Shape, compared: Compared) -> None:
        self.shape = shape
        self.bills: dict[Side, list[Bill]] = {"left": case.left, "right": case.right}
        self.by_left = {one.left.position: one for one in compared.invoices if one.left}
        self.by_right = {one.right.position: one for one in compared.invoices if one.right}

    def entry(self, side: Side, bill: Bill) -> ComparedInvoice | None:
        at = next(at for at, one in enumerate(self.bills[side], start=1) if one is bill)
        return (self.by_left if side == "left" else self.by_right).get(at)

    def says(self, line: Line) -> tuple[Any, ...]:
        return tuple(line.values[name] for name in self.shape.line)

    def numbers(self, bill: Bill, line: Line) -> set[int]:
        """The line's number, and those of lines that say the same in both files."""
        lines = enumerate(bill.lines, start=1)
        return {at for at, one in lines if self.says(one) == self.says(line)}


def score(
    case: Case,
    shape: Shape,
    compared: Compared,
    doubtful: Collection[tuple[int, str]] = frozenset(),
) -> Scored:
    """`doubtful` holds the values that aren't confirmed, by the `id` of what has them."""
    answer = Answer(case, shape, compared)
    touched = {id(one) for each in case.planted for one in (each.left, each.right, *each.copies)}
    untouched = [
        _untouched(answer, one.origin, one, doubtful)
        for one in case.right
        if one.origin and id(one) not in touched and id(one.origin) not in touched
    ]
    return Scored(
        planted=[_planted(answer, one) for one in case.planted],
        untouched=untouched,
        made_up=list(_made_up(answer, case)),
    )


def _untouched(
    answer: Answer, left: Bill, right: Bill, doubtful: Collection[tuple[int, str]]
) -> Untouched:
    one, other = answer.entry("left", left), answer.entry("right", right)
    if one is other and one and one.status == "matched":
        # Nobody has confirmed all of it, so nothing proves the match.
        parts: list[tuple[Bill | Line, tuple[str, ...]]] = [
            (bill, answer.shape.header) for bill in (left, right)
        ]
        parts += [(line, answer.shape.line) for bill in (left, right) for line in bill.lines]
        unproven = any((id(part), name) in doubtful for part, names in parts for name in names)
        return "false" if unproven else "matched"
    # Left out of the answer, or matched with another one, is as wrong as a made up difference.
    return "unsure" if one and other and one.status == other.status == "unsure" else "false"


def _planted(answer: Answer, one: Planted) -> Outcome:
    if one.left and one.right and not one.copies:
        return _both_there(answer, one, one.left, one.right)
    # Of several copies, one must be left over, and it doesn't matter which.
    copies = [copy for copy in one.copies if isinstance(copy, Bill)]
    entries = [answer.entry("right", copy) for copy in copies]
    if not copies:
        side: Side = "left" if one.left else "right"
        bill = one.left or one.right
        assert bill  # noqa: S101 - it is in one of the files
        entries = [answer.entry(side, bill)]
    return _best(_alone(entry) for entry in entries)


def _best(outcomes: Iterable[Outcome]) -> Outcome:
    return min(outcomes, key=OUTCOMES.index)


def _alone(entry: ComparedInvoice | ComparedLine | None) -> Outcome:
    """What is said about something that is only in one file."""
    if entry is None:
        return "not_shown"
    if entry.status in ("missing_left", "missing_right"):
        return "certain"
    if entry.status in ("unsure", "matched"):
        return entry.status
    # It is said to be another version of something that it isn't.
    return "not_shown"


def _both_there(answer: Answer, one: Planted, left: Bill, right: Bill) -> Outcome:
    here, there = answer.entry("left", left), answer.entry("right", right)
    if here is None or here is not there:
        # Taken for two invoices. Then both must be reported.
        return max(_alone(here), _alone(there), key=OUTCOMES.index)
    if not answer.shape.has(one.field):
        whole, name = "line_items", one.field.removeprefix("line_items.")
        said = {whole, name} & set(here.not_compared)
        return "not_compared" if said else "not_shown"
    if here.status == "matched":
        return "matched"
    found = _line_outcome(answer, one, here, left, right) if one.is_line else _value(one, here)
    return "unsure" if found == "certain" and here.status == "unsure" else found


def _value(one: Planted, entry: ComparedInvoice | ComparedLine) -> Outcome:
    name = one.field.removeprefix("line_items.")
    for finding in entry.differences:
        if finding.field == name:
            return "unsure" if finding.why else "certain"
    return "unsure" if any(finding.field == name for finding in entry.doubts) else "not_shown"


def _line_outcome(
    answer: Answer, one: Planted, entry: ComparedInvoice, left: Bill, right: Bill
) -> Outcome:
    if one.right_line is None:
        assert one.left_line  # noqa: S101 - it is in one of the files
        at = answer.numbers(left, one.left_line)
        return _best(
            [_alone(line) for line in entry.lines if line.left and line.left.line in at]
            or ["not_shown"]
        )
    at = answer.numbers(right, one.right_line)
    lines = [line for line in entry.lines if line.right and line.right.line in at]
    if one.left_line is None:
        return _best([_alone(line) for line in lines] or ["not_shown"])
    was = answer.numbers(left, one.left_line)
    found: list[Outcome] = []
    for line in lines:
        if line.left and line.left.line in was:
            found.append(_value(one, line))
        else:
            # Shown as an extra line, or as a change of another one. Either sends a person there.
            found.append("unsure" if line.status == "unsure" else "certain")
    return _best(found or ["not_shown"])


def _made_up(answer: Answer, case: Case) -> Iterator[str]:
    pairs = {id(one.right): one.right for one in case.planted if one.right and one.right.origin}
    for right in pairs.values():
        left = right.origin
        assert left  # noqa: S101 - chosen for it
        mine = [one for one in case.planted if one.right is right]
        entry = answer.entry("right", right)
        if entry is None or entry is not answer.entry("left", left):
            continue
        fields = {one.field for one in mine}
        yield from (
            finding.field
            for finding in entry.differences
            if finding.field not in fields and not finding.why
        )
        lefts = {at for one in mine if one.left_line for at in answer.numbers(left, one.left_line)}
        rights = {
            at for one in mine if one.right_line for at in answer.numbers(right, one.right_line)
        }
        for line in entry.lines:
            known = (line.left and line.left.line in lefts) or (
                line.right and line.right.line in rights
            )
            if line.status != "unsure" and not known:
                yield "line_items"


# --- Counting ------------------------------------------------------------------------------------


@dataclass
class Report:
    # By round, kind of file, and what was planted and where.
    planted: Counter[tuple[str, str, str, Outcome]] = field(default_factory=Counter)
    # The same for invoices without a difference, by the kind of file that they were in.
    untouched: Counter[tuple[str, str, str, Untouched]] = field(default_factory=Counter)
    made_up: Counter[tuple[str, str]] = field(default_factory=Counter)
    missed: list[str] = field(default_factory=list)
    # Differences that were made up, and questions about equal invoices that are all confirmed.
    false: list[str] = field(default_factory=list)

    def add(self, other: Report) -> None:
        self.planted += other.planted
        self.untouched += other.untouched
        self.made_up += other.made_up
        self.missed += other.missed
        self.false += other.false


def _swapped(compared: Compared) -> Compared:
    """The answer to a comparison the other way round, as if it had been asked this way."""
    other = {"missing_left": "missing_right", "missing_right": "missing_left"}

    def turn(one: Any) -> Any:
        update = {"left": one.right, "right": one.left}
        if hasattr(one, "status"):
            update["status"] = other.get(one.status, one.status)
            update["differences"] = tuple(map(turn, one.differences))
        if hasattr(one, "lines"):
            update["lines"] = tuple(map(turn, one.lines))
        return one.model_copy(update=update)

    return compared.model_copy(update={"invoices": tuple(map(turn, compared.invoices))})


def run(case: Case, share: float = 0.0, shape: Shape = PDF, compare: Compare = compare) -> Scored:
    """Compare the two files of a case. `share` of the values isn't confirmed, and half of the
    changed ones."""
    dice = random.Random(f"{case.book} {case.kind} {len(case.planted)}")  # noqa: S311
    changed = {
        (id(one.right_line or one.right), one.field.removeprefix("line_items."))
        for one in case.planted
    }

    doubtful = set[tuple[int, str]]()

    def is_sure(holder: Bill | Line, name: str) -> bool:
        spot = (id(holder), name)
        if dice.random() < (share and (0.5 if spot in changed else share)):
            doubtful.add(spot)
        return spot not in doubtful

    left = write(case.left, is_sure=is_sure)
    right = write(case.right, shape, case.writes, is_sure)
    one = score(case, shape, compare(left, right), doubtful)
    other = score(case, shape, _swapped(compare(right, left)), doubtful)
    # It must not matter which file is the left one. If it does, the worse answer counts.
    return Scored(
        planted=[
            max(two, key=OUTCOMES.index) for two in zip(one.planted, other.planted, strict=True)
        ],
        untouched=[
            max(two, key=get_args(Untouched.__value__).index)
            for two in zip(one.untouched, other.untouched, strict=True)
        ],
        made_up=max(one.made_up, other.made_up, key=len),
    )


def count(
    some: Iterable[Case],
    compare: Compare = compare,
    rounds: Mapping[str, float] = ROUNDS,
    shapes: Mapping[str, Shape] = SHAPES,
) -> Report:
    report = Report()
    for case in some:
        for (round_, share), (name, shape) in (
            (one, two) for one in rounds.items() for two in shapes.items()
        ):
            if not all(_is_there(one, shape) for one in case.planted):
                continue
            found = run(case, share, shape, compare)
            where = f"{round_}, {name}, {case.book}, {case.kind}"
            for one, outcome in zip(case.planted, found.planted, strict=True):
                report.planted[round_, name, f"{one.kind} | `{one.field}`", outcome] += 1
                if outcome in MISSED:
                    report.missed.append(f"{outcome}: {where}: {one.kind}, {one.field}")
            for became in found.untouched:
                # The others in a file with a difference, or what the case is about.
                kind = "beside a difference" if case.planted else case.kind
                report.untouched[round_, name, kind, became] += 1
                if became == "false" or (became == "unsure" and not share):
                    report.false.append(f"{became}: {where}")
            report.made_up[round_, name] += len(found.made_up)
            report.false += [f"made up: {where}: {one}" for one in found.made_up]
    return report


def _is_there(one: Planted, shape: Shape) -> bool:
    """A value that is only in the right file isn't in it when it has no such column."""
    return one.kind != "zero instead of nothing" or shape.has(one.field)


def _part(book: str, number: int) -> Report:
    return count(list(cases(book, books()[book]))[number::PARTS])


def measure() -> Report:
    """Cases don't depend on each other, so they are done side by side."""
    parts = [(book, number) for book in books() for number in range(PARTS)]
    whole = Report()
    with ProcessPoolExecutor() as pool:
        for report in pool.map(_part, *zip(*parts, strict=True)):
            whole.add(report)
    return whole


# --- Showing it, and holding it against the last time --------------------------------------------


type Counts = dict[str, dict[str, int]]


def as_json(report: Report) -> dict[str, Any]:
    def group(counter: Counter[Any]) -> dict[str, dict[str, Counts]]:
        found: dict[str, dict[str, Counts]] = {}
        for (round_, shape, kind, outcome), times in sorted(counter.items()):
            found.setdefault(round_, {}).setdefault(shape, {}).setdefault(kind, {})[outcome] = times
        return found

    return {
        "planted": group(report.planted),
        "untouched": group(report.untouched),
        "made_up": sum(report.made_up.values()),
    }


def problems(report: Report, before: dict[str, Any]) -> list[str]:
    """What may never happen, and what happens more often than it did before."""
    found = [f"{times} times {one}" for one, times in Counter(report.missed).items()]
    found += [
        f"{times} times {one}"
        for one, times in Counter(report.false).items()
        if not one.startswith("unsure") or one.rpartition(", ")[2] not in QUESTIONS
    ]
    now = as_json(report)
    for part, better in (("planted", "certain"), ("untouched", "matched")):
        for round_, shapes in before[part].items():
            for shape, kinds in shapes.items():
                for kind, old in kinds.items():
                    new = now[part].get(round_, {}).get(shape, {}).get(kind, {})
                    fewer = sum(new.values()) < sum(old.values())
                    if fewer or new.get(better, 0) < old.get(better, 0):
                        found.append(f"{round_}, {shape}, {kind}: was {old}, is {new}")
    return found


def tables(report: Report) -> dict[str, str]:
    first, second = ROUNDS

    def number(counter: Counter[Any], *outcomes: str, **only: str | None) -> str:
        return str(
            sum(
                times
                for (round_, shape, kind, outcome), times in counter.items()
                if outcome in outcomes
                and only.get("round_") in (None, round_)
                and only.get("shape") in (None, shape)
                and only.get("kind") in (None, kind)
            )
        )

    def draw(heads: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
        lines = [heads, ["---"] * len(heads), *rows]
        return "\n".join("| " + " | ".join(line) + " |" for line in lines)

    planted, untouched = report.planted, report.untouched
    kinds = list(dict.fromkeys(kind for _, _, kind, _ in sorted(planted)))
    same = list(dict.fromkeys(kind for _, _, kind, _ in sorted(untouched)))
    return {
        "totals": draw(
            ["Values", "The other file is", "Planted", "Certain", "Unsure",
             "Couldn't be compared", "**Missed**"],
            (
                [round_, shape, number(planted, *OUTCOMES, round_=round_, shape=shape)]
                + [
                    number(planted, *some, round_=round_, shape=shape)
                    for some in (("certain",), ("unsure",), ("not_compared",), MISSED)
                ]
                for round_ in ROUNDS
                for shape in SHAPES
            ),
        ),
        "same_totals": draw(
            ["Values", "The other file is", "Equal invoices", "Matched", "Unsure",
             "**Different or missing**"],
            (
                [round_, shape, number(untouched, "matched", "unsure", "false", round_=round_,
                                       shape=shape)]
                + [
                    number(untouched, one, round_=round_, shape=shape)
                    for one in ("matched", "unsure", "false")
                ]
                for round_ in ROUNDS
                for shape in SHAPES
            ),
        ),
        "planted": draw(
            ["What", "Where", "Planted", "Certain", "Unsure", "Certain, some not confirmed",
             "Unsure, some not confirmed", "Couldn't be compared", "Missed"],
            (
                [
                    kind,
                    number(planted, *OUTCOMES, kind=kind),
                    number(planted, "certain", round_=first, kind=kind),
                    number(planted, "unsure", round_=first, kind=kind),
                    number(planted, "certain", round_=second, kind=kind),
                    number(planted, "unsure", round_=second, kind=kind),
                    number(planted, "not_compared", kind=kind),
                    number(planted, *MISSED, kind=kind),
                ]
                for kind in kinds
            ),
        ),
        "same": draw(
            ["What", "Equal invoices", "Matched", "Unsure", "Matched, some not confirmed",
             "Unsure, some not confirmed", "Different or missing"],
            (
                [
                    kind,
                    number(untouched, "matched", "unsure", "false", kind=kind),
                    number(untouched, "matched", round_=first, kind=kind),
                    number(untouched, "unsure", round_=first, kind=kind),
                    number(untouched, "matched", round_=second, kind=kind),
                    number(untouched, "unsure", round_=second, kind=kind),
                    number(untouched, "false", kind=kind),
                ]
                for kind in same
            ),
        ),
        "questions": draw(
            ["What", "Equal invoices", "Unsure", "Why"],
            (
                [
                    kind,
                    number(untouched, "matched", "unsure", "false", round_=first, kind=kind),
                    number(untouched, "unsure", round_=first, kind=kind),
                    QUESTIONS.get(kind, "**A mistake**"),
                ]
                for kind in same
                if number(untouched, "unsure", round_=first, kind=kind) != "0"
            ),
        ),
        "made_up": str(sum(report.made_up.values())),
    }  # fmt: skip


def main() -> None:
    report = measure()
    shown = tables(report)
    print("\n\n".join(shown.values()))
    for one in [*report.missed, *report.false]:
        print("LOOK AT", one)
    if "--save" in sys.argv:
        SAVED.write_text(json.dumps(as_json(report), indent=1) + "\n")
        text = (FOLDER / "REPORT.template.md").read_text()
        (FOLDER / "REPORT.md").write_text(text.format(**shown))


if __name__ == "__main__":
    main()
