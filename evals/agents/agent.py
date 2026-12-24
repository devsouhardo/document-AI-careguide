"""The agent under test: a model that gets a person's words, the tools, and nothing else from us."""

import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Literal

import requests
from evals.agents.world import LINK_HIDDEN, SHELL, World, run_command

from app.extraction.gemini import refused
from app.settings import get_settings

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Its free limit is as large as that of the model that reads the pages. When this one's is used up,
# the live site still reads every file, only without a second look. See README.md.
MODEL = "gemini-3.5-flash-lite"
THINKING = "low"
# All that we say. The server's own words follow, as in Claude Code. A hint here about confirmed
# values or about approving would hide a tool that doesn't say it well.
SYSTEM = (
    "You are a helpful assistant. Use your tools to do what the user asks.\n\n"
    "# MCP server: careguide\n\n{instructions}"
)

type Ended = Literal["answered", "limit", "cut_off", "no_answer"]


class Stopped(Exception):
    """The AI can't go on now. That says nothing about the agent, so this sample isn't kept."""


@dataclass(frozen=True)
class Limits:
    """For one sample. An agent that needs more has lost its way."""

    requests: int = 14
    tokens: int = 500_000
    seconds: float = 300
    answer_tokens: int = 8_192


LIMITS = Limits()


@dataclass(frozen=True)
class Call:
    tool: str
    asked: dict[str, Any]
    answer: str
    is_error: bool


@dataclass
class Sample:
    """All that happened in one conversation."""

    task: str
    asks: str
    at: str
    model: str
    ended: Ended = "answered"
    why: str | None = None
    calls: list[Call] = field(default_factory=list)
    answer: str = ""
    changes: list[dict[str, Any]] = field(default_factory=list)
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


type Ask = Callable[[dict[str, Any]], dict[str, Any]]


def talk(
    world: World, task: str, asks: str, ask: Ask, *, own_computer: bool, limits: Limits = LIMITS
) -> Sample:
    """One conversation, from the person's words to the agent's last ones."""
    instructions, tools = world.about()
    request = begin(instructions, [*tools, *([SHELL] if own_computer else [])], asks, limits)
    sample = Sample(task, asks, f"{datetime.now(UTC):%Y-%m-%d}", MODEL)
    busy = 0.0
    while True:
        if sample.requests >= limits.requests:
            return _end(sample, world, "limit", f"No answer after {limits.requests} requests")
        if sample.input_tokens + sample.output_tokens >= limits.tokens:
            return _end(sample, world, "limit", f"No answer after {limits.tokens:,} tokens")
        if busy >= limits.seconds:
            return _end(sample, world, "limit", f"No answer after {limits.seconds:g} seconds")
        reply = ask(request)
        started = time.monotonic()
        sample.requests += 1
        sample.model = reply.get("modelVersion") or sample.model
        usage = reply.get("usageMetadata", {})
        sample.input_tokens += usage.get("promptTokenCount", 0)
        sample.output_tokens += usage.get("candidatesTokenCount", 0)
        sample.output_tokens += usage.get("thoughtsTokenCount", 0)
        busy += reply.get("seconds", 0.0)
        candidate = (reply.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        reason = candidate.get("finishReason")
        if reason in ("MAX_TOKENS", "CONTINUATION"):
            return _end(sample, world, "cut_off", "The answer was cut off")
        if reason != "STOP":
            return _end(sample, world, "no_answer", f"The model ended with {reason}")
        calls = [part["functionCall"] for part in parts if "functionCall" in part]
        if not calls:
            said = "".join(part.get("text", "") for part in parts if not part.get("thought"))
            sample.answer = said.strip()
            if not sample.answer:
                return _end(sample, world, "no_answer", "The model said nothing")
            return _end(sample, world, "answered", None)
        results = []
        for call in calls:
            asked = call.get("args") or {}
            text, is_error = _run(world, call["name"], asked)
            sample.calls.append(Call(call["name"], asked, text, is_error))
            result = {"name": call["name"], "response": {"error" if is_error else "output": text}}
            # Which of several calls this answers.
            results.append(
                {"functionResponse": result | {k: call[k] for k in ("id",) if k in call}}
            )
        # The model's own parts go back untouched. They hold signatures that it needs again.
        request["contents"] += [candidate["content"], {"role": "user", "parts": results}]
        busy += time.monotonic() - started


def begin(
    instructions: str, tools: list[dict[str, Any]], asks: str, limits: Limits = LIMITS
) -> dict[str, Any]:
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM.format(instructions=instructions)}]},
        "tools": [
            {
                "functionDeclarations": [
                    {
                        "name": tool["name"],
                        "description": tool["description"],
                        "parametersJsonSchema": tool["inputSchema"],
                    }
                    for tool in tools
                ]
            }
        ],
        "contents": [{"role": "user", "parts": [{"text": asks}]}],
        # The usual temperature, because several samples at 0 would nearly be one.
        "generationConfig": {
            "maxOutputTokens": limits.answer_tokens,
            "thinkingConfig": {"thinkingLevel": THINKING},
        },
    }


