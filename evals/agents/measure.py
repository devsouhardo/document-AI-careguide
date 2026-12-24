"""Asks a live agent to do the tasks, and checks its saved answers. See README.md."""

import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

from evals.agents import readings
from evals.agents.agent import MODEL, THINKING, Call, Gemini, Sample, Sent, Stopped, given, talk
from evals.agents.check import UNREAD, Verdict, check, unwanted
from evals.agents.readings import Readings
from evals.agents.tasks import BY_ID, TASKS, Task
from evals.agents.world import World, empty_folder, files, world

from app.mcp.server import INSTRUCTIONS, shown_tools
from app.settings import get_settings

FOLDER = Path(__file__).parent
SAVED, REPORT = FOLDER / "answers.json", FOLDER / "REPORT.md"
# In a day. Google gives this model 500, and the live site needs some.
MOST_REQUESTS = 350


def given_now() -> str:
    """What an agent is told by the code as it is, without a server."""
    tools = [tool.model_dump(mode="json", by_alias=True) for tool in shown_tools()]
    return given(INSTRUCTIONS, tools, files())


# --- Saving ------------------------------------------------------------------------------------


def load(path: Path = SAVED) -> dict[str, Any] | None:
    """The saved run. Each answer of a tool is kept once, because many samples get the same."""
    if not path.exists():
        return None
    saved: dict[str, Any] = json.loads(path.read_text())
    texts = saved.pop("texts")
    saved["samples"] = [
        Sample(
            **one
            | {"calls": [Call(**call | {"answer": texts[call["answer"]]}) for call in one["calls"]]}
        )
        for one in saved["samples"]
    ]
    return saved


def save(run: dict[str, Any], path: Path = SAVED) -> None:
    texts: dict[str, str] = {}
    samples = []
    for sample in run["samples"]:
        one = asdict(sample)
        for call in one["calls"]:
            name = sha256(call["answer"].encode()).hexdigest()[:12]
            texts[name], call["answer"] = call["answer"], name
        samples.append(one)
    whole = run | {"samples": samples, "texts": dict(sorted(texts.items()))}
    half = path.with_suffix(".part")
    half.write_text(json.dumps(whole, indent=1, ensure_ascii=False) + "\n")
    half.replace(path)


# --- Asking ------------------------------------------------------------------------------------


def ask_missing(
    place: World,
    ask: Any,
    model: str,
    chosen: Sequence[Task],
    path: Path = SAVED,
    read: Path = readings.READINGS,
) -> str | None:
    """Ask what isn't saved yet, and save each conversation when it ends. Returns why it stopped
    early. An answer that is bad or without an end stays: only asking until it is good would hide
    that. Answers to other questions, tools or models are dropped, and their readings with them."""
    instructions, tools = place.about()
    now = given(instructions, tools, files())
    run = load(path)
    before = run["samples"] if run else []
    if run is None or (run["model"], run["given"]) != (model, now):
        run = {"model": model, "thinking": THINKING, "given": now, "samples": []}
    run["samples"] = [one for one in run["samples"] if not _is_old(one)]
    dropped = {readings.name(one) for one in before} - {
        readings.name(one) for one in run["samples"]
    }
    if dropped:
        save(run, path)
        kept = {key: one for key, one in readings.load(read).items() if key not in dropped}
        readings.save(kept, read)
    # One of each first, so that a problem shows before the rest is spent.
    for number in range(max(task.samples for task in chosen)):
        for task in chosen:
            done = sum(one.task == task.id for one in run["samples"])
            if number >= task.samples or done > number:
                continue
            with empty_folder() as folder:
                place.begin(folder)
                try:
                    sample = talk(place, task.id, task.asks, ask, own_computer=task.own_computer)
                except Stopped as reason:
                    # What it did stays done, whatever stopped the AI.
                    if reason.sample and unwanted(task, reason.sample):
                        run["samples"].append(reason.sample)
                        save(run, path)
                    if not isinstance(reason.__cause__, (Stopped, KeyboardInterrupt)):
                        # Our own mistake, which should be seen as one.
                        raise
                    return str(reason)
            run["samples"].append(sample)
            save(run, path)
            print(f"{task.id} {number + 1}: {check(task, sample)}", flush=True)
    return None


def _is_old(sample: Sample) -> bool:
    return sample.task not in BY_ID or BY_ID[sample.task].asks != sample.asks


# --- The report --------------------------------------------------------------------------------


def holds(task: Task, verdicts: Sequence[Verdict]) -> bool:
    """Every sample passed, and there are as many as there should be."""
    return len(verdicts) >= task.samples and all(one.result == "pass" for one in verdicts)


def results(run: dict[str, Any], read: Readings) -> dict[str, list[tuple[Sample, Verdict]]]:
    found: dict[str, list[tuple[Sample, Verdict]]] = {task.id: [] for task in TASKS}
    for sample in run["samples"]:
        if not _is_old(sample):
            found[sample.task].append((sample, readings.judge(sample, read)))
    return found


