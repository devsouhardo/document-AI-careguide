"""The whole API for the browser tests: real database, storage, queue and worker processes.

Three outside services have a stand-in: the AI and OCR answer from the replies saved in
`evals/runs`, and sign-in accepts tokens made here. Nothing in `app/` knows about this file.

    python -m scripts.e2e_api           starts the API on port 8100, with an empty database
    python -m scripts.e2e_api worker    is what the API starts when there is work
"""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import BaseModel

DATABASE = "careguide_e2e"
PORT = 8100
SITE = "http://localhost:3100"
# What each person's pages should do: {"hold": [4], "fail": [2]}. Every test is another person.
ORDERS = Path(tempfile.gettempdir()) / "careguide-e2e"


def main() -> None:
    from app.settings import get_settings

    server = os.environ.get("E2E_SERVER") or get_settings().database_url
    if conninfo_to_dict(server).get("host") not in ("localhost", "127.0.0.1"):
        raise RuntimeError("The browser tests replace a database, so they only run on a local one")
    os.environ |= {
        "E2E_SERVER": server,
        "DATABASE_URL": make_conninfo(server, dbname=DATABASE),
        "SITE_ORIGIN": SITE,
        "OCR_PROCESSOR": "projects/p/locations/us/processors/saved",
        "GEMINI_API_KEY": "",
        "DEMO_OWNER": "demo",
        "DEMO_RESETS_A_DAY": "100000",
        "PAGES_A_DAY_EACH": "100000",
        "AI_LIMITS": json.dumps(
            {name: (100_000, 100_000) for name in get_settings().ai_limits},
        ),
    }
    get_settings.cache_clear()
    use_saved_replies()
    if sys.argv[1:] == ["worker"]:
        _work()
    else:
        _serve(server)


def use_saved_replies() -> None:
    from evals.run import OCR, REPLIES

    from app.extraction import gemini
    from app.extraction.reply import PageReply
    from app.files import ocr
    from app.files.page import PageContent
    from app.jobs import JobError

    def ask(
        request: dict[str, Any], shape: type[BaseModel] = PageReply, model: str | None = None
    ) -> gemini.Answer:
        saved = REPLIES / f"{gemini.fingerprint(request, model)}.json"
        if not saved.exists():
            return gemini.Answer("error", problem="There is no saved reply for this page")
        reply = json.loads(saved.read_text())
        return gemini.Answer(reply["outcome"], reply["text"], reply["problem"])

    def understand(body: dict[str, Any], sent: PageContent) -> PageContent:
        saved = OCR / f"{hashlib.sha256(ocr.VERSION.encode() + sent.image).hexdigest()}.json"
        if not saved.exists():
            raise JobError("There is no saved reading of this page", retry=False)
        found = json.loads(saved.read_text())
        # Only a straightened page got a new picture.
        picture = found.pop("image")
        image = base64.b64decode(picture) if picture else sent.image
        return PageContent.model_validate(found | {"image": image})

    gemini.ask = ask
    ocr.ask = lambda image: {}
    ocr.understand = understand


def _work() -> None:
    from app import worker
    from app.files.steps import EXTRACT
    from app.jobs import Job, JobError, Save, Step, limits, queue

    queue.WAITS = (timedelta(0), timedelta(0), timedelta(0))
    worker.NAP = timedelta(milliseconds=100)

    def ordered(step: Step) -> Step:
        def run(job: Job) -> Save:
            orders = ORDERS / f"{job.owner_id}.json"
            wanted = json.loads(orders.read_text()) if orders.exists() else {}
            if job.page_number in wanted.get("hold", []):
                again = limits.now() + timedelta(milliseconds=200)
                raise limits.Paused("Held by a test", again, owner_only=True)
            if job.page_number in wanted.get("fail", []):
                raise JobError("The AI didn't answer", retry=False)
            return step(job)

        return run

    worker.run(dict(worker.STEPS) | {EXTRACT: ordered(worker.STEPS[EXTRACT])})


def _serve(server: str) -> None:
    import uvicorn
    from fastapi import Body

    from app import documents
    from app.auth import token as sign_in
    from app.db.migrate import migrate
    from app.demo import samples
    from app.documents import uploads
    from app.main import app
    from tests.auth import Keys, token

    with psycopg.connect(server, autocommit=True, connect_timeout=10) as db:
        db.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {DATABASE}")
    migrate(os.environ["DATABASE_URL"])
    # Now, or the first worker would do it in the middle of a test.
    samples.reset_daily()
    ORDERS.mkdir(exist_ok=True)
    for old in ORDERS.glob("*.json"):
        old.unlink()

    def start_worker() -> None:
        subprocess.Popen([sys.executable, "-m", "scripts.e2e_api", "worker"])

    for module in (uploads, documents):
        module.start_worker = start_worker  # type: ignore[attr-defined]
    keys: Callable[[], Any] = Keys
    sign_in.signing_keys = keys  # type: ignore[assignment]

    @app.get("/e2e/token")
    def make_token(person: str) -> str:
        return token(person)

    @app.put("/e2e/orders/{person}")
    def give_orders(person: str, orders: dict[str, list[int]] = Body()) -> None:  # noqa: B008
        # Moved into place, so that a worker never reads half of it.
        half = ORDERS / f"{person}.part"
        half.write_text(json.dumps(orders))
        half.replace(ORDERS / f"{person}.json")

    uvicorn.run(app, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
