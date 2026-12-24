"""Puts the numbers of the saved runs into evals/report.md. `make report` starts it."""

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

from evals.run import RUNS
from evals.score import HEADER, LINE, Score, Share, share

from app.settings import ROOT

EVALS = ROOT / "evals"
TEMPLATE, REPORT = EVALS / "final/report.template.md", EVALS / "report.md"
KINDS = {"digital": "Digital PDF", "scan": "Scan", "photo": "Photo", "spreadsheet": "Spreadsheet"}
FIELDS = (*HEADER, "line_items", *(f"line_items.{name}" for name in LINE))

type File = Mapping[str, Any]


def newest() -> Path:
    return max(RUNS.glob("final-*.json"), key=lambda path: path.name)


def scores(file: File) -> list[Score]:
    return [Score(**one) for one in file["scores"]]


def count(files: Iterable[File], part: Callable[[Score], bool], whole: Any = None) -> Share:
    """How many values, with a range that knows that mistakes come together in files."""
    pairs = []
    for file in files:
        rows = [one for one in scores(file) if whole is None or whole(one)]
        pairs.append((sum(map(part, rows)), len(rows)))
    return share(pairs)


def short(one: Share) -> str:
    return f"{one.part} of {one.whole} ({one.part / one.whole:.0%})" if one.whole else "none"


def ranged(files: Sequence[File], part: Callable[[Score], bool], whole: Any = None) -> str:
    """With a range, which a single file can't have."""
    one = count(files, part, whole)
    if len(files) == 1 or not one.whole:
        return short(one)
    return f"{short(one)}, {one.low:.0%} to {one.high:.0%}"


def right(one: Score) -> bool:
    return one.outcome == "right"


