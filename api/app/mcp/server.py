"""The MCP endpoint. The official SDK speaks the protocol, and everything else is decided here:
who is asking, what they may call, and what is kept of it.

There are no sessions, so any instance can answer any of them.
"""

import json
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INVALID_PARAMS,
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    ToolAnnotations,
)
from mcp.types import Tool as ToolShown
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import Receive, Scope, Send

from app.auth import token
from app.jobs import limits
from app.logs import where
from app.mcp import hidden, keys
from app.mcp.answers import MOST, NOTICE
from app.mcp.guesses import address_of
from app.mcp.tools import TOOLS, Refused
from app.settings import get_settings

log = logging.getLogger("mcp_server")

# Far more than any call needs.
MOST_ASKED = 64 * 1024
NOT_FOUND = (
    "Not found. The ID may be wrong, or the file was read again and its invoices have new IDs. "
    "Use `search_invoices` to find it"
)
FAILED = "Something went wrong. Try again"
INSTRUCTIONS = (
    "Careguide reads invoices and receipts, checks every value, and asks a person about what it "
    "couldn't confirm. These tools show one person's own files. They can't approve or change "
    "a value. With a key that has full access, you can also upload a file and suggest a "
    f"correction, which that person then accepts or dismisses. {NOTICE}"
)


class FromTheSdk(logging.Handler):
    """Logs where something happened in the SDK, in our own words. The SDK itself would log the
    message of an error, and names that a caller made up."""

    def emit(self, record: logging.LogRecord) -> None:
        error = sys.exception()
        what = where(error) if error else f"{record.name}, line {record.lineno}"
        log.log(record.levelno, "The MCP library reports: %s", what)


_sdk = logging.getLogger("mcp")
_sdk.addHandler(FromTheSdk(logging.WARNING))
_sdk.propagate = False

type Context = ServerRequestContext[Any, Request]


