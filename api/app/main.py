import logging

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from requests import RequestException
from starlette.routing import Route

from app.auth.token import owner
from app.comparisons import router as comparisons
from app.corrections import router as corrections
from app.db import connect
from app.documents import router as documents
from app.mcp import Agents, serving
from app.mcp import router as agents
from app.search import router as search
from app.settings import get_settings
from app.storage import bucket

log = logging.getLogger("api")

app = FastAPI(
    title="Careguide API",
    description="Reads invoices and says which values a person should still check. Every call "
    "needs a Clerk session token, except `/mcp`, where agents use an access key. The parts of a "
    "result are explained in "
    "[result-format.md](https://github.com/devsouhardo/document-AI-careguide/blob/main/docs/result-format.md).",
    lifespan=serving,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().site_origin],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    """Says the process is up. It leaves the database alone, so checks never keep it awake."""
    return {"status": "ok"}


# Everything below needs a signed-in person.
private = APIRouter(dependencies=[Depends(owner)])
private.include_router(documents)
private.include_router(corrections)
private.include_router(comparisons)
private.include_router(search)
private.include_router(agents)


@private.get("/ready")
def ready(response: Response) -> dict[str, bool]:
    """Says whether the database and the bucket answer. Wakes the database, so call it rarely."""
    parts = {"database": _database_answers(), "storage": _storage_answers()}
    if not all(parts.values()):
        response.status_code = 503
    return parts


def _database_answers() -> bool:
    try:
        with connect() as db:
            db.execute("SELECT 1 FROM documents LIMIT 1")
    except psycopg.Error:
        log.exception("The database did not answer")
        return False
    return True


def _storage_answers() -> bool:
    try:
        return bool(bucket().exists(timeout=10, retry=None))
    except GoogleAPIError, GoogleAuthError, RequestException:
        log.exception("The bucket did not answer")
        return False


app.include_router(private)
# For agents, which use a key of their own. It never takes the website's session.
app.router.routes.append(Route("/mcp", Agents(), include_in_schema=False))