def table(head: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def promises(run: Mapping[str, Any]) -> str:
    """What the evaluation had to show, and whether it did."""
    files = run["files"]
    invented = sum(one.outcome == "invented" for file in files for one in scores(file))
    trapped = sum(silent(file) for file in files if file["set"] == "trap")
    lost = sum(file["corrections"]["lost"] for file in files)
    return table(
        ["Promise", "Result", ""],
        [
            [name, "Kept" if not number else "**Not kept**", f"{number} {what}"]
            for name, number, what in (
                ("No invented values", invented, "invented"),
                ("No silent errors in the trap files", trapped, "silent errors"),
                ("No lost corrections", lost, "lost"),
            )
        ],
    )


def summary(files: Sequence[File]) -> str:
    """The numbers that decide whether anyone should use this, with every miss."""
    quiet = [one for file in files for one in scores(file) if one.silent]
    made_up = [one for file in files for one in scores(file) if one.outcome == "invented"]
    photos = [file for file in files if file["kind"] == "photo"]
    totals = count(photos, right, lambda one: one.field == "total")
    return "\n".join(
        [
            f"- **{len(quiet)} silent error** among the values that nobody was asked to check: "
            f"{ranged(files, lambda s: s.silent, lambda s: not s.flagged)}.",
            f"- **{len(made_up)} invented value.** A person was asked about "
            f"{sum(one.flagged for one in made_up)} of {len(made_up)}.",
            f"- **{ranged(files, right)}** of the values were right.",
            f"- **{ranged(files, lambda s: s.flagged)}** were sent to a person, most of them "
            f"right: {short(count(files, right, lambda s: s.flagged))}.",
            f"- On photos of receipts, {short(totals)} of the totals were right.",
        ]
    )


def others() -> dict[str, str]:
    """The latest saved results of the other evals. The rest stands in the template."""

    def saved(name: str) -> Any:
        return json.loads((EVALS / name).read_text())

    pairs = [
        pair for kind in saved("planted/counts.json")["kinds"].values() for pair in kind.values()
    ]
    groups = saved("grouping/counts.json").values()
    wrong = sum(one["invoices"] - one["right"] for one in groups)
    changes: Counter[str] = Counter()
    for values in saved("comparisons/counts.json")["planted"].values():
        for against in values.values():
            for counts in against.values():
                changes.update(counts)
    return {
        "planted": f"{sum(a for a, _ in pairs):,} of {sum(b for _, b in pairs):,} are noticed",
        "grouping": f"{wrong} of {sum(one['invoices'] for one in groups):,} invoices were grouped "
        f"wrongly, and {sum(one['not_flagged'] for one in groups)} of those weren't flagged",
        "comparisons": f"{changes['missed']} of {sum(changes.values()):,} changes were missed. "
        f"{changes['certain']:,} were reported as certain and {changes['unsure']:,} as unsure. "
        f"{changes['not_compared']:,} couldn't be compared, because the other file has no such "
        "column, and the answer says so",
    }  # fmt: skip


def fine(file: File) -> bool:
    """Read to the end, every page of it."""
    return bool(file["status"] == "done" and not file["pages_failed"])


def silent(file: File) -> int:
    return sum(one.silent for one in scores(file))


def wrong(file: File) -> int:
    return sum(not right(one) for one in scores(file))


def success(files: Sequence[File]) -> str:
    one = share([(fine(file) and not silent(file), 1) for file in files])
    return short(one) + (f", {one.low:.0%} to {one.high:.0%}" if len(files) > 1 else "")


def tables(run: Mapping[str, Any]) -> dict[str, str]:
    unseen = [file for file in run["files"] if file["set"] == "unseen"]
    traps = [file for file in run["files"] if file["set"] == "trap"]
    kinds = {
        name: [file for file in unseen if file["kind"] == kind] for kind, name in KINDS.items()
    }
    groups = {**kinds, "**All**": unseen}
    lines = {f"line_items.{name}" for name in LINE} | {"line_items"}

    def of_line(one: Score) -> bool:
        return one.field in lines

    def of_header(one: Score) -> bool:
        return one.field not in lines

    every = [(file, one) for file in run["files"] for one in scores(file) if one.silent]
    fixed: Counter[str] = Counter()
    for file in run["files"]:
        fixed.update(file["corrections"])
    return {
        "short": summary(unseen),
        "promises": promises(run),
        **others(),
        "commit": run["commit"][:7],
        "date": run["date"],
        "values": table(
            ["", "Files", "Values", "Right", "**Silent errors**, of the unflagged",
             "Sent to review", "Invented", "Invented silently"],
            (
                [
                    name,
                    len(files),
                    sum(len(file["scores"]) for file in files),
                    ranged(files, right),
                    ranged(files, lambda s: s.silent, lambda s: not s.flagged),
                    ranged(files, lambda s: s.flagged),
                    count(files, lambda s: s.outcome == "invented").part,
                    count(files, lambda s: s.outcome == "invented" and s.silent).part,
                ]
                for name, files in groups.items()
            ),
        ),
        "silent": table(
            ["Kind of file", "File", "Field", "What happened", "First step that lost it"],
            (
                [file["kind"], f"`{Path(file['file']).name}`", f"`{one.field}`", one.outcome,
                 one.cause]
                for file, one in every
            ),
        )
        if every
        else "There were none.",
        "causes": table(
            ["First step that lost the value", "Mistakes", "Flagged", "Silent"],
            (
                [cause, len(rows), sum(s.flagged for s in rows), sum(s.silent for s in rows)]
                for cause, rows in _causes(unseen).items()
            ),
        ),
        "fields": table(
            ["Field, right values", *groups],
            (
                [f"`{field}`"]
                + [
                    short(count(files, right, lambda s, field=field: s.field == field))
                    for files in groups.values()
                ]
                for field in FIELDS
                if any(one.field == field for file in unseen for one in scores(file))
            ),
        ),
        "parts": table(
            ["Right values", *groups],
            [
                ["The invoice's own fields"]
                + [ranged(files, right, of_header) for files in groups.values()],
                ["Line items"]
                + [ranged(files, right, of_line) for files in groups.values()],
            ],
        ),
        "documents": table(
            ["", "Files", "Read to the end", "Failed or partly done", "**Success**",
             "Everything right", "Nothing to ask"],
            (
                [
                    name,
                    len(files),
                    sum(map(fine, files)),
                    sum(not fine(file) for file in files),
                    success(files),
                    sum(fine(file) and not wrong(file) for file in files),
                    sum(fine(file) and not file["questions"] for file in files),
                ]
                for name, files in groups.items()
            ),
        ),
        "times": table(
            ["", "Files", "Pages", "Usual time", "Slowest"],
            (
                [
                    name,
                    len(files),
                    sum(file["pages"] for file in files),
                    f"{median(file['seconds'] for file in files):.0f} s",
                    f"{max(file['seconds'] for file in files):.0f} s",
                ]
                for name, files in groups.items()
            ),
        ),
        "traps": table(
            ["Trap file", "Values", "Right", "Sent to review", "Silent errors", "Invented"],
            (
                [
                    f"`{Path(file['file']).name}`",
                    len(file["scores"]),
                    count([file], right).part,
                    count([file], lambda s: s.flagged).part,
                    silent(file),
                    count([file], lambda s: s.outcome == "invented").part,
                ]
                for file in traps
            ),
        ),
        "corrections": table(
            ["Corrections made", "Kept in place", "Shown to the person as lost", "**Lost**"],
            [[fixed["made"], fixed["kept"], fixed["shown_as_lost"], fixed["lost"]]],
        ),
        "requests": table(
            ["Service", "Answers"],
            (
                [name, ", ".join(f"{number} {how}" for how, number in counts.items())]
                for name, counts in run["requests"].items()
            ),
        ),
        "tries": str(sum(file["failed_tries"] for file in run["files"])),
        "given_up": str(sum(file["events"].get("reread_given_up", 0) for file in run["files"])),
        "questions": str(sum(file["questions"] for file in unseen)),
    }  # fmt: skip


def _causes(files: Iterable[File]) -> dict[str, list[Score]]:
    found: dict[str, list[Score]] = {}
    for file in files:
        for one in scores(file):
            if not right(one):
                found.setdefault(str(one.cause), []).append(one)
    return dict(sorted(found.items(), key=lambda pair: -len(pair[1])))


def render(path: Path) -> str:
    parts = tables(json.loads(path.read_text()))
    return TEMPLATE.read_text().format(**parts, run=path.name)


if __name__ == "__main__":
    REPORT.write_text(render(newest()))
