"""Opens files in a second process, which can be stopped. See docs/files.md.

A library that reads files can hang, run out of memory or crash on a bad one. Here that costs one
task, not the worker.
"""

import contextlib
import logging
import multiprocessing
import os
import resource
import signal
import sys
import threading
from collections.abc import Callable
from multiprocessing.connection import Connection
from multiprocessing.context import SpawnProcess
from typing import Any

from app.files.page import UnreadableFile
from app.jobs import JobError
from app.logs import where

log = logging.getLogger("files")

# A page takes well under a second. The largest spreadsheet takes about 20 on a fast machine.
SECONDS = 90
# The worker has 1 GB for itself and this process together.
MEMORY = 600 * 1024 * 1024

_context = multiprocessing.get_context("spawn")
_lock = threading.Lock()
_helper: tuple[SpawnProcess, Connection] | None = None


def run[R](work: Callable[..., R], *args: object) -> R:
    """Do this in the other process. A file that hangs or crashes it is tried again, then fails."""
    outcome, result = _ask(work, args)
    if outcome == "memory":
        # Files opened earlier may have left too little. Only a fresh process can tell.
        stop()
        outcome, result = _ask(work, args)
    if outcome == "memory":
        stop()
        raise UnreadableFile("This file needs too much memory to open")
    if outcome == "unreadable":
        raise UnreadableFile(result)
    if outcome == "error":
        log.error("Opening a file failed: %s", result)
        raise JobError("Something went wrong while opening this", retry=True)
    done: R = result
    return done


def _ask(work: Callable[..., Any], args: tuple[object, ...]) -> tuple[str, Any]:
    with _lock:
        try:
            pipe = _ready()
            pipe.send((work, args, SECONDS))
            if not pipe.poll(SECONDS):
                stop()
                raise JobError("This file takes too long to open", retry=True)
            answer: tuple[str, Any] = pipe.recv()
        except (EOFError, OSError) as error:
            stop()
            raise JobError("This file crashes the program that opens it", retry=True) from error
    return answer


def stop() -> None:
    """End the other process now, whatever it is doing. The next file starts a new one."""
    global _helper
    if _helper:
        process, pipe = _helper
        _helper = None
        process.kill()
        process.join()
        pipe.close()


def _ready() -> Connection:
    global _helper
    if _helper is None:
        ours, theirs = _context.Pipe()
        process = _context.Process(target=_serve, args=(theirs, MEMORY), daemon=True)
        process.start()
        # Only the other process holds this end now, so its death closes the pipe.
        theirs.close()
        _helper = process, ours
    return _helper[1]


def _serve(pipe: Connection, memory: int) -> None:
    """What runs in the other process: one piece of work after another."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # The libraries warn about a file with its own words, such as the value of a cell, and this
    # process has nothing else to say: what happens goes back through the pipe.
    with open(os.devnull, "w") as nowhere:
        os.dup2(nowhere.fileno(), 1)
        os.dup2(nowhere.fileno(), 2)
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
    # The worker went away when nothing more can be received.
    with contextlib.suppress(EOFError):
        while True:
            work, args, seconds = pipe.recv()
            # Ends this process even if the worker is no longer there to stop it.
            signal.alarm(seconds + 5)
            answer = _outcome(work, args)
            try:
                pipe.send(answer)
            except MemoryError:
                pipe.send(("memory", None))
            del answer
            signal.alarm(0)


def _outcome(work: Callable[..., Any], args: tuple[object, ...]) -> tuple[str, Any]:
    try:
        return "done", work(*args)
    except UnreadableFile as error:
        return "unreadable", str(error)
    except MemoryError:
        return "memory", None
    except Exception as error:
        # An error's message may quote the file, so keep only its type and where it happened.
        return "error", where(error)
