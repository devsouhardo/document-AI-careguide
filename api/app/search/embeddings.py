"""Turns a text into a vector, so that texts with a similar meaning are close to each other."""

import json
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Any

import requests

from app.extraction import gemini
from app.extraction.gemini import Answer
from app.jobs import limits
from app.settings import get_settings

MODEL = "gemini-embedding-2"
# How the text is put together. Goes up when `for_invoice` changes.
VERSION = "embed-invoice-v1"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:embedContent"
# The size of the column in `invoices`.
SIZE = 768
# Google makes every vector 1 long. With numbers far beyond that, Postgres can't keep the vector or
# work out how far away it is.
LARGEST = 1000
# Well below the 8,192 tokens the model takes, in any language.
LONGEST = 6000

TIMEOUT = 20
# A person is waiting for this one, and the search by words is already good enough to show.
QUERY_TIMEOUT = 3
NOT_SET_UP = "it isn't set up here"


def for_invoice(
    supplier: str | None, customer: str | None, lines: Sequence[str]
) -> dict[str, Any] | None:
    """What an invoice is about: who, and what was bought. Numbers and dates have no meaning that
    this could find. None when there is nothing to go by."""
    if not (supplier or customer or lines):
        return None
    about = "; ".join([*dict.fromkeys(lines), *([f"for {customer}"] if customer else [])])
    # The words before each part are the ones Google asks for with this model.
    return _request(f"title: {supplier or 'none'} | text: {about[:LONGEST]}")


def for_query(words: str) -> dict[str, Any]:
    return _request(f"task: search result | query: {words}")


def _request(text: str) -> dict[str, Any]:
    return {"content": {"parts": [{"text": text}]}, "outputDimensionality": SIZE}


def ask(request: dict[str, Any], timeout: float = TIMEOUT) -> Answer:
    """One request. The answer's text is the vector, written as Postgres reads it."""
    started = monotonic()
    try:
        response = requests.post(
            URL,
            json=request,
            headers={"x-goog-api-key": get_settings().gemini_api_key},
            timeout=timeout,
        )
        if response.status_code == 429:
            return gemini.refused(response.text)
        if response.status_code != 200:
            return Answer(
                "error", problem="The AI couldn't answer", retry=response.status_code >= 500
            )
        body = response.json()
    except requests.RequestException, ValueError:
        return Answer("error", problem="The AI didn't answer", retry=True)
    return understand(body, round((monotonic() - started) * 1000))


def understand(body: Any, milliseconds: int = 0) -> Answer:
    try:
        numbers = [round(float(number), 7) for number in body["embedding"]["values"]]
        tokens = body.get("usageMetadata", {}).get("promptTokenCount")
    except KeyError, TypeError, ValueError, AttributeError, OverflowError:
        numbers, tokens = [], None
    # NaN and infinity aren't within any size either.
    sane = all(abs(number) <= LARGEST for number in numbers)
    if len(numbers) != SIZE or not sane or not any(numbers):
        return Answer("invalid", problem="The AI's answer couldn't be understood", retry=True)
    text = json.dumps(numbers, separators=(",", ":"))
    return Answer("ok", text, input_tokens=tokens, milliseconds=milliseconds)


# --- What a person searches for -----------------------------------------------------------------


@dataclass(frozen=True)
class Meaning:
    vector: str | None = None
    # Why there is none, to go after "because".
    why: str | None = None


class _Recent:
    """The last searches of this process, so that the next page or another filter costs nothing."""

    def __init__(self, most: int) -> None:
        self.most = most
        self.known: OrderedDict[str, str] = OrderedDict()
        self.lock = Lock()

    def get(self, words: str) -> str | None:
        with self.lock:
            if words in self.known:
                self.known.move_to_end(words)
            return self.known.get(words)

    def keep(self, words: str, vector: str) -> None:
        with self.lock:
            self.known[words] = vector
            while len(self.known) > self.most:
                self.known.popitem(last=False)


recent = _Recent(200)


def of_query(owner: str, words: str) -> Meaning:
    """The vector of what someone searches for, or why there is none. Never raises for the AI:
    the search by words works without it."""
    if not get_settings().gemini_api_key:
        return Meaning(why=NOT_SET_UP)
    words = " ".join(words.split())
    if known := recent.get(words):
        return Meaning(known)
    most = get_settings().searches_a_day_each
    count, today = f"searches:{owner}", limits.day()
    if not limits.reserve(count, today, most):
        return Meaning(why=f"you've reached today's limit of {most} such searches")
    try:
        limits.take_call(MODEL)
    except limits.Paused as pause:
        # Nothing was sent, so it doesn't count for this person.
        limits.give_back(count, today)
        return Meaning(why=_after_because(pause))
    answer = ask(for_query(words), QUERY_TIMEOUT)
    if answer.limit:
        told = limits.refused(MODEL, for_today=answer.limit == "day", wait=answer.wait)
        return Meaning(why=_after_because(told))
    if answer.outcome != "ok" or not answer.text:
        return Meaning(why="the AI didn't answer")
    limits.answered(MODEL)
    recent.keep(words, answer.text)
    return Meaning(answer.text)


def _after_because(pause: limits.Paused) -> str:
    if pause.wait > limits.SHORT:
        return "today's free AI requests are used up"
    return "too many requests were sent in the last minute"