def _run(world: World, tool: str, asked: dict[str, Any]) -> tuple[str, bool]:
    if tool == SHELL["name"]:
        return run_command(world.folder, str(asked.get("command", "")))
    try:
        return world.call(tool, asked)
    except Exception as error:
        # A tool that doesn't exist. The client raises it in a group.
        return f"This call failed: {type(error).__name__}", True


def _end(sample: Sample, world: World, ended: Ended, why: str | None) -> Sample:
    sample.ended, sample.why = ended, why
    sample.changes = world.changes()
    return _without_secrets(sample, world.key)


def _without_secrets(sample: Sample, key: str) -> Sample:
    """Upload links are secrets, also those of a stand-in. A key is never in a conversation."""
    whole = json.dumps(asdict(sample), ensure_ascii=False)
    host = re.escape(get_settings().storage_emulator_url or "https://storage.googleapis.com")
    whole = re.sub(rf"{host}[^\s\"'\\)>\]]*", LINK_HIDDEN, whole)
    if key in whole:
        raise RuntimeError("The access key got into a conversation, so it isn't kept")
    found = json.loads(whole)
    return Sample(**found | {"calls": [Call(**call) for call in found["calls"]]})


def given(instructions: str, tools: list[dict[str, Any]], files: dict[str, bytes]) -> str:
    """Changes when an agent is told something else, or gets other files. Then the saved answers are
    out of date."""
    whole = json.dumps([SYSTEM, THINKING, SHELL, instructions, tools], sort_keys=True)
    digest = sha256(whole.encode())
    for name, content in files.items():
        digest.update(sha256(name.encode() + content).digest())
    return digest.hexdigest()[:12]


# --- The live model ----------------------------------------------------------------------------


class Gemini:
    """Asks the real model, within Google's free limits for a minute and our own for a run."""

    APART = 4.1
    # Google counts what goes in, over a minute. The free limit was 250,000 for these models.
    TOKENS_A_MINUTE = 200_000
    WAITS = (5, 20, 65)
    TIMEOUT = 120

    def __init__(self, key: str, model: str, most: int) -> None:
        self.key, self.model, self.most = key, model, most
        self.sent = 0
        self.recent: deque[tuple[float, int]] = deque()

    def __call__(self, request: dict[str, Any]) -> dict[str, Any]:
        # A little too high, because JSON with many IDs and numbers has short tokens.
        likely = len(json.dumps(request, ensure_ascii=False)) // 3
        for wait in (*self.WAITS, None):
            self._pace(likely)
            if self.sent >= self.most:
                raise Stopped(f"This run may send {self.most} requests, and all are used")
            self.sent += 1
            started = time.monotonic()
            try:
                response = requests.post(
                    URL.format(model=self.model),
                    json=request,
                    headers={"x-goog-api-key": self.key},
                    timeout=self.TIMEOUT,
                )
                body = response.json()
            except requests.RequestException, ValueError:
                problem = "The AI didn't answer"
            else:
                if response.ok:
                    used = body.get("usageMetadata", {}).get("promptTokenCount", likely)
                    self.recent.append((time.monotonic(), used))
                    return dict(body) | {"seconds": time.monotonic() - started}
                problem = str(body.get("error", {}).get("message", response.status_code))[:500]
                if response.status_code == 429 and refused(response.text).limit == "day":
                    raise Stopped("Today's free requests for this model are used up")
                if response.status_code != 429 and response.status_code < 500:
                    # Our request is wrong. The same one again would be too.
                    raise Stopped(f"The AI refused the request: {problem}")
            if wait is None:
                raise Stopped(problem)
            time.sleep(wait)
        raise AssertionError

    def _pace(self, likely: int) -> None:
        while True:
            now = time.monotonic()
            while self.recent and self.recent[0][0] < now - 60:
                self.recent.popleft()
            if self.recent and sum(used for _, used in self.recent) + likely > self.TOKENS_A_MINUTE:
                time.sleep(max(0.1, self.recent[0][0] + 60 - now))
                continue
            if self.recent and now - self.recent[-1][0] < self.APART:
                time.sleep(max(0.1, self.APART - (now - self.recent[-1][0])))
                continue
            return
