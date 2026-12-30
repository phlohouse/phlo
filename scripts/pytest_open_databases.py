"""Pytest plugin that says who opened an SQLite database that nobody closed.

Since Python 3.13 such a connection warns when it is collected, which fails whichever test
runs then. Run with ``-p scripts.pytest_open_databases`` to have that failure name the test
and the code that opened it.
"""

from __future__ import annotations

import sqlite3
import sqlite3.dbapi2
import threading
import traceback
import weakref
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator

_connect = sqlite3.connect
_running = "no test"
_left_open: list[str] = []


class _Connection(sqlite3.Connection):
    known: dict[str, Any]

    def close(self) -> None:
        super().close()
        self.known["closed"] = True


def _dropped(known: dict[str, Any]) -> None:
    if not known["closed"]:
        _left_open.append(f"Opened in {known['test']}, on {known['thread']}:\n{known['by']}")


def _recorded(*args: Any, **kwargs: Any) -> sqlite3.Connection:
    if "factory" in kwargs or len(args) > 5:
        return _connect(*args, **kwargs)
    opened = _connect(*args, factory=_Connection, **kwargs)
    # Without the lines of code, which would have to be read from the files each time.
    calls = traceback.StackSummary.extract(traceback.walk_stack(None), limit=40, lookup_lines=False)
    opened.known = {
        "closed": False,
        "test": _running,
        "thread": threading.current_thread().name,
        "by": "\n".join(f"  {call.filename}:{call.lineno} in {call.name}" for call in calls),
    }
    weakref.finalize(opened, _dropped, opened.known).atexit = False
    return opened


def pytest_configure() -> None:
    recorded: Any = _recorded
    sqlite3.connect = sqlite3.dbapi2.connect = recorded


def pytest_unconfigure() -> None:
    sqlite3.connect = sqlite3.dbapi2.connect = _connect


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logstart(nodeid: str) -> None:
    global _running
    _running = nodeid


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport() -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if report.failed and _left_open:
        report.sections.append(("Databases left open", "\n".join(_left_open)))
        _left_open.clear()
    return report
