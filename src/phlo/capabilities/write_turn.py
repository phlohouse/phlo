"""Letting a load read its source before it is its turn to write.

An orchestrator that builds several days can have their sources read at the same
time, while the tables still change one day after the other. An asset takes part by
saying so (``RunSpec.fetches_first``) and by calling :func:`await_write_turn` once
its rows are staged, before it looks at the table that it writes.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar

_wait: ContextVar[Callable[[], None] | None] = ContextVar("phlo_write_turn", default=None)


def await_write_turn() -> None:
    """Return once this asset may write; at once where the orchestrator set no turns."""
    wait = _wait.get()
    if wait is not None:
        wait()


@contextmanager
def write_turn(wait: Callable[[], None]) -> Generator[None]:
    """While the block runs an asset, have :func:`await_write_turn` call ``wait``."""
    token = _wait.set(wait)
    try:
        yield
    finally:
        _wait.reset(token)
