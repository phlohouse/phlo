"""DuckDBs that are started before anyone asks for them, for SQL that a person wrote.

Starting DuckDB and loading its extensions takes longer than most queries. One from here
has done only that: it has the project's settings, nothing is attached, no secret is
registered in it and no one has used it. Each serves one statement and is then closed, so
nothing can carry over from one person to the next. The next one is started once that
statement is over.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import threading
from typing import TYPE_CHECKING, Any

from phlo_duckdb import engine

if TYPE_CHECKING:
    import duckdb
    from phlo.capabilities.interfaces import EngineAttachment

# A page of Observatory sends about this many statements at the same time.
MAX_READY = 2

_ready: dict[tuple[Any, ...], list[duckdb.DuckDBPyConnection]] = {}
_asked: set[tuple[Any, ...]] = set()
# Only ever tried, never waited for, so a forked child cannot hang on it.
_starting = threading.Lock()


def take(attachment: EngineAttachment) -> duckdb.DuckDBPyConnection:
    """Return a DuckDB for ``attachment`` that nobody used. The caller closes it."""
    directory = engine.get_settings().extension_directory()
    try:
        return _ready[engine.start_key(attachment, directory)].pop()
    except (KeyError, IndexError):
        return engine.start_duckdb(attachment, directory)


def start_next(attachment: EngineAttachment) -> None:
    """Start DuckDBs for the next statements, in the background.

    Not after the first statement: a command that runs one and ends has no use for more.
    """
    directory = engine.get_settings().extension_directory()
    key = engine.start_key(attachment, directory)
    if key not in _asked:
        _asked.add(key)
        return
    if len(_ready.get(key, ())) >= MAX_READY or not _starting.acquire(blocking=False):
        return

    def start() -> None:
        try:
            _close_others(key)
            kept = _ready.setdefault(key, [])
            # What goes wrong here goes wrong for the next statement too, which then says so.
            with contextlib.suppress(Exception):
                while len(kept) < MAX_READY:
                    conn = engine.start_duckdb(attachment, directory)
                    if engine.start_key(attachment, directory) != key:
                        # The settings changed meanwhile, and it may have either.
                        conn.close()
                        break
                    kept.append(conn)
        finally:
            _starting.release()

    # Not a daemon: Python must not end while DuckDB loads an extension.
    # It works in the caller's context, which says which project this is.
    context = contextvars.copy_context()
    thread = threading.Thread(target=context.run, args=(start,), name="duckdb-ready")
    try:
        thread.start()
    except RuntimeError:  # Python is ending.
        _starting.release()


def _close_others(key: tuple[Any, ...]) -> None:
    """Close those that were started with settings that have changed since."""
    for other in list(_ready):
        # One of the process that this one was forked from has none of its threads here.
        if other == key or other[0] != os.getpid():
            continue
        kept = _ready.pop(other, [])
        while kept:
            kept.pop().close()
