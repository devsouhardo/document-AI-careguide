"""Reads the labelled files with the live AI and scores them. evals/README.md explains how."""

import base64
import hashlib
import json
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any, cast, get_args

from evals.files import LabelledFile, Set, files
from evals.score import Pages, Score, score, summarize

from app.extraction import gemini, tables
from app.extraction.assemble import ReadPage, assemble
from app.extraction.reply import PageReply
from app.files import inspect, ocr, route, sheets
from app.files.page import PageContent
from app.schema.result import DocumentResult
from app.settings import ROOT

RUNS = ROOT / "evals" / "runs"
# Every reply is kept, so the same page with the same prompt is never asked about twice.
REPLIES = RUNS / "replies"
# What OCR read, kept for the same reason.
OCR = RUNS / "ocr"

# Google's free limit is 15 requests a minute.
SECONDS_APART = 4.1
# The same waits as the live system, then stop: a busy AI says nothing about how well it reads.
WAITS = (2, 15, 60)

NO_TEXT = "This page is empty"
KINDS = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".xlsx": sheets.XLSX}


class Stopped(Exception):
    """The AI can't go on now. What it already answered is saved."""


@dataclass(frozen=True)
class Page:
    file: LabelledFile
    number: int
    content: PageContent
    # None when the page has no text to send.
    request: dict[str, Any] | None

    @property
    def prompt(self) -> str:
        return gemini.PROMPT if self.content.source == "digital" else gemini.SCAN_PROMPT

    @property
    def saved(self) -> Path:
        assert self.request  # noqa: S101 - only pages that are sent have a reply
        return REPLIES / f"{gemini.fingerprint(self.request)}.json"


@dataclass(frozen=True)
class Run:
    """One scored run, as saved in evals/runs."""

    set: str
    date: str
    # The code that made this score. The prompt and model are named in it too.
    commit: str
    model: str
    prompt: str
    pages: int
    input_tokens: int
    output_tokens: int
    # Pages that gave nothing, and why. Their values count as missed.
    unread: list[str]
    scores: dict[str, list[Score]] = field(repr=False)

    def __str__(self) -> str:
        rows = [f"{self.set}, {self.date}, commit {self.commit[:7]}, {self.model}, {self.prompt}"]
        rows += [f"  not read: {page}" for page in self.unread]
        return "\n".join([*rows, "", str(summarize(self.scores))])


def read(chosen: Sequence[LabelledFile]) -> list[Page]:
    pages = []
    for one in chosen:
        kind = KINDS[one.path.suffix]
        for number in range(1, (inspect.inspect(one.path, kind) or 0) + 1):
            content = inspect.read_page(one.path, kind, number)
            if route.choose(content).source == "ocr":
                content = scan(content)
            text = content.text if content.source == "digital" else None
            sent = gemini.build(text, content.image) if content.text.strip() else None
            pages.append(Page(one, number, content, sent))
    return pages


def scan(page: PageContent) -> PageContent:
    """The page with OCR's words. A picture that was read before is not sent again."""
    path = OCR / f"{hashlib.sha256(ocr.VERSION.encode() + page.image).hexdigest()}.json"
    if path.exists():
        saved = json.loads(path.read_text())
        # Only a straightened page got a new picture.
        picture = saved.pop("image")
        image = base64.b64decode(picture) if picture else page.image
        return PageContent.model_validate(saved | {"image": image})
    found = ocr.understand(ocr.ask(page.image), page)
    whole = found.model_dump(mode="json", exclude={"image"})
    changed = found.image != page.image
    whole["image"] = base64.b64encode(found.image).decode() if changed else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(whole, ensure_ascii=False) + "\n")
    return found


def ask_missing(pages: Sequence[Page], sleep: Callable[[float], None] = time.sleep) -> int:
    """Ask about every page without a saved reply. Each reply is saved as soon as it arrives."""
    missing = {page.saved: page for page in pages if page.request and not page.saved.exists()}
    turn = Lock()

    def ask(page: Page) -> None:
        assert page.request  # noqa: S101 - filtered above
        for wait in (*WAITS, None):
            with turn:
                sleep(SECONDS_APART)
            answer = gemini.ask(page.request)
            if not answer.retry or wait is None:
                break
            sleep(wait)
        # A request that failed cost no tokens. A page the AI read and refused did, so it counts.
        if answer.outcome == "error" and (answer.retry or not answer.input_tokens):
            raise Stopped(answer.problem)
        kept = {"model": gemini.MODEL, "prompt": page.prompt, **asdict(answer)}
        page.saved.parent.mkdir(parents=True, exist_ok=True)
        half = page.saved.with_suffix(".part")
        half.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n")
        half.replace(page.saved)

    with ThreadPoolExecutor(4) as pool:
        waiting = [pool.submit(ask, page) for page in missing.values()]
        try:
            for one in waiting:
                one.result()
        except Stopped:
            pool.shutdown(cancel_futures=True)
            raise
    return len(missing)


def read_sheets(one: LabelledFile) -> tuple[DocumentResult, str]:
    """The invoices in a spreadsheet, which needs no AI, and its text."""
    book = sheets.read(one.path, KINDS[one.path.suffix])
    text = "\n".join(cell.text for sheet in book for cell in sheet.cells.values())
    return tables.read(book, {})[0], text


def results_of(pages: Sequence[Page]) -> dict[str, DocumentResult]:
    """What the system makes of each file, from the saved replies alone."""
    found: dict[str, list[ReadPage]] = {page.file.file: [] for page in pages}
    for page in pages:
        reply = json.loads(page.saved.read_text()) if page.request else {"problem": NO_TEXT}
        if not reply["problem"]:
            copied = PageReply.model_validate_json(reply["text"])
            found[page.file.file].append(
                ReadPage(page.number, page.content.text, page.content.words, copied)
            )
    return {file: assemble(read) for file, read in found.items()}


