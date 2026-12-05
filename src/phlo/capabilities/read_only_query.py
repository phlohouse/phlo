"""Contract for read-only, environment-scoped SQL on whichever query engine is selected.

Observatory notebooks (and any other caller that runs a person's SQL) must not
know which engine answers. An engine plugin that can offer a read-only path
registers a :class:`ReadOnlyQueryEngine` under the ``read_only_query`` family
with the same name as its ``query_engine``;
:func:`phlo.capabilities.resolver.resolve_read_only_query` picks the one that
belongs to the selected query engine and refuses (rather than falls back) when
that engine has none.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class ReadOnlyQueryUnavailable(RuntimeError):
    """The read-only path is not set up, or the engine gave no bounded evidence."""


class ReadOnlyQueryRejected(ReadOnlyQueryUnavailable):
    """The engine rejected the SQL; the message excludes raw SQL and engine details."""

    def __init__(self, message: str, *, error_name: str | None = None) -> None:
        super().__init__(message)
        self.error_name = error_name


class ReadOnlyQueryLimitExceeded(RuntimeError):
    """The query exceeded its row, byte or time budget."""


class ReadOnlyQueryInvalid(ValueError):
    """The submitted SQL is not one read-only query for the selected scope."""


@dataclass(frozen=True)
class ReadOnlyQueryBudget:
    """Row, size and time limits for one read-only query."""

    rows: int = 100
    response_bytes: int = 1_048_576
    page_bytes: int = 8_388_608
    seconds: float = 22
    admission_wait: float = 0.25


@runtime_checkable
class ReadOnlyQueryEngine(Protocol):
    """A query engine's isolated, read-only SQL path.

    ``scope`` names what a statement may read (a Trino catalog, a ClickHouse
    database) for one environment and ref. ``validate`` rejects anything that
    is not one read-only query inside that scope and returns the SQL to run.
    ``run`` executes it under the budget and returns
    ``{"columns": [{"name", "type"}], "rows": [{column: value}], "has_more": bool}``
    where ``type`` is the SQL type name in lower case (``date``, ``timestamp``,
    ``decimal(10,2)``), because notebooks turn those back into real values.
    """

    sql_dialect: str
    display_name: str

    def scope(self, env: str, ref: str) -> str:
        """Return the scope for ``env`` at ``ref`` or raise ``ReadOnlyQueryUnavailable``."""
        ...

    def validate(self, sql: str, scope: str) -> str:
        """Return the SQL to run or raise ``ReadOnlyQueryInvalid``."""
        ...

    async def run(
        self,
        sql: str,
        *,
        scope: str,
        limit: int,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Run validated SQL read-only and return bounded columns and rows."""
        ...


__all__ = [
    "ReadOnlyQueryBudget",
    "ReadOnlyQueryEngine",
    "ReadOnlyQueryInvalid",
    "ReadOnlyQueryLimitExceeded",
    "ReadOnlyQueryRejected",
    "ReadOnlyQueryUnavailable",
]
