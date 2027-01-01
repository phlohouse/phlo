"""Pytest plugin that fails a test file which leaves the process changed.

A test that passes alone and fails beside another file has met what that file left
behind. Run with ``-p scripts.pytest_leaks`` to see what a file leaves: the last test
of the file gets an error that names each change. With several workers, add
``--dist loadfile``, so that each file runs whole on one of them.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections.abc import Generator
from concurrent.futures import thread as executor
from pathlib import Path

import psutil
import pytest

_BEFORE = pytest.StashKey[dict[str, dict[str, object]]]()


# What a file may start, and then lives as long as the process: Python's own helpers for
# multiprocessing, and the one thread on which fsspec runs every filesystem call.
_KEPT_PROCESSES = ("multiprocessing.resource_tracker", "multiprocessing.forkserver")
_KEPT_THREADS = ("fsspecIO", "observe-core-")
# How long a thread or process that is already ending gets for it.
_GRACE_SECONDS = 2.0


def _lives_on(child: psutil.Process) -> bool:
    try:
        return any(kept in arg for arg in child.cmdline() for kept in _KEPT_PROCESSES)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def _waits_in_a_pool(thread: threading.Thread) -> bool:
    """Whether it is an idle worker that asyncio or AnyIO keeps for the next file's calls."""
    anyio_pool = getattr(thread, "pool", None)
    return thread in executor._threads_queues or thread in getattr(anyio_pool, "idle_workers", ())


def process_state() -> dict[str, dict[str, object]]:
    """Read the state that tests share: each kind maps a name to its value."""
    return {
        "environment": {
            name: value for name, value in os.environ.items() if name != "PYTEST_CURRENT_TEST"
        },
        "working directory": {"cwd": Path.cwd()},
        "signal handler": {
            signal.Signals(number).name: signal.getsignal(number)
            for number in signal.valid_signals()
            if number in signal.Signals.__members__.values()
        },
        "root log handler": {
            repr(handler): handler
            for handler in logging.getLogger().handlers
            if not type(handler).__module__.startswith("_pytest")
        },
        "thread": {
            f"{thread.name} ({thread.ident})": thread
            for thread in threading.enumerate()
            if not _waits_in_a_pool(thread) and not thread.name.startswith(_KEPT_THREADS)
        },
        "child process": {
            str(child.pid): child for child in psutil.Process().children() if not _lives_on(child)
        },
    }


def _wait_for_ending(before: dict[str, dict[str, object]]) -> None:
    """Let the threads and processes that the file started, and already stopped, end."""
    deadline = time.monotonic() + _GRACE_SECONDS
    now = process_state()
    for name in now["thread"].keys() - before["thread"].keys():
        thread = now["thread"][name]
        if isinstance(thread, threading.Thread):
            thread.join(max(0.0, deadline - time.monotonic()))
    started = [
        child
        for pid, child in now["child process"].items()
        if pid not in before["child process"] and isinstance(child, psutil.Process)
    ]
    psutil.wait_procs(started, timeout=max(0.0, deadline - time.monotonic()))


def changes(before: dict[str, dict[str, object]], after: dict[str, dict[str, object]]) -> list[str]:
    """Name what differs, without values: an environment variable can hold a secret."""
    return [
        f"{kind} {name}: {'added' if name not in old else 'removed' if name not in new else 'changed'}"
        for kind, old in before.items()
        for new in (after[kind],)
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name) or (name in old) != (name in new)
        # One that an earlier file left behind may end during this one.
        if name in new or kind not in {"thread", "child process"}
    ]


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None]:
    if _BEFORE not in item.session.stash:
        item.session.stash[_BEFORE] = process_state()
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None]:
    if nextitem is not None and nextitem.path == item.path:
        return (yield)
    before = item.session.stash[_BEFORE]
    # Dropped first: a teardown that raises must not leave it for the next file.
    del item.session.stash[_BEFORE]
    result = yield
    _wait_for_ending(before)
    if left := changes(before, process_state()):
        pytest.fail(
            f"{item.path.name} leaves the process changed:\n" + "\n".join(left), pytrace=False
        )
    return result
