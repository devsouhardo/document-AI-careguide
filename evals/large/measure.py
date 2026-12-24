"""Puts one file of 1,000 pages through the whole system, with a stand-in for Gemini.

    make large              1,000 pages with real delays and limits. Takes over an hour
    make large PAGES=60 SPEED=20    a rehearsal of a minute or two, which saves nothing

README.md explains what is real here and what isn't.
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from collections import defaultdict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from statistics import median
from typing import Any
from uuid import UUID

import psycopg
import pypdfium2
from evals.large.stand_in import SPEED, claim, misread
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from app.db.migrate import migrate
from app.documents import progress
from app.extraction.gemini import MODEL
from app.jobs.queue import CLAIM, EMBED
from app.settings import ROOT, get_settings

FOLDER = ROOT / "evals/large"
FILE = ROOT / "fixtures/long-1000.pdf"
SAVED, REPORT = FOLDER / "results.json", FOLDER / "REPORT.md"
IMAGE, DATABASE, PERSON = "careguide-large", "careguide_large", "large"
API, SITE = "http://localhost:8100", "http://localhost:3100"
WHOLE = 1000
# The live worker's machine, from .github/workflows/deploy.yml.
WORKER = ["--memory", "1g", "--memory-swap", "1g", "--cpus", "1"]
SERVER = ["--memory", "512m", "--memory-swap", "512m", "--cpus", "1"]
# From asking Cloud Run for a new worker to its first line. An estimate.
START = 20.0
# The worker is killed once this share of the pages has a reading.
KILLED_AT = 0.4
HEADER = ("invoice_number", "invoice_date", "supplier", "customer", "currency")
AMOUNTS = ("subtotal", "tax", "total")
LINE = ("description", "quantity", "unit_price", "amount")

type Db = psycopg.Connection[dict[str, Any]]


def main() -> None:
    pages, speed = int(os.environ.get("PAGES") or WHOLE), SPEED
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        work.chmod(0o755)
        file = prepare(work, pages)
        url = fresh_database()
        run("docker", "build", "--quiet", "--tag", IMAGE, str(ROOT / "api"))
        start = containers(work, url, pages, speed)
        with (
            running(start("api", SERVER)) as server,
            psycopg.connect(url, autocommit=True, row_factory=dict_row) as db,
        ):
            wait_for_api()
            began = time.monotonic()
            document = upload(file)
            uploaded = time.monotonic() - began
            watch = Watch(db, document, pages, speed)
            watch.until_done(start)
            watch.api_peak = memory(server, "memory.peak")
            found: dict[str, Any] = report(db, document, watch) | {
                "pages": pages,
                "speed": speed,
                "upload_seconds": round(uploaded, 1),
                "commit": run("git", "rev-parse", "HEAD"),
                "ran_at": datetime.now(UTC).isoformat(timespec="minutes"),
                "review": review(work, document),
            }
            found["memory"]["api_peak_with_review_mb"] = mb(memory(server, "memory.peak"))
    print(json.dumps(found, indent=1))
    if pages == WHOLE and speed == 1:
        SAVED.write_text(json.dumps(found, indent=1) + "\n")
        REPORT.write_text(written(found))


def run(*command: str, **more: Any) -> str:
    done: subprocess.CompletedProcess[str] = subprocess.run(  # noqa: S603 - only the commands in this file
        command, check=True, text=True, stdout=subprocess.PIPE, **more
    )
    return done.stdout.strip()


def prepare(work: Path, pages: int) -> Path:
    """The file, and what the stand-in says about each page: exactly what is printed there."""
    file = work / FILE.name
    if pages == WHOLE:
        file.write_bytes(FILE.read_bytes())
    else:
        with pypdfium2.PdfDocument(FILE) as whole, pypdfium2.PdfDocument.new() as part:
            part.import_pages(whole, range(pages))
            part.save(file)
    answers = json.loads(Path(f"{FILE}.answers.json").read_text())["invoices"][:pages]
    replies = [{"invoices": [reply(one)]} for one in answers]
    (work / "replies.json").write_text(json.dumps(replies))
    return file


def reply(invoice: dict[str, Any]) -> dict[str, Any]:
    def cell(value: dict[str, Any]) -> dict[str, Any]:
        printed = value["printed"]
        return {"printed": printed, "why_empty": None if printed else "not_printed"}

    lines = invoice["line_items"]
    return {
        **{name: cell(invoice[name]) | {"label": invoice[name]["label"]}
           for name in (*HEADER, *AMOUNTS)},
        "columns": {name: lines[0][name]["label"] for name in LINE},
        "lines": [{name: cell(line[name]) for name in LINE} for line in lines],
    }  # fmt: skip


def fresh_database() -> str:
    server = get_settings().database_url
    with psycopg.connect(server, autocommit=True, connect_timeout=10) as db:
        db.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {DATABASE}")
    url = make_conninfo(server, dbname=DATABASE)
    migrate(url)
    return url


def containers(work: Path, url: str, pages: int, speed: float) -> Any:
    """How to start one container of the image that the live site runs."""
    settings = get_settings()
    # The real limits of a minute. Those of a day are lifted, or this would take a week.
    limits = {name: (int(most[0] * speed), 1_000_000) for name, most in settings.ai_limits.items()}
    environment = {
        "PYTHONPATH": "/srv/api:/srv",
        "PYTHONDONTWRITEBYTECODE": "1",
        "DATABASE_URL": url,
        "BUCKET": settings.bucket,
        "STORAGE_EMULATOR_URL": settings.storage_emulator_url or "",
        "SITE_ORIGIN": SITE,
        "CLERK_ISSUER": "https://clerk.example.com",
        "WORKER_JOB": "local",
        "GEMINI_API_KEY": "stand-in",
        "AI_LIMITS": json.dumps(limits),
        "PAGES_A_DAY_EACH": "1000000",
        "SPEED": str(speed),
        # One page that the AI never answers about, so that a failed page is part of the test.
        "HOPELESS": str(pages // 2),
    }

    def start(what: str, size: list[str]) -> str:
        return run(
            *("docker", "run", "--detach", "--network", "host", *size),
            *(part for name, value in environment.items() for part in ("--env", f"{name}={value}")),
            *("--volume", f"{ROOT / 'evals'}:/srv/evals:ro"),
            *("--volume", f"{ROOT / 'api/tests'}:/srv/api/tests:ro"),
            *("--volume", f"{work}:/work:ro"),
            *(IMAGE, "python", "-m", "evals.large.stand_in", what),
        )

    return start


@contextmanager
def running(container: str) -> Iterator[str]:
    try:
        yield container
    except BaseException:
        print(run("docker", "logs", "--tail", "40", container, stderr=subprocess.STDOUT))
        raise
    finally:
        run("docker", "rm", "--force", container)


def ask(path: str, body: Any = None, method: str | None = None) -> Any:
    link = f"{API}/e2e/token?person={PERSON}"
    with urllib.request.urlopen(link, timeout=30) as answer:  # noqa: S310 - only this machine
        token = json.load(answer)
    request = urllib.request.Request(  # noqa: S310 - only this machine
        f"{API}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310
        return json.load(answer)


def wait_for_api() -> None:
    for _ in range(120):
        try:
            urllib.request.urlopen(f"{API}/health", timeout=2).close()  # noqa: S310
            return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError("The API didn't start")


def upload(file: Path) -> UUID:
    """The way the website does it: ask for a link, send the file to storage, say it is there."""
    data = file.read_bytes()
    new = {
        "filename": file.name,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    [begun] = ask("/documents", {"files": [new]})
    link = begun["upload"]
    request = urllib.request.Request(  # noqa: S310 - the storage on this machine
        link["url"], data=data, method="PUT", headers=link["headers"]
    )
    urllib.request.urlopen(request, timeout=120).close()  # noqa: S310
    ask(f"/documents/{begun['id']}/complete", method="POST")
    return UUID(begun["id"])


def memory(container: str, name: str) -> int:
    """Bytes, from Linux itself. `anon` is what the program holds. The rest is files that Linux
    keeps in memory only while there is room."""
    inside = "/sys/fs/cgroup"
    if name == "memory.peak":
        return int(run("docker", "exec", container, "cat", f"{inside}/memory.peak"))
    folder = Path(f"/sys/fs/cgroup/system.slice/docker-{container}.scope")
    found = re.search(r"^anon (\d+)$", (folder / "memory.stat").read_text(), re.MULTILINE)
    return int(found[1]) if found else 0


def mb(count: int) -> int:
    return round(count / 1024 / 1024)


class Watch:
    """Starts workers as Cloud Run does, ends one in the middle, and writes down what it sees."""

    def __init__(self, db: Db, document: UUID, pages: int, speed: float) -> None:
        self.db, self.document, self.pages, self.speed = db, document, pages, speed
        self.workers: list[dict[str, Any]] = []
        self.killed: dict[str, Any] | None = None
        # The most memory while each kind of task was running, alone or beside others.
        self.held: dict[str, int] = defaultdict(int)
        # When each task was taken, and the last time it was seen running.
        self.seen: dict[UUID, tuple[str, float, float]] = {}
        # Tasks of earlier workers. A killed one's still count as running until their claim ends.
        self.dead: set[UUID] = set()
        self.answers: dict[str, list[float]] = defaultdict(list)
        self.api_peak = 0
        self.began = time.monotonic()

    def until_done(self, start: Any) -> None:
        while self.unfinished():
            if self.workers:
                time.sleep(START / self.speed)
            with running(start("worker", WORKER)) as container:
                self.follow(container)

    def unfinished(self) -> bool:
        """The search's vectors come after the file itself, and belong to the work too."""
        row = self.db.execute(
            "SELECT 1 FROM jobs WHERE document_id = %s AND status IN ('waiting', 'running')",
            [self.document],
        ).fetchone()
        return row is not None

    def follow(self, container: str) -> None:
        self.dead = set(self.seen)
        started, most, peak, looked = time.monotonic(), 0, 0, 0.0
        while self.alive(container):
            now = time.monotonic()
            try:
                held = memory(container, "anon")
                peak = max(peak, memory(container, "memory.peak"))
            except OSError, subprocess.CalledProcessError:
                # It ended just now.
                break
            most = max(most, held)
            self.note(held, now)
            if now - looked > 10 / self.speed:
                looked = now
                self.time_api()
            if self.killed is None and self.done() >= self.pages * KILLED_AT:
                self.kill(container, now)
                break
            time.sleep(0.25)
        self.workers.append(
            {
                "minutes": round((time.monotonic() - started) / 60, 1),
                "held_mb": mb(most),
                "peak_mb": mb(peak),
                "out_of_memory": self.state(container)["OOMKilled"],
                "exit_code": self.state(container)["ExitCode"],
            }
        )
        print(f"Worker {len(self.workers)}: {self.workers[-1]}, pages read: {self.done()}")

    def kill(self, container: str, now: float) -> None:
        running_now = self.db.execute(
            "SELECT count(*) AS tasks FROM jobs WHERE status = 'running'"
        ).fetchone()
        run("docker", "kill", container)
        self.killed = {
            "after_minutes": round((now - self.began) / 60, 1),
            "pages_read": self.done(),
            "tasks_under_way": running_now["tasks"] if running_now else 0,
        }

    def note(self, held: int, now: float) -> None:
        for row in self.db.execute(
            "SELECT claim_id, kind, extract(epoch FROM now() - claimed_until + %s)::float AS age "
            "FROM jobs WHERE status = 'running' AND claimed_until > now()",
            [claim(CLAIM)],
        ):
            if row["claim_id"] in self.dead:
                continue
            self.held[row["kind"]] = max(self.held[row["kind"]], held)
            self.seen[row["claim_id"]] = (row["kind"], now - row["age"], now)

    def time_api(self) -> None:
        """What the open page of the file asks for while it is being read."""
        for name, path in (
            ("status", f"/documents/{self.document}/status"),
            ("list", "/documents"),
            ("results", f"/documents/{self.document}/results"),
        ):
            began = time.monotonic()
            ask(path)
            self.answers[name].append(time.monotonic() - began)

    def done(self) -> int:
        row = self.db.execute(
            "SELECT count(*) AS pages FROM jobs WHERE document_id = %s AND kind = 'extract_page' "
            "AND status IN ('done', 'failed')",
            [self.document],
        ).fetchone()
        return int(row["pages"]) if row else 0

    def state(self, container: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(
            run("docker", "inspect", "--format", "{{json .State}}", container)
        )
        return found

    def alive(self, container: str) -> bool:
        return bool(self.state(container)["Running"])


def written(found: dict[str, Any]) -> str:
    """The numbers of a run as the text of REPORT.md."""

    def table(head: list[str], rows: Iterable[Iterable[object]]) -> str:
        lines = [head, ["---"] * len(head), *rows]
        return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)

    outcomes = ", ".join(f"{number} {name}" for name, number in found["outcomes"].items())
    ends, killed, events = found["minutes"], found["killed"], found["events"]
    longest, website, wrong = found["longest_task_seconds"], found["review"], found["misread"]
    api, database, stored = found["api_seconds"], found["database"], found["storage"]
    stages = {
        "read_page": "Every page has its text and picture",
        "extract_page": "The AI has read every page",
        "check_result": "The doubtful pages are chosen",
        "reread_page": "They are read again by the second model",
        "check_again": "It is known what is still doubtful",
        "file_done": "**The file is done**, grouped, checked and saved",
        "search_ready": "The search by meaning knows it too",
    }
    return (
        (FOLDER / "REPORT.template.md")
        .read_text()
        .format(
            commit=found["commit"][:7],
            date=found["ran_at"][:10],
            api_peak=found["memory"]["api_peak_with_review_mb"],
            file=table(
                ["", ""],
                [
                    ["Pages", found["pages"]],
                    ["Pages without an outcome", found["without_outcome"]],
                    ["Outcomes", outcomes],
                    ["What the person is told", found["error"] or "Done"],
                    ["Invoices and lines", f"{found['invoices']} and {found['lines']}"],
                    ["Questions for a person", found["questions"]],
                    [
                        "Totals that the stand-in misread",
                        f"{wrong['pages']}, of which {wrong['confirmed_anyway']} were confirmed",
                    ],
                ],
            ),
            times=table(
                ["When", "Minutes"],
                [[text, ends[name]] for name, text in stages.items() if name in ends],
            ),
            workers=table(
                ["Worker", "Minutes", "Program, most MB", "With files, most MB", "How it ended"],
                [
                    [at, one["minutes"], one["held_mb"], one["peak_mb"], _end(one)]
                    for at, one in enumerate(found["workers"], start=1)
                ],
            ),
            killed=(
                f"The kill came after {killed['after_minutes']} minutes, with "
                f"{killed['pages_read']} pages read and {killed['tasks_under_way']} tasks "
                "under way. "
                f"Answers that were saved and still asked for again: {found['asked_twice']}."
            ),
            memory=table(
                ["Task", "Most MB", "Longest, seconds"],
                [
                    [f"`{name}`", held, longest[name]]
                    for name, held in found["memory"]["held_mb"].items()
                ],
            ),
            requests=table(["Model and answer", "Requests"], found["requests"].items()),
            retries=(
                f"{events.get('extract_page_retry', 0)} readings failed and were tried again, and "
                f"{events.get('extract_page_failed', 0)} page failed for good."
            ),
            sizes=table(
                ["", "MB"],
                [
                    ["Database, of the 1,000 that Neon has for free", database["whole_mb"]],
                    *([f"`{name}`", size] for name, size in database["tables_mb"].items()),
                    [f"Storage, {stored['files']} files", stored["mb"]],
                ],
            ),
            website=table(
                ["", "Usual, seconds", "Slowest, seconds"],
                [
                    ["The progress of the file, asked while it is read", *api["status"].values()],
                    ["The list of files, asked while it is read", *api["list"].values()],
                    ["100 invoices, asked while it is read", *api["results"].values()],
                    ["The finished file opens", website["file_opens_seconds"], ""],
                    [
                        "The first question is there, with its page",
                        website["first_question_seconds"],
                        "",
                    ],
                    [
                        "From an answer to the next question",
                        *website["next_question_seconds"].values(),
                    ],
                ],
            ),
        )
    )


