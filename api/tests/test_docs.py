"""The documentation points at things that exist, and its diagram names the worker's real tasks."""

import re
from pathlib import Path

import pytest

from app.settings import ROOT
from app.worker import STEPS

PAGES = sorted(
    path
    for path in [ROOT / "README.md", *ROOT.glob("docs/*.md"), *ROOT.glob("evals/**/*.md")]
    # A template's links are filled in when its report is written.
    if ".template." not in path.name
)
FENCED = re.compile(r"^```.*?^```", re.M | re.S)


def anchors(page: Path) -> set[str]:
    """The names GitHub gives the headings of a page."""
    headings = re.findall(r"^#+ (.+)$", FENCED.sub("", page.read_text()), re.M)
    names = set()
    for heading in headings:
        text = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", heading).lower()
        name = re.sub(r"[^\w\- ]", "", text).replace(" ", "-")
        names.add(name if name not in names else f"{name}-1")
    return names


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_every_link_leads_somewhere(page: Path) -> None:
    broken = []
    text = FENCED.sub("", page.read_text())
    pictures = re.findall(r'\b(?:src|srcset)="([^"]+)"', text)
    for link in re.findall(r"\]\(([^)\s]+)\)", text) + pictures:
        if re.match(r"[a-z]+:", link):
            continue
        name, _, anchor = link.partition("#")
        target = (page.parent / name).resolve() if name else page
        if not target.exists() or (anchor and anchor not in anchors(target)):
            broken.append(link)
    assert not broken


def test_every_test_that_the_docs_name_exists() -> None:
    code = "".join(path.read_text() for path in (ROOT / "api" / "tests").rglob("*.py"))
    named = {name for page in PAGES for name in re.findall(r"`(test_\w+)`", page.read_text())}
    assert named
    assert {name for name in named if f"def {name}(" not in code} == set()


def test_the_diagram_of_a_file_has_every_task_of_the_worker() -> None:
    diagram = (ROOT / "docs" / "images" / "tasks.svg").read_text()
    assert set(re.findall(r">([a-z]+(?:_[a-z]+)+)</text>", diagram)) == set(STEPS)


def test_the_picture_of_the_schema_has_every_table() -> None:
    picture = (ROOT / "docs" / "images" / "schema.svg").read_text()
    tables = re.findall(r"^    (\w+) \{$", (ROOT / "docs" / "database.md").read_text(), re.M)
    assert sorted(re.findall(r'data-table="(\w+)"', picture)) == sorted(tables)