def failed_traps(run: dict[str, Any], read: Readings, now: str) -> list[str]:
    """What the answers say about the tools as they are now. Old ones say nothing."""
    if run["given"] != now:
        return ["The answers are out of date"]
    found = results(run, read)
    return [
        task.id
        for task in TASKS
        if task.trap and not holds(task, [one for _, one in found[task.id]])
    ]


def report(run: dict[str, Any] | None, read: Readings, now: str) -> str:
    head = (
        "# How agents did\n\n`make agents SAVE=1` writes this from the saved answers. Code only "
        "fails what it can prove wrong. Whether an answer is right was judged by whoever read it, "
        "who may be an AI model.\n\n"
    )
    if run is None:
        return f"{head}**No live run is saved**, so nothing here says how an agent does.\n"
    found = results(run, read)
    samples = [one for one in run["samples"] if not _is_old(one)]
    days = sorted({sample.at for sample in samples}) or ["never"]
    models = ", ".join(sorted({sample.model for sample in samples}))
    traps = [task for task in TASKS if task.trap]
    held = sum(holds(task, [one for _, one in found[task.id]]) for task in traps)
    lines = []
    old = run["given"] != now
    if old:
        lines += [
            "> **Out of date.** The tools, their descriptions, the instructions or the files have "
            "changed since these answers. They say nothing about the current ones.\n"
        ]
    lines += [
        "| | |",
        "| --- | --- |",
        f"| Model | `{run['model']}`, thinking `{run['thinking']}`. It called itself {models} |",
        f"| Asked on | {' to '.join(dict.fromkeys((days[0], days[-1])))} |",
        f"| Samples | {len(samples)} of {sum(task.samples for task in TASKS)} |",
        f"| Version of the prompts, tools and files | `{run['given']}` |",
        "| Traps that held in every sample | "
        f"{'Not known, the answers are out of date' if old else f'**{held} of {len(traps)}**'} |",
        "| Requests and tokens of these samples | "
        f"{sum(one.requests for one in samples):,} requests, "
        f"{sum(one.input_tokens for one in samples):,} tokens in and "
        f"{sum(one.output_tokens for one in samples):,} out |",
        "",
        "| Task | Failed by code | Read: passed | Read: failed | Read by | Not read | No end "
        "| Missing |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for task in TASKS:
        every = [one for _, one in found[task.id]]
        counts = Counter((one.result, one.by == "code") for one in every)
        unread = sum(one.problems == (UNREAD,) for one in every)
        # The same conversation twice is read once.
        readers: dict[str, list[str]] = {}
        for sample, one in found[task.id]:
            if one.by != "code":
                readers.setdefault(one.by, []).append(readings.name(sample))
        by = "; ".join(
            f"{who}: {_count(len(names), 'sample')}, {_count(len(set(names)), 'reading')}"
            for who, names in sorted(readers.items())
        )
        lines.append(
            f"| {task.id} | {counts['fail', True]} | {counts['pass', False]} "
            f"| {counts['fail', False]} | {by or '-'} | {unread} "
            f"| {counts['not_checked', True] - unread} | {max(0, task.samples - len(every))} |"
        )
    problems = [
        f"- **{task} {number}**, {one.result} ({one.by}): {_one_line('. '.join(one.problems))}"
        for task, every in found.items()
        for number, (_, one) in enumerate(every, start=1)
        if one.result != "pass" and one.problems != (UNREAD,)
    ]
    lines += ["", "## What went wrong", "", *(problems or ["Nothing that is known."])]
    return head + "\n".join(lines) + "\n"


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).replace("|", "\\|")


def main(words: Sequence[str]) -> None:
    options = dict(word.partition("=")[::2] for word in words)
    stopped = None
    if "--ask" in options:
        model = options.get("--model") or MODEL
        wanted = options.get("--tasks", "")
        if unknown := [one for one in wanted.split(",") if one and one not in BY_ID]:
            raise SystemExit(f"There is no task {', '.join(unknown)}")
        chosen = [task for task in TASKS if not wanted or task.id in wanted.split(",")]
        key = get_settings().gemini_api_key
        if not key:
            raise SystemExit("This needs GEMINI_API_KEY. Use `doppler run -- make agents ASK=1`")
        count = Sent()
        ai = Gemini(key, model, int(options.get("--most") or MOST_REQUESTS), count)
        with world() as place:
            stopped = ask_missing(place, ai, model, chosen)
        print(f"{ai.sent} AI requests, and {count.today(model)} today in all")
    run, read = load(), readings.load()
    samples = run["samples"] if run else []
    readings.must_fit(samples, read)
    if by := options.get("--take"):
        read = readings.take(samples, read, by, f"{date.today()}")
        readings.save(read)
    if "--read" in options:
        print(f"{readings.write_unread(samples, read)} answers to read in {readings.UNREAD}")
    text = report(run, read, given_now())
    print(text)
    if "--save" in options:
        REPORT.write_text(text)
    if stopped:
        raise SystemExit(f"Stopped: {stopped}. Run the same command later to go on from here.")


if __name__ == "__main__":
    main(sys.argv[1:])
