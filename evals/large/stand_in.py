"""Runs the real worker or API with a stand-in for Gemini. `measure.py` starts it in a container.

    python -m evals.large.stand_in worker
    python -m evals.large.stand_in api

Nothing in `app/` knows about this file. The stand-in is slow, and sometimes fails, the way Gemini
did in the live runs. Storage and the database are on this machine, so they get the delay that they
have on the live site.
"""

import hashlib
import json
import logging
import os
import random
import sys
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Lock
from time import sleep
from typing import Any

WORK = Path("/work")
SPEED = float(os.environ.get("SPEED") or 1)

# Of 1,000 requests. The first two are asked again after a wait. The third stops everyone for a
# minute, as a real refusal does.
SILENT, BROKEN, REFUSED = 15, 10, 2
# The first line's price copied as the total, so that the checks have something to find.
MISREAD = 20
# A reply took 3 to 6 seconds on average in the live runs, and 27 at most.
USUAL, SPREAD, LONGEST = 4.0, 0.45, 27.0
SILENCE = 20.0
EMBEDDING = 0.4
# One request to Cloud Storage, and opening one connection to Neon. These two are estimates.
STORAGE, CONNECTION = 0.04, 0.03

_asked: dict[str, int] = {}
_lock = Lock()


def chance(*about: object) -> random.Random:
    """The same request on the same try always ends the same way."""
    return random.Random("|".join(map(str, about)))  # noqa: S311 - only has to be repeatable


def misread(page: int) -> bool:
    return chance("misread", page).uniform(0, 1000) < MISREAD


def claim(usual: timedelta) -> timedelta:
    """How long a dead worker's tasks wait for another one. Shorter in a rehearsal."""
    return max(usual / SPEED, min(usual, timedelta(seconds=30)))


def wait(seconds: float) -> None:
    sleep(seconds / SPEED)


def page_of(request: dict[str, Any], numbers: dict[str, int]) -> int:
    """Which page this is, by the invoice number in the text that was sent with it."""
    text = json.loads(request["contents"][0]["parts"][1]["text"])["page_text"]
    [page] = {numbers[word] for word in text.split() if word in numbers}
    return page


def stand_in() -> None:
    from app.extraction import gemini, reread
    from app.extraction.reply import PageReply
    from app.search import embeddings

    replies: list[dict[str, Any]] = json.loads((WORK / "replies.json").read_text())
    numbers = {
        one["invoices"][0]["invoice_number"]["printed"]: page
        for page, one in enumerate(replies, start=1)
    }
    hopeless = int(os.environ["HOPELESS"])

    def ask(request: dict[str, Any], shape: Any = PageReply, model: str | None = None) -> Any:
        page = page_of(request, numbers)
        with _lock:
            # Counted in this process, so a restart begins again. Then a page may fail once more.
            key = f"{model}|{page}"
            _asked[key] = _asked.get(key, 0) + 1
            attempt = _asked[key]
        dice = chance("ask", model, page, attempt)
        fate = dice.uniform(0, 1000)
        if fate < SILENT:
            wait(SILENCE)
            return gemini.Answer("error", problem="The AI didn't answer", retry=True)
        if fate < SILENT + BROKEN:
            wait(1)
            return gemini.understand(503, {})
        if fate < SILENT + BROKEN + REFUSED:
            return gemini.refused("GenerateRequestsPerMinutePerProjectPerModel")
        took = min(USUAL * dice.lognormvariate(0, SPREAD), LONGEST)
        wait(took)
        reply = deepcopy(replies[page - 1])
        reason = "SAFETY" if page == hopeless else "STOP"
        if misread(page) and model != reread.SECOND:
            invoice = reply["invoices"][0]
            invoice["total"]["printed"] = invoice["lines"][0]["unit_price"]["printed"]
        text = json.dumps(reply)
        body = {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": reason}]}
        answer = gemini.understand(200, body, shape)
        return replace(answer, milliseconds=round(took * 1000))

    def embed(request: dict[str, Any], timeout: float = 0) -> Any:
        wait(EMBEDDING)
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).digest()
        vector = [(one - 127.5) / 128 for one in digest * (embeddings.SIZE // len(digest))]
        return embeddings.understand({"embedding": {"values": vector}})

    gemini.ask = ask
    embeddings.ask = embed


def slow_down() -> None:
    """The delays that the live site has between its parts."""
    import psycopg
    from requests.adapters import HTTPAdapter

    from app.settings import get_settings

    connect, send = psycopg.connect, HTTPAdapter.send
    storage = get_settings().storage_emulator_url or "-"

    def connecting(*about: Any, **more: Any) -> Any:
        sleep(CONNECTION)
        return connect(*about, **more)

    def sending(self: Any, request: Any, *about: Any, **more: Any) -> Any:
        if str(request.url).startswith(storage):
            sleep(STORAGE)
        return send(self, request, *about, **more)

    psycopg.connect = connecting
    HTTPAdapter.send = sending  # type: ignore[method-assign]


def main(what: str) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stand_in()
    slow_down()
    {"worker": _work, "api": _serve}[what]()


def _work() -> None:
    from app import worker
    from app.jobs import queue

    # On the live site this starts the next run of the job. Here `measure.py` does it.
    worker.start_worker = lambda: logging.info("The next worker may start")  # type: ignore[attr-defined]
    queue.CLAIM = claim(queue.CLAIM)
    if SPEED > 1:
        queue.WAITS = tuple(one / SPEED for one in queue.WAITS)  # type: ignore[assignment]
    worker.run()


def _serve() -> None:
    import uvicorn

    from app import documents
    from app.auth import token as sign_in
    from app.documents import uploads
    from app.main import app
    from tests.auth import Keys, token

    for module in (uploads, documents):
        module.start_worker = lambda: None  # type: ignore[attr-defined]
    keys: Callable[[], Any] = Keys
    sign_in.signing_keys = keys  # type: ignore[assignment]

    @app.get("/e2e/token")
    def make_token(person: str) -> str:
        return token(person)

    uvicorn.run(app, host="127.0.0.1", port=8100, log_level="warning")


if __name__ == "__main__":
    main(sys.argv[1])
