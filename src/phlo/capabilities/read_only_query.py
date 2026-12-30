"""Contract for read-only, environment-scoped SQL on whichever query engine is selected.

The Observatory Query page, notebooks (and any other caller that runs a person's SQL) must not
know which engine answers. An engine plugin that can offer a read-only path
registers a :class:`ReadOnlyQueryEngine` under the ``read_only_query`` family
with the same name as its ``query_engine``;
:func:`phlo.capabilities.resolver.resolve_read_only_query` picks the one that
belongs to the selected query engine and refuses (rather than falls back) when
that engine has none.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable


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


def unreadable_sql(error: Exception) -> str:
    """Say where a parser stopped, from the places it puts on its error (``errors``)."""
    places = getattr(error, "errors", None) or [{}]
    near, line = places[0].get("highlight"), places[0].get("line")
    if near and line:
        return f"This SQL is not complete or has a mistake near {near!r}, on line {line}."
    return "This SQL is not complete or has a mistake. A quote or a bracket may still be open."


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

    ``scope`` names what a statement may read (a Trino catalogue, a ClickHouse
    database) for one environment and ref. ``validate`` rejects anything that
    is not one read-only query inside that scope and returns the SQL to run.
    ``run`` executes it under the budget and returns
    ``{"columns": [{"name", "type"}], "rows": [{column: value}], "has_more": bool}``
    where ``type`` is the SQL type name in lower case (``date``, ``timestamp``,
    ``timestamp with time zone``, ``decimal(10,2)``), because notebooks turn those back into real values.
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
        on_query_id: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Run validated SQL read-only and return bounded columns and rows.

        ``on_query_id`` receives the engine's own id for the statement, when it
        has one, so query evidence can point at the engine's records.
        """
        ...


@dataclass(frozen=True)
class ReadOnlyCatalogRelations:
    """SQL for what an engine holds in one scope, each readable with its own ``run``.

    The Query page builds its catalogue browser and search on these, filtering
    and paging them as subqueries, so every engine answers with the same
    columns:

    - ``schemas``: ``schema_name``
    - ``tables``: ``table_schema``, ``table_name``, ``table_type`` (``VIEW`` for views)
    - ``columns``: ``table_schema``, ``table_name``, ``column_name``,
      ``data_type``, ``is_nullable`` (``YES``/``NO``), ``ordinal_position``
    """

    schemas: str
    tables: str
    columns: str


@dataclass(frozen=True)
class TableDescription:
    """What an engine can say about a table or view beyond its columns."""

    ddl: str | None = None
    comment: str | None = None
    column_comments: dict[str, str] = field(default_factory=dict)
    row_count: int | None = None
    snapshot_id: str | None = None
    committed_at: str | None = None


@runtime_checkable
class ReadOnlyCatalog(Protocol):
    """Optional: a read-only engine that can list and describe what it holds.

    An engine that implements this gets the Query page's catalogue browser,
    search, table details and data preview; one that does not still runs
    queries there.
    """

    def catalog_relations(self, scope: str) -> ReadOnlyCatalogRelations:
        """Return the metadata relations for ``scope``."""
        ...

    async def describe_table(
        self, scope: str, schema: str, table: str, kind: str, columns: list[tuple[str, str | None]]
    ) -> TableDescription:
        """Return the definition, comments and size the engine knows for one table or view.

        ``kind`` is ``table`` or ``view``; ``columns`` are its (name, type) pairs.
        Anything the engine cannot answer stays ``None``.
        """
        ...


@runtime_checkable
class ReadOnlyExplain(Protocol):
    """Optional: a read-only engine that can show the plan for a validated query."""

    async def explain(
        self,
        sql: str,
        *,
        scope: str,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None = None,
        on_query_id: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Return the plan for validated SQL in the same shape as ``run``."""
        ...


@runtime_checkable
class ReadOnlyQueryPreflight(Protocol):
    """Optional: local setup checks an engine's read-only path needs before it is used.

    Each check is ``{"state", "reason_code", "message", "remediation"}`` with
    ``state`` one of ``configured``, ``disabled`` or ``unavailable``.
    """

    def preflight(self, env: str) -> list[dict[str, str]]:
        """Return the checks for ``env``; any state but ``configured`` blocks queries."""
        ...


__all__ = [
    "ReadOnlyCatalog",
    "ReadOnlyCatalogRelations",
    "ReadOnlyExplain",
    "ReadOnlyQueryBudget",
    "ReadOnlyQueryEngine",
    "ReadOnlyQueryInvalid",
    "ReadOnlyQueryLimitExceeded",
    "ReadOnlyQueryPreflight",
    "ReadOnlyQueryRejected",
    "ReadOnlyQueryUnavailable",
    "TableDescription",
]