def _end(worker: dict[str, Any]) -> str:
    if worker["out_of_memory"]:
        return "**Out of memory**"
    return {0: "By itself", 137: "Killed by the test"}.get(worker["exit_code"], "**It failed**")


def report(db: Db, document: UUID, watch: Watch) -> dict[str, Any]:
    file = db.execute("SELECT * FROM documents WHERE id = %s", [document]).fetchone()
    assert file  # noqa: S101 - it was just read
    pages = progress.pages(db, document)
    longest: dict[str, float] = defaultdict(float)
    for kind, taken, last in watch.seen.values():
        longest[kind] = max(longest[kind], last - taken)
    outcomes = count(db, "SELECT outcome AS name, count(*) FROM page_outcomes GROUP BY 1")
    return {
        "status": file["status"],
        "error": file["error"],
        "without_outcome": sum(page["outcome"] is None for page in pages),
        "outcomes": outcomes,
        "invoices": one(db, "SELECT count(*) FROM invoices"),
        "lines": one(db, "SELECT count(*) FROM line_items"),
        "questions": progress.to_review(db, [document])[document],
        "minutes": minutes(db, file),
        "workers": watch.workers,
        "killed": watch.killed,
        "requests": count(
            db, "SELECT model || ' ' || outcome AS name, count(*) FROM ai_calls GROUP BY 1"
        ),
        "asked_twice": one(
            db,
            "SELECT count(*) FROM (SELECT 1 FROM ai_calls WHERE outcome = 'ok' "
            "GROUP BY page_number, request_hash HAVING count(*) > 1) again",
        ),
        "events": count(db, "SELECT event AS name, count(*) FROM processing_history GROUP BY 1"),
        "misread": misreadings(db, watch.pages),
        "longest_task_seconds": {name: round(took, 1) for name, took in longest.items()},
        "memory": {
            "held_mb": {name: mb(held) for name, held in watch.held.items()},
            "api_peak_mb": mb(watch.api_peak),
        },
        "database": database(db),
        "storage": storage(document),
        "api_seconds": {
            name: {"usual": round(median(took), 2), "slowest": round(max(took), 2)}
            for name, took in watch.answers.items()
        },
    }


