"""Who reads tables through phlo now, so that ``access_policies`` apply to the right people.

An engine with no users of its own, or one that phlo signs in to as itself,
cannot tell who asks. Whatever serves a person says so here before it reads:

    with reading_as(reader):
        engine.preview(...)

Where nobody said who reads, :func:`current_reader` is ``None``, and every
policy applies.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


@dataclass(frozen=True, slots=True)
class Reader:
    """Who reads tables, as far as phlo knows: their names, and their roles.

    ``roles`` are all the roles they have. ``working_as`` are the ones that count
    now: fewer than they have, or others when an administrator looks as someone else.
    """

    names: frozenset[str]
    roles: frozenset[str]
    working_as: frozenset[str]


# A function, so that nobody is looked up for a request that reads no table.
_reader: ContextVar[Callable[[], Reader | None] | None] = ContextVar("phlo_reader", default=None)


def current_reader() -> Reader | None:
    """Who reads now, or ``None`` when that is not known."""
    who = _reader.get()
    return who() if who is not None else None


@contextmanager
def reading_as(who: Reader | Callable[[], Reader | None] | None) -> Generator[None]:
    """Read for ``who`` in this block, and in the tasks and threads that it starts."""
    token = _reader.set((lambda: who) if isinstance(who, Reader) else who)
    try:
        yield
    finally:
        _reader.reset(token)