class Agents:
    """Lets a request through to the tools once its key is known to be good."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        refused = await _origin().validate_request(request)
        if refused is None:
            refused = await self._let_in(request)
        if refused is None:
            await request.app.state.agents.handle_request(scope, receive, send)
        else:
            await refused(scope, receive, send)

    async def _let_in(self, request: Request) -> Response | None:
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        given = key.strip() if kind.lower() == "bearer" else ""
        try:
            who = await run_in_threadpool(keys.caller, given, address_of(request))
        except keys.TooManyGuesses:
            return JSONResponse(
                {"detail": "Too many wrong keys. Wait a minute and try again"},
                429,
                headers={"Retry-After": "60"},
            )
        except psycopg.Error as error:
            log.error("A key could not be checked: %s", where(error))
            return JSONResponse({"detail": "Keys can't be checked right now"}, 503)
        if who is None:
            return JSONResponse(
                {"detail": "This needs an access key that still works. Make one on the website"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        # The same count as on the website, so that a key gives nobody more.
        if wait := token.pace.wait(who.owner):
            return JSONResponse(
                {"detail": "Too many requests. Wait a minute and try again"},
                429,
                headers={"Retry-After": str(wait)},
            )
        request.state.caller = who
        return None


def _origin() -> TransportSecurityMiddleware:
    """Refuses every website but ours, as the specification asks. Agents themselves send no Origin.
    Cloud Run only passes on requests for our own host, so that needs no check here."""
    return TransportSecurityMiddleware(
        TransportSecuritySettings(validate_host=False, allowed_origins=[get_settings().site_origin])
    )


@asynccontextmanager
async def serving(app: FastAPI) -> AsyncIterator[None]:
    app.state.agents = StreamableHTTPSessionManager(
        _server(), stateless=True, json_response=True, max_request_body_size=MOST_ASKED
    )
    async with app.state.agents.run():
        yield


def _server() -> Server[Any]:
    return Server(
        "careguide",
        title="Careguide",
        instructions=INSTRUCTIONS,
        website_url=get_settings().site_origin,
        on_list_tools=_list,
        on_call_tool=_call,
    )


async def _list(context: Context, asked: PaginatedRequestParams | None) -> ListToolsResult:
    return ListToolsResult(tools=shown_tools())


def shown_tools() -> list[ToolShown]:
    """What an agent is told about each tool."""
    return [
        ToolShown(
            name=tool.name,
            title=tool.title,
            description=tool.description,
            input_schema=tool.asks.model_json_schema(),
            output_schema=tool.answers.model_json_schema(mode="serialization"),
            annotations=ToolAnnotations(
                read_only_hint=not tool.saves,
                destructive_hint=False,
                idempotent_hint=tool.repeats,
                open_world_hint=tool.reaches_out,
            ),
        )
        for tool in TOOLS.values()
    ]


async def _call(context: Context, asked: CallToolRequestParams) -> CallToolResult:
    if context.request is None:
        raise MCPError(INVALID_PARAMS, "This needs an access key")
    who: keys.Caller = context.request.state.caller
    # In one thread, so that a call is recorded also when nobody waits for its answer any more.
    return await run_in_threadpool(call, who, asked.name, asked.arguments or {})


def call(who: keys.Caller, name: str, arguments: dict[str, Any]) -> CallToolResult:
    """Answer one call, and record it. An answer that can't be recorded isn't given."""
    # A name that isn't ours could be anything, so it isn't kept.
    known = name if name in TOOLS else "unknown"
    try:
        # Before anything else, so that no call is free.
        used_up = _count(who, known)
        if used_up:
            return used_up
        outcome, result = _answer(who, name, arguments)
        keys.record(who, known, outcome)
    except psycopg.Error as error:
        log.error("A call could not be counted or recorded: %s", where(error))
        return _problem(FAILED)
    if result is None:
        raise MCPError(INVALID_PARAMS, "There is no such tool")
    return result


def _count(who: keys.Caller, tool: str) -> CallToolResult | None:
    """Count this call for today, or say that none is left. Only the first one over the limit is in
    the history, so that an agent that goes on and on can't fill it."""
    most, at = get_settings().agent_calls_a_day_each, limits.now()
    if limits.reserve(f"agents:{who.owner}", limits.day(at), most):
        return None
    if limits.reserve(f"agents-refused:{who.owner}", limits.day(at), 1):
        keys.record(who, tool, "refused")
    again = f"{limits.tomorrow(at):%Y-%m-%d %H:%M} UTC"
    return _problem(f"Your agents have used today's {most:,} calls. They can go on at {again}")


def _answer(
    who: keys.Caller, name: str, arguments: dict[str, Any]
) -> tuple[keys.Outcome, CallToolResult | None]:
    tool = TOOLS.get(name)
    if tool is None:
        return "wrong_input", None
    if tool.needs_full and who.access != "full":
        return "refused", _problem(
            f"This key can only read, and `{name}` needs one with full access. The person can make "
            f"one at {get_settings().site_origin}/connect"
        )
    try:
        answer = tool.run(who, tool.asks.model_validate(arguments))
        # The one place that every text from a document goes through.
        shown = hidden.replace_all(answer.model_dump(mode="json"))
        text = json.dumps(shown, ensure_ascii=False, separators=(",", ":"))
        if len(text) > MOST:
            return "refused", _problem("This answer is too large. Open it on the website")
    except ValidationError as error:
        return "wrong_input", _problem(_what_is_wrong(error))
    except Refused as error:
        return "refused", _problem(str(error))
    except HTTPException as error:
        # Someone else's record and one that doesn't exist look the same.
        if error.status_code == 404:
            return "not_found", _problem(NOT_FOUND)
        return "refused", _problem("This can't be answered")
    except Exception as error:
        # Not its message, which could hold what a document says.
        log.error("%s failed: %s", name, where(error))
        return "error", _problem(FAILED)
    return "ok", CallToolResult(content=[TextContent(text=text)], structured_content=shown)


def _what_is_wrong(error: ValidationError) -> str:
    """Which argument, and what it should be. What was sent isn't repeated."""
    problems = [
        f"`{'.'.join(map(str, one['loc']))[:50]}`: {one['msg'][:200]}"
        for one in error.errors(include_url=False, include_input=False, include_context=False)[:5]
    ]
    return "These arguments don't fit. " + ". ".join(problems)


def _problem(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(text=text)], is_error=True)