def one(db: Db, query: Any) -> int:
    row = db.execute(query).fetchone()
    return int(next(iter(row.values()))) if row else 0


def count(db: Db, query: Any) -> dict[str, int]:
    return {row["name"]: row["count"] for row in db.execute(query).fetchall()}


def minutes(db: Db, file: dict[str, Any]) -> dict[str, float]:
    """After the upload: when each kind of task was first and last finished."""
    rows = db.execute(
        "SELECT kind, max(finished_at) AS last FROM jobs WHERE kind <> %s GROUP BY 1 ORDER BY 2",
        [EMBED],
    ).fetchall()
    ends = {row["kind"]: row["last"] for row in rows} | {"file_done": file["finished_at"]}
    last = db.execute("SELECT max(finished_at) AS last FROM jobs").fetchone()
    ends["search_ready"] = last["last"] if last else None
    begun = file["created_at"]
    return {name: round((end - begun).total_seconds() / 60, 1) for name, end in ends.items() if end}


def misreadings(db: Db, pages: int) -> dict[str, int]:
    """What became of the totals that the stand-in copied wrongly."""
    wrong = [
        page
        for page in range(1, pages + 1)
        if misread(page) and page != pages // 2 and unlike(page)
    ]
    confirmed = db.execute(
        "SELECT count(*) AS count FROM evidence JOIN invoices ON invoices.id = invoice_id "
        "JOIN unnest(%s::int[], %s::numeric[]) AS right_one (page, total) "
        "ON page_number = right_one.page WHERE field = 'total' AND status = 'confirmed' "
        "AND invoices.total <> right_one.total",
        [wrong, [total(page) for page in wrong]],
    ).fetchone()
    reread = db.execute(
        "SELECT count(DISTINCT page_number) AS count FROM ai_calls WHERE model <> %s", [MODEL]
    ).fetchone()
    return {
        "pages": len(wrong),
        "confirmed_anyway": confirmed["count"] if confirmed else 0,
        "read_again": reread["count"] if reread else 0,
    }


