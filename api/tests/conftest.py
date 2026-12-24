"""The tests run against a real database of their own, rebuilt from the migrations."""

import os
import socket
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import psycopg
import pytest
import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.auth.token import Pace
from app.db import Connection, connect
from app.db.migrate import migrate
from app.extraction import gemini
from app.files import ocr
from app.jobs import JobError, queue
from app.search import embeddings, index
from app.settings import get_settings
from tests.auth import Keys

SERVER = get_settings().database_url
# Tests run in several processes at once, each with a database of its own.
RUN = os.environ.get("TEST_RUN", "")
NAME = f"careguide_test_{RUN}{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"
if conninfo_to_dict(SERVER).get("host") not in ("localhost", "127.0.0.1"):
    raise RuntimeError("The tests drop and create databases, so they only run on a local one")


def rebuild(name: str) -> str:
    """Create an empty database, replacing any earlier one, and return its URL."""
    with psycopg.connect(SERVER, autocommit=True, connect_timeout=10) as server:
        drop(name)
        server.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return make_conninfo(SERVER, dbname=name)


def drop(name: str) -> None:
    with psycopg.connect(SERVER, autocommit=True, connect_timeout=10) as server:
        server.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )


@pytest.fixture(scope="session", autouse=True)
def database() -> str:
    url = rebuild(NAME)
    migrate(url)
    os.environ["DATABASE_URL"] = url
    # The demo has tests of its own.
    os.environ["DEMO_OWNER"] = ""
    get_settings.cache_clear()
    return url


@pytest.fixture(autouse=True)
def clerk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept tokens from tests/auth.py, so no test needs the network."""
    monkeypatch.setattr("app.auth.token.signing_keys", Keys)
    # Every test is a minute of its own.
    monkeypatch.setattr("app.auth.token.pace", Pace())


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """A step that fails is tried again at once, so a failing test doesn't take minutes."""
    monkeypatch.setattr(queue, "WAITS", (timedelta(0),) * len(queue.WAITS))


@pytest.fixture(autouse=True)
def no_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may call the AI. A test that needs an answer sets its own."""
    answer = gemini.Answer("error", problem="No AI in tests")
    monkeypatch.setattr(gemini, "ask", lambda request, shape=None, model=None: answer)


@pytest.fixture(autouse=True)
def no_vectors(monkeypatch: pytest.MonkeyPatch) -> None:
    """The search has no AI either, and no key. A test that needs one sets both."""
    answer = gemini.Answer("error", problem="No AI in tests")
    monkeypatch.setattr(embeddings, "ask", lambda request, timeout=0: answer)
    monkeypatch.setattr(embeddings, "recent", embeddings._Recent(10))
    monkeypatch.setattr(index, "start_worker", lambda: None)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")


@pytest.fixture(autouse=True)
def no_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nor may a test read a scan with the real service."""

    def refuse(image: bytes) -> dict[str, Any]:
        raise JobError("No OCR in tests", retry=False)

    monkeypatch.setattr(ocr, "ask", refuse)
    monkeypatch.setattr(get_settings(), "ocr_processor", "projects/p/locations/us/processors/x")


@pytest.fixture
def db() -> Iterator[Connection]:
    """A connection to an empty set of tables."""
    with connect(autocommit=True) as connection:
        connection.execute(
            "TRUNCATE documents, deletions, usage_counts, ai_limits, access_keys CASCADE"
        )
        yield connection


@pytest.fixture
def empty_database() -> Iterator[str]:
    yield rebuild(f"{NAME}_migrations")
    drop(f"{NAME}_migrations")


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    """The whole API on a port of its own, for agents. Returns where they ask."""
    from app.main import app

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    running = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning", ws="none"))
    thread = threading.Thread(target=running.run)
    thread.start()
    while not running.started:
        assert thread.is_alive()
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}/mcp"
    running.should_exit = True
    thread.join()
