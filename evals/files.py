"""The labelled files, in two sets that share nothing. evals/data/SOURCES.md explains them."""

import csv
import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from evals.score import Label

from app.schema.result import DocumentResult
from app.settings import ROOT

type Set = Literal["tuning", "unseen"]

DATA = ROOT / "evals" / "data"


@dataclass(frozen=True)
class LabelledFile:
    set: str
    file: str
    # Files from the same template or shop share a layout.
    layout: str
    kind: str
    real: str
    source: str
    original: str

    @property
    def path(self) -> Path:
        return ROOT / self.file

    @property
    def label_path(self) -> Path:
        ending = ".answers.json" if self.file.startswith("fixtures/") else ".label.json"
        return self.path.with_name(self.path.name + ending)

    def label(self) -> Label:
        saved = self.label_path.read_bytes()
        if self.file.startswith("fixtures/"):
            return Label.from_result(DocumentResult.model_validate_json(saved))
        return Label.model_validate(json.loads(saved))


def every_file() -> list[LabelledFile]:
    with (DATA / "files.csv").open(newline="") as rows:
        return [LabelledFile(**row) for row in csv.DictReader(rows)]


def files(name: Set) -> list[LabelledFile]:
    return [one for one in every_file() if one.set == name]


def shared(everything: Iterable[LabelledFile]) -> set[str]:
    """Layouts and file contents that appear in both sets. Must be empty."""
    seen: dict[str, set[str]] = {}
    for one in everything:
        for key in (f"layout {one.layout}", f"content {fingerprint(one.path)}"):
            seen.setdefault(key, set()).add(one.set)
    return {key for key, sets in seen.items() if len(sets) > 1}


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock() -> str:
    """One line for each unseen file and label, so that no later change goes unnoticed."""
    paths = sorted(path for one in files("unseen") for path in (one.path, one.label_path))
    return "".join(f"{fingerprint(path)}  {path.relative_to(DATA)}\n" for path in paths)