@cache
def answers() -> Any:
    """What the file really says. It isn't in git, so it is only opened for a run."""
    return json.loads(Path(f"{FILE}.answers.json").read_text())["invoices"]


def total(page: int) -> str:
    return str(answers()[page - 1]["total"]["value"])


def unlike(page: int) -> bool:
    """With one line of one piece, its price is the total."""
    return bool(answers()[page - 1]["line_items"][0]["unit_price"]["value"] != total(page))


def database(db: Db) -> dict[str, Any]:
    tables = db.execute(
        "SELECT relname AS name, pg_total_relation_size(relid) AS size FROM pg_stat_user_tables "
        "ORDER BY size DESC"
    ).fetchall()
    whole = one(db, "SELECT pg_database_size(current_database())")
    return {
        "whole_mb": mb(whole),
        "tables_mb": {row["name"]: mb(row["size"]) for row in tables if mb(row["size"])},
    }


def storage(document: UUID) -> dict[str, int]:
    from app.storage import bucket, folder

    sizes = [blob.size or 0 for blob in bucket().list_blobs(prefix=folder(document))]
    return {"files": len(sizes), "mb": mb(sum(sizes))}


def review(work: Path, document: UUID) -> Any:
    """Opens the finished file in a real browser, and answers questions."""
    out = work / "review.json"
    run(
        *("pnpm", "exec", "playwright", "test", "--config", "e2e/large/playwright.config.ts"),
        cwd=ROOT / "web",
        env=os.environ | {"DOCUMENT": str(document), "PERSON": PERSON, "OUT": str(out)},
    )
    return json.loads(out.read_text())


if __name__ == "__main__":
    main()
