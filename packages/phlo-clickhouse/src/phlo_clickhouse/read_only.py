"""ClickHouse's read-only query path for Observatory notebooks.

Statements run with the server's ``readonly=1`` and its row, byte and time
limits, on every database but the server's own. ClickHouse has no refs, so it
holds a single environment's data: the project's default environment.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import TYPE_CHECKING, Any

from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
    unreadable_sql,
)
from phlo.config.project import get_default_environment_ref
from phlo.sql_changes import table_sources
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from phlo_clickhouse.resource import ClickHouseResource
from phlo_clickhouse.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Callable

_MAX_SQL_BYTES = 64 * 1024
# The server's own databases: they show its settings, users and everybody's queries.
_SERVER_DATABASES = frozenset({"system", "information_schema"})


def _neutral_type(name: str) -> str:
    """ClickHouse type name as the SQL name notebooks understand (date, timestamp, decimal)."""
    lowered = name.strip().lower()
    for wrapper in ("nullable(", "lowcardinality("):
        if lowered.startswith(wrapper) and lowered.endswith(")"):
            return _neutral_type(lowered[len(wrapper) : -1])
    if lowered.startswith("date32") or lowered == "date":
        return "date"
    if lowered.startswith("datetime"):
        # Such as datetime64(6, 'utc').
        return "timestamp with time zone" if "'" in lowered else "timestamp"
    return lowered


class ClickHouseReadOnlyQuery:
    """Validated, read-only, budgeted SQL on the databases of a ClickHouse server."""

    sql_dialect = "clickhouse"
    display_name = "ClickHouse"

    def scope(self, env: str, ref: str) -> str:
        default, _ = get_default_environment_ref()
        if env != default:
            raise ReadOnlyQueryUnavailable(
                f"ClickHouse serves one environment, {default!r}; {env!r} has no ClickHouse data."
            )
        # The database that a table without one is in.
        return get_settings().clickhouse_db

    def validate(self, sql: str, scope: str) -> str:
        if not sql.strip() or len(sql.encode("utf-8")) > _MAX_SQL_BYTES:
            raise ReadOnlyQueryInvalid("Query must be non-empty and at most 64 KiB.")
        try:
            statements = [s for s in parse(sql, read="clickhouse") if s is not None]
        except SqlglotError as exc:
            raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc
        if len(statements) != 1 or not isinstance(statements[0], exp.Query):
            raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
        statement = statements[0]
        if any(
            isinstance(node, (exp.DDL, exp.DML, exp.Command, exp.Into)) for node in statement.walk()
        ):
            raise ReadOnlyQueryInvalid(
                "SQL mutations are not allowed, including inside query expressions."
            )
        for table in table_sources(statement, "clickhouse"):
            alias = table.args.get("alias")
            # A call such as file('x') can parse as a table with a column-alias list.
            if not isinstance(table.this, exp.Identifier) or (alias and alias.args.get("columns")):
                raise ReadOnlyQueryInvalid("Table functions are not allowed.")
            database = table.db
            if database.lower() in _SERVER_DATABASES or table.catalog:
                raise ReadOnlyQueryInvalid(
                    f"Query references {table.sql(dialect='clickhouse')}, which is not a table "
                    "of this project."
                )
        # Standard SQL, which ClickHouse only has as a function.
        for zoned in list(statement.find_all(exp.AtTimeZone)):
            zoned.replace(exp.func("toTimeZone", zoned.this, zoned.args["zone"]))
        return statement.sql(dialect="clickhouse")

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
        if not 1 <= limit <= budget.rows:
            raise ValueError("Query limit is outside the supported range.")
        query_id = f"phlo-notebook-{uuid.uuid4().hex}"
        if on_query_id is not None:
            on_query_id(query_id)
        task = asyncio.create_task(
            asyncio.to_thread(self._run, sql, scope, limit, budget, query_id)
        )
        deadline = time.monotonic() + budget.seconds
        try:
            while not task.done():
                if should_cancel is not None and should_cancel():
                    await asyncio.to_thread(self._kill, scope, query_id)
                    raise ReadOnlyQueryUnavailable("The query was cancelled.")
                if time.monotonic() >= deadline:
                    await asyncio.to_thread(self._kill, scope, query_id)
                    raise ReadOnlyQueryLimitExceeded(
                        "The query exceeded its execution time budget."
                    )
                await asyncio.wait({task}, timeout=0.25)
            return task.result()
        finally:
            if not task.done():
                task.cancel()

    def _kill(self, scope: str, query_id: str) -> None:
        """Stop a running statement on the server; best effort, the budget still bounds it."""
        client = ClickHouseResource(database=scope).get_client()
        try:
            client.command("KILL QUERY WHERE query_id = {id:String}", parameters={"id": query_id})
        # reason: best effort; the server's own time limit still bounds the query
        except Exception:  # noqa: BLE001
            pass
        finally:
            client.close()

    def _run(
        self, sql: str, scope: str, limit: int, budget: ReadOnlyQueryBudget, query_id: str
    ) -> dict[str, Any]:
        client = ClickHouseResource(database=scope).get_client()
        settings = {
            "readonly": 1,
            # Standard outer joins: unmatched columns are NULL, not the
            # type's default, so a query reads the same as on other engines.
            "join_use_nulls": 1,
            # ClickHouse reads 256 KB and 50,000 parts of SQL by default. The answers
            # of the ai_ functions are in the SQL, and other engines take about 1 MB.
            "max_query_size": 4 * 1024 * 1024,
            "max_ast_elements": 500_000,
            "max_execution_time": max(1, int(budget.seconds)),
            "max_result_bytes": budget.response_bytes,
            "result_overflow_mode": "throw",
        }
        try:
            # One extra row tells has_more; the server stops there instead of the
            # byte budget turning a large result into an error.
            result = client.query(
                f"SELECT * FROM ({sql}) LIMIT {limit + 1}",
                settings={"query_id": query_id, **settings},
            )
            columns = [
                (name, getattr(dtype, "name", None) or str(dtype))
                for name, dtype in zip(result.column_names, result.column_types, strict=True)
            ]
            if not columns:
                # A result without rows does not say which columns it has.
                described = client.query(f"DESCRIBE TABLE ({sql})", settings=settings)
                columns = [(str(row[0]), str(row[1])) for row in described.result_rows]
        except ReadOnlyQueryRejected:
            raise
        except Exception as exc:  # the driver raises its own error types
            raise ReadOnlyQueryRejected(
                f"ClickHouse rejected the query ({type(exc).__name__}).",
                error_name=type(exc).__name__,
            ) from exc
        finally:
            client.close()
        names = [name for name, _ in columns]
        return {
            "columns": [{"name": name, "type": _neutral_type(kind)} for name, kind in columns],
            "rows": [dict(zip(names, row, strict=True)) for row in result.result_rows[:limit]],
            "has_more": len(result.result_rows) > limit,
        }
