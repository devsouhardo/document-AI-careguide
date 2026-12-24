"""One request to Gemini for one page. Nothing here decides what a value means."""

import base64
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache
from pathlib import Path
from time import monotonic
from typing import Any, Literal

import requests
from pydantic import BaseModel, ValidationError

from app.extraction.reply import PageReply
from app.settings import get_settings

MODEL = "gemini-3.1-flash-lite"
PROMPT = "read-invoice-v1"
SCAN_PROMPT = "read-scan-v1"
FOLDER = Path(__file__).resolve().parents[2] / "prompts"
URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
)

# The reply arrives in pieces. Some requests go silent, and asking again is faster than waiting.
SILENCE = 20
# Well inside the time a task may be held for.
TIMEOUT = 120
MOST_TOKENS = 16_384
# Models that can't answer without thinking first.
THINKS = {"gemini-3.8-flash": "LOW"}

type Outcome = Literal["ok", "cut_off", "invalid", "error"]


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    # The AI's own text, kept even when it can't be used.
    text: str | None = None
    # What went wrong, in words for the person.
    problem: str | None = None
    retry: bool = False
    # Which of Google's limits was reached, if that is why there is no answer.
    limit: Literal["minute", "day"] | None = None
    # How long Google says to wait then, if it says so.
    wait: timedelta | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    milliseconds: int = 0


@cache
def prompt(name: str = PROMPT) -> str:
    return (FOLDER / f"{name}.md").read_text()


def build(text: str | None, image: bytes, most_tokens: int = MOST_TOKENS) -> dict[str, Any]:
    """The whole request. The page's text is one JSON string, so it can't pose as our words.

    A scan has no text of its own. What OCR read is never sent, because the AI could copy a wrong
    digit from it, and comparing the two would then prove nothing."""
    picture = {
        "inlineData": {"mimeType": "image/webp", "data": base64.b64encode(image).decode()},
        "mediaResolution": {"level": "MEDIA_RESOLUTION_HIGH"},
    }
    if text is None:
        return wrap(SCAN_PROMPT, [picture], PageReply, most_tokens)
    words = {"text": json.dumps({"page_text": text}, ensure_ascii=False)}
    return wrap(PROMPT, [picture, words], PageReply, most_tokens)


def wrap(
    name: str, parts: list[dict[str, Any]], shape: type[BaseModel], most_tokens: int
) -> dict[str, Any]:
    """Our instructions, then the material, then the shape the answer must have."""
    return {
        "systemInstruction": {"parts": [{"text": prompt(name)}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": most_tokens,
            "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            "responseMimeType": "application/json",
            "responseJsonSchema": shape.model_json_schema(),
        },
    }


def for_model(request: dict[str, Any], model: str) -> dict[str, Any]:
    """The same request, as this model takes it."""
    if model not in THINKS:
        return request
    settings = request["generationConfig"] | {
        "thinkingConfig": {"thinkingLevel": THINKS[model]},
        # Thinking counts too.
        "maxOutputTokens": 2 * request["generationConfig"]["maxOutputTokens"],
    }
    return request | {"generationConfig": settings}


def fingerprint(request: dict[str, Any], model: str | None = None) -> str:
    """The same page, prompt, model and format always give the same one."""
    whole = json.dumps([model or MODEL, request], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(whole.encode()).hexdigest()


def ask(
    request: dict[str, Any], shape: type[BaseModel] = PageReply, model: str | None = None
) -> Answer:
    started = monotonic()
    try:
        with requests.post(
            URL.format(model=model or MODEL),
            json=request,
            headers={"x-goog-api-key": get_settings().gemini_api_key},
            timeout=SILENCE,
            stream=True,
        ) as response:
            pieces, other = [], b""
            for line in response.iter_lines():
                if monotonic() - started > TIMEOUT:
                    raise requests.Timeout
                if response.ok and line.startswith(b"data:"):
                    pieces.append(json.loads(line[5:]))
                elif not response.ok and len(other) < 100_000:
                    other += line
        body = join(pieces)
    except requests.RequestException, ValueError:
        return Answer("error", problem="The AI didn't answer", retry=True)
    if response.status_code == 429:
        return refused(other.decode(errors="replace"))
    answer = understand(response.status_code, body, shape)
    usage = body["usageMetadata"]
    return replace(
        answer,
        input_tokens=usage.get("promptTokenCount"),
        output_tokens=usage.get("candidatesTokenCount"),
        milliseconds=round((monotonic() - started) * 1000),
    )


def refused(body: str) -> Answer:
    """Google names the limit in an ID such as `GenerateRequestsPerDayPerProjectPerModel`.
    Without a name it is taken for the shorter one. The time to wait is in `"retryDelay": "53s"`."""
    daily = re.search(r"per_?day|daily|quota_exceeded", body, re.IGNORECASE)
    # Google cuts off the part of a second, so "0s" is up to one. Nobody waits longer than a day.
    named = re.search(r'"retryDelay":\s*"(\d{1,5})(?:\.\d+)?s"', body)
    return Answer(
        "error",
        problem="The AI's limit was reached",
        retry=True,
        limit="day" if daily else "minute",
        wait=timedelta(seconds=int(named[1]) + 1) if named else None,
    )


def join(pieces: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Put a reply back together. Without a last piece it has no reason for ending."""
    parts: list[Any] = []
    whole: dict[str, Any] = {"usageMetadata": {}}
    reason = None
    for piece in pieces:
        whole["usageMetadata"] |= piece.get("usageMetadata", {})
        for candidate in piece.get("candidates", [])[:1]:
            parts += candidate.get("content", {}).get("parts", [])
            reason = candidate.get("finishReason", reason)
    whole["candidates"] = [{"content": {"parts": parts}, "finishReason": reason}]
    return whole


def understand(status: int, body: Any, shape: type[BaseModel] = PageReply) -> Answer:
    """Sort an answer into usable or not. Anything unexpected is a failure, never a short result."""
    if status != 200:
        return Answer("error", problem="The AI couldn't answer", retry=status >= 500)
    candidates = body.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts if not part.get("thought")) or None
    reason = candidates[0].get("finishReason")
    if reason in ("MAX_TOKENS", "CONTINUATION"):
        # Asking again would be cut off again.
        return Answer("cut_off", text, "This page holds more than the AI can return")
    if reason is None:
        # The connection closed early. What arrived may look whole, but nobody can say.
        return Answer("error", text, "The AI didn't answer", retry=True)
    if reason != "STOP":
        return Answer("error", text, "The AI declined to read this page")
    try:
        shape.model_validate_json(text or "")
    except ValidationError:
        return Answer("invalid", text, "The AI's answer couldn't be understood", retry=True)
    return Answer("ok", text)
