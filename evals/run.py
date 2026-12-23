"""Reads the labelled files with the live AI and scores them. evals/README.md explains how."""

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

from app.extraction import gemini
from app.extraction.interpret import interpret
from app.extraction.reply import PageReply
from app.files import pdf
from app.files.page import PageContent
from app.schema.result import DocumentResult
from app.settings import ROOT

RUNS = ROOT / "evals" / "runs"
# Every reply is kept, so the same page with the same prompt is never asked about twice.
REPLIES = RUNS / "replies"

# Google's free limit is 15 requests a minute.
SECONDS_APART = 4.1
# The same waits as the live system, then stop: a busy AI says nothing about how well it reads.
WAITS = (2, 15, 60)

NO_TEXT = "This page is a scan or a picture, which can't be read yet"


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
        for number in range(1, pdf.count_pages(one.path) + 1):
            content = pdf.read_page(one.path, number)
            sent = gemini.build(content.text, content.image) if content.text.strip() else None
            pages.append(Page(one, number, content, sent))
    return pages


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
        kept = {"model": gemini.MODEL, "prompt": gemini.PROMPT, **asdict(answer)}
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


def score_pages(name: str, commit: str, pages: Sequence[Page]) -> Run:
    """Score from the saved replies alone."""
    invoices: dict[str, list[Any]] = {page.file.file: [] for page in pages}
    texts: dict[str, dict[int, Any]] = {page.file.file: {} for page in pages}
    unread = []
    tokens: Counter[str] = Counter()
    for page in pages:
        file = page.file.file
        texts[file][page.number] = ("digital", page.content.text)
        reply = json.loads(page.saved.read_text()) if page.request else {"problem": NO_TEXT}
        tokens.update({key: reply.get(key) or 0 for key in ("input_tokens", "output_tokens")})
        if reply["problem"]:
            unread.append(f"{file} page {page.number}: {reply['problem']}")
            continue
        found = PageReply.model_validate_json(reply["text"])
        invoices[file] += interpret(found, page.content.words, page.number)
    return Run(
        set=name,
        date=datetime.now(UTC).date().isoformat(),
        commit=commit,
        model=gemini.MODEL,
        prompt=gemini.PROMPT,
        pages=len(pages),
        input_tokens=tokens["input_tokens"],
        output_tokens=tokens["output_tokens"],
        unread=unread,
        scores={
            page.file.file: score(
                page.file.label(),
                DocumentResult(schema_version=1, invoices=tuple(invoices[page.file.file])),
                cast(Pages, texts[page.file.file]),
            )
            for page in pages
            if page.number == 1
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
    # Scans, photos and spreadsheets can't be read yet.
    pages = read([one for one in files(cast(Set, words[0])) if one.kind == "digital"])
    try:
        asked = ask_missing(pages)
    except Stopped as reason:
        left = sum(bool(page.request) and not page.saved.exists() for page in pages)
        raise SystemExit(
            f"Stopped: {reason}. {left} pages are left, and nothing is scored yet. "
            "Run the same command later to go on."
        ) from None
    run = score_pages(words[0], commit, pages)
    print(run)
    print(f"\n{asked} AI calls. Saved in {save(run).relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