def score_pages(
    name: str, commit: str, pages: Sequence[Page], spreadsheets: Sequence[LabelledFile] = ()
) -> Run:
    """Score from the saved replies alone."""
    texts: dict[str, dict[int, Any]] = {page.file.file: {} for page in pages}
    labels = {page.file.file: page.file for page in pages} | {one.file: one for one in spreadsheets}
    results = results_of(pages)
    for one in spreadsheets:
        results[one.file], text = read_sheets(one)
        texts[one.file] = {1: ("digital", text)}
    unread = []
    tokens: Counter[str] = Counter()
    for page in pages:
        file = page.file.file
        texts[file][page.number] = (page.content.source, page.content.text)
        reply = json.loads(page.saved.read_text()) if page.request else {"problem": NO_TEXT}
        tokens.update({key: reply.get(key) or 0 for key in ("input_tokens", "output_tokens")})
        if reply["problem"]:
            unread.append(f"{file} page {page.number}: {reply['problem']}")
    return Run(
        set=name,
        date=datetime.now(UTC).date().isoformat(),
        commit=commit,
        model=gemini.MODEL,
        prompt=f"{gemini.PROMPT}, {gemini.SCAN_PROMPT}",
        pages=len(pages),
        input_tokens=tokens["input_tokens"],
        output_tokens=tokens["output_tokens"],
        unread=unread,
        scores={
            file: score(one.label(), results[file], cast(Pages, texts[file]))
            for file, one in labels.items()
        },
    )


def save(run: Run) -> Path:
    whole = asdict(run)
    if run.set == "unseen":
        # Nobody may learn from a mistake here, so what the values were isn't kept.
        for one in (one for scores in whole["scores"].values() for one in scores):
            del one["label"], one["found"]
    path = RUNS / f"{run.date}-{run.set}-{run.commit[:7]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(whole, indent=1, ensure_ascii=False, default=str) + "\n")
    return path


def load(path: Path) -> Run:
    whole = json.loads(path.read_text())
    scores = {file: [Score(**one) for one in rows] for file, rows in whole.pop("scores").items()}
    return Run(**whole, scores=scores)


def compare(before: Run, after: Run) -> str:
    """Both scores over the files they share, then every value that changed."""
    shared = before.scores.keys() & after.scores.keys()
    rows = []
    if alone := sorted(before.scores.keys() ^ after.scores.keys()):
        rows += [f"Left out, because only one run has them: {', '.join(alone)}", ""]
    for title, run in (("BEFORE", before), ("AFTER", after)):
        kept = {file: run.scores[file] for file in shared}
        rows += [f"{title}: {Run(**{**vars(run), 'scores': kept})}", ""]
    if "unseen" in (before.set, after.set):
        return "\n".join([*rows, "Changed values aren't shown for unseen files."])
    changes = [
        f"  {file}  {name}: {_words(old)} -> {_words(new)}"
        for file in sorted(shared)
        for name, old, new in _changes(before.scores[file], after.scores[file])
    ]
    return "\n".join([*rows, f"{len(changes)} values changed", *changes])


def _changes(
    before: Sequence[Score], after: Sequence[Score]
) -> Iterator[tuple[str, Score | None, Score | None]]:
    old, new = _by_label(before), _by_label(after)
    for key in dict.fromkeys([*old, *new]):
        was, now = old.get(key), new.get(key)
        if _words(was) != _words(now):
            yield key[0], was, now


def _by_label(scores: Sequence[Score]) -> Mapping[tuple[str, str, int], Score]:
    """The same printed value has the same key in every run, wherever the run put it."""
    seen: Counter[tuple[str, str]] = Counter()
    keyed = {}
    for one in scores:
        name = (one.field, str(one.label))
        seen[name] += 1
        keyed[*name, seen[name]] = one
    return keyed


def _words(one: Score | None) -> str:
    if one is None:
        return "nothing"
    flag = ", flagged" if one.flagged else ""
    return f"{one.outcome}{flag} ({one.found}, printed {one.label})"


def current_commit() -> str:
    """The commit that is checked out. Refuses unsaved changes, which no commit describes."""

    def git(*words: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", *words],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    if git("status", "--porcelain", "--", "api", "evals", "fixtures", ":!evals/runs"):
        raise SystemExit("Commit your changes first, so the score can name the code that made it.")
    return git("rev-parse", "HEAD")


def main(words: Sequence[str]) -> None:
    if words[:1] == ["compare"] and len(words) == 3:
        print(compare(load(Path(words[1])), load(Path(words[2]))))
        return
    if len(words) != 1 or words[0] not in get_args(Set.__value__):
        raise SystemExit("Usage: make eval SET=tuning, or make eval-compare BEFORE=... AFTER=...")
    commit = current_commit()
    chosen = files(cast(Set, words[0]))
    spreadsheets = [one for one in chosen if one.kind == "spreadsheet"]
    pages = read([one for one in chosen if one.kind != "spreadsheet"])
    try:
        asked = ask_missing(pages)
    except Stopped as reason:
        left = sum(bool(page.request) and not page.saved.exists() for page in pages)
        raise SystemExit(
            f"Stopped: {reason}. {left} pages are left, and nothing is scored yet. "
            "Run the same command later to go on."
        ) from None
    run = score_pages(words[0], commit, pages, spreadsheets)
    print(run)
    print(f"\n{asked} AI calls. Saved in {save(run).relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
