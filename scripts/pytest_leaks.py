"""Pytest plugin that fails a test file which leaves the process changed.

A test that passes alone and fails beside another file has met what that file left
behind. Run a file with ``-n 0 -p scripts.pytest_leaks`` to see what it leaves: the
last test of the file gets an error that names each change.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
from collections.abc import Generator
from concurrent.futures import thread as executor
from pathlib import Path

import psutil
import pytest

_BEFORE = pytest.StashKey[dict[str, dict[str, object]]]()


def _is_resource_tracker(child: psutil.Process) -> bool:
    """Ignore Python's own multiprocessing resource_tracker helper process."""
    try:
        return any("multiprocessing.resource_tracker" in arg for arg in child.cmdline())
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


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
            # A pool keeps its idle workers, and asyncio keeps a pool, until the process ends.
            if thread not in executor._threads_queues
        },
        "child process": {
            str(child.pid): child
            for child in psutil.Process().children()
            if not _is_resource_tracker(child)
        },
    }


def changes(before: dict[str, dict[str, object]], after: dict[str, dict[str, object]]) -> list[str]:
    """Name what differs, without values: an environment variable can hold a secret."""
    return [
        f"{kind} {name}: {'added' if name not in old else 'removed' if name not in new else 'changed'}"
        for kind, old in before.items()
        for new in (after[kind],)
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name) or (name in old) != (name in new)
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
    if left := changes(before, process_state()):
        pytest.fail(
            f"{item.path.name} leaves the process changed:\n" + "\n".join(left), pytrace=False
        )
    return result
