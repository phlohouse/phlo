"""Contract for SQL that a person writes to change data, on whichever engine is selected.

Reading and changing are two capabilities on purpose. Everything that only
reads stays on the engine's read-only path (:mod:`phlo.capabilities.read_only_query`).
An engine plugin that can also change data for a person registers a
:class:`SqlWriteEngine` under the ``sql_write`` family, with the same name as
its ``query_engine``. An engine without one can only be read from there.

:func:`phlo.sql_changes.read_change` turns the SQL into a :class:`SqlChange`,
which says what it changes and what it reads. The caller checks both against
the project's rules before it hands the change to the engine.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable
from urllib.parse import quote, unquote

ChangeKind = Literal[
    "insert",
    "update",
    "delete",
    "merge",
    "truncate",
    "create_table",
    "create_view",
    "create_schema",
    "alter_table",
    "alter_view",
    "drop_table",
    "drop_view",
    "drop_schema",
]
# Those that need the rows that are there: which to update, delete or match.
READS_ITS_TARGET: frozenset[ChangeKind] = frozenset({"update", "delete", "merge"})


@dataclass(frozen=True)
class SqlChange:
    """One statement that changes data, with what it changes and what it reads.

    Names are ``schema.table`` in lower case. ``target`` is a schema's name for
    a change to a schema. ``becomes`` is the new name when a table is renamed.
    ``query`` is the query that fills a new table.
    """

    sql: str
    kind: ChangeKind
    target: str
    reads: frozenset[str] = frozenset()
    becomes: str | None = None
    query: str | None = None

    @property
    def of_schema(self) -> bool:
        return self.kind in ("create_schema", "drop_schema")

    @property
    def changes(self) -> tuple[str, ...]:
        """Every table that has to be the caller's to change; ``schema.*`` for a schema."""
        if self.of_schema:
            return (f"{self.target}.*",)
        return (self.target, *((self.becomes,) if self.becomes else ()))


@dataclass(frozen=True)
class SqlChangeResult:
    """What a change did. ``rows`` is how many it touched, where the engine says so."""

    rows: int | None = None


@dataclass(frozen=True)
class ChangedBy:
    """Who asked for a change, for the table's own history."""

    person: str
    said: str = "Changed with SQL"


# An engine with users of its own runs a person's change as this user. The start of
# the name keeps a person apart from the stack's own users, whatever they are called.
_ENGINE_USER = "person:"


def engine_user(person: str) -> str:
    """The user of the engine that a person's change runs as."""
    return _ENGINE_USER + quote(person, safe="@.+-_")


def person_of(user: str | None) -> str | None:
    """The person whose change ``user`` made, or ``None`` when it is a user of the stack."""
    if not user or not user.startswith(_ENGINE_USER):
        return None
    return unquote(user.removeprefix(_ENGINE_USER))


@runtime_checkable
class SqlWriteEngine(Protocol):
    """A query engine's path for the changes that a person writes in SQL.

    ``scope`` is the one of the engine's read-only path, and ``ref`` the branch
    that it reads, for an engine that changes data elsewhere than it reads it.
    A name in the change can hold ``scope`` as its catalogue. ``change`` runs one
    statement in one transaction: all of it happens, or none of it. It raises
    the errors of the read-only path: ``ReadOnlyQueryInvalid`` for SQL that is
    refused before it runs, ``ReadOnlyQueryRejected`` when the engine turns it
    down, ``ReadOnlyQueryLimitExceeded`` when it takes too long, and
    ``ReadOnlyQueryUnavailable`` when the engine cannot be reached.
    """

    sql_dialect: str
    display_name: str

    async def change(
        self,
        change: SqlChange,
        *,
        scope: str,
        ref: str,
        by: ChangedBy,
        seconds: float,
        should_cancel: Callable[[], bool] | None = None,
        on_query_id: Callable[[str], None] | None = None,
    ) -> SqlChangeResult:
        """Make ``change`` in the name of ``by``."""
        ...


__all__ = [
    "READS_ITS_TARGET",
    "ChangeKind",
    "ChangedBy",
    "SqlChange",
    "SqlChangeResult",
    "SqlWriteEngine",
    "engine_user",
    "person_of",
]
