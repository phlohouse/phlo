"""DuckDB's read-only query path for Observatory notebooks.

Each statement runs on a fresh connection that attaches the table store read
only, then turns off file-system access and locks the configuration, so a
query can read the lake's tables and nothing else: no files, no other
databases, no settings changes. SQL is also checked before it runs: one query,
no mutations, no table functions, and only the lake's catalog. The lake has no
refs, so it serves a single environment: the project's default one.

``access_policies`` in ``phlo.yaml`` apply to every query here, whoever runs
it (see ``phlo_duckdb.access_policies``); a two-part name that reaches another
attached database, such as the DuckLake catalogue, is refused.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from typing import Any

from sqlglot import exp, parse
from sqlglot.errors import ParseError

from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.config.project import get_default_environment
from phlo_duckdb import access_policies
from phlo_duckdb.access_policies import AccessPolicyViolation, LakeLayout, apply_access_policies
from phlo_duckdb.engine import open_connection, table_store_attachment

_MAX_SQL_BYTES = 64 * 1024


def _neutral_type(name: str) -> str:
    """DuckDB type name as the SQL name notebooks understand."""
    lowered = name.strip().lower()
    if lowered.startswith("timestamp"):
        return "timestamp"
    if lowered in {"varchar", "text", "string"}:
        return "varchar"
    return lowered


class DuckDBReadOnlyQuery:
    """Validated, read-only, budgeted SQL on the attached table store."""

    sql_dialect = "duckdb"
    display_name = "DuckDB"

    def scope(self, env: str, ref: str) -> str:
        default = get_default_environment()
        if env != default:
            raise ReadOnlyQueryUnavailable(
                f"The DuckDB lake serves one environment, {default!r}; {env!r} has no data here."
            )
        if ref not in ("", "main"):
            raise ReadOnlyQueryUnavailable(f"The DuckDB lake has no refs; {ref!r} cannot be read.")
        try:
            return table_store_attachment(read_only=True).alias
        except Exception as exc:  # the table store explains what is missing
            raise ReadOnlyQueryUnavailable(str(exc)) from exc

    def validate(self, sql: str, scope: str) -> str:
        if not sql.strip() or len(sql.encode("utf-8")) > _MAX_SQL_BYTES:
            raise ReadOnlyQueryInvalid("Query must be non-empty and at most 64 KiB.")
        try:
            statements = [s for s in parse(sql, read="duckdb") if s is not None]
        except ParseError as exc:
            raise ReadOnlyQueryInvalid("SQL could not be parsed.") from exc
        if len(statements) != 1 or not isinstance(statements[0], exp.Query):
            raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
        statement = statements[0]
        if any(
            isinstance(node, (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Pragma))
            for node in statement.walk()
        ):
            raise ReadOnlyQueryInvalid(
                "SQL mutations are not allowed, including inside query expressions."
            )
        ctes = {cte.alias_or_name for cte in statement.find_all(exp.CTE)}
        for table in statement.find_all(exp.Table):
            if not isinstance(table.this, exp.Identifier):
                raise ReadOnlyQueryInvalid("Table functions are not allowed.")
            if not table.db and table.name in ctes:
                continue
            if "/" in table.name or table.name.endswith((".parquet", ".csv", ".json")):
                raise ReadOnlyQueryInvalid("Reading files is not allowed.")
            if table.catalog and table.catalog != scope:
                raise ReadOnlyQueryInvalid(
                    f"Query references catalog {table.catalog!r}, outside this environment. "
                    f"Leave the catalog out, or use {scope!r}."
                )
        return statement.sql(dialect="duckdb")

    async def run(
        self,
        sql: str,
        *,
        scope: str,
        limit: int,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        if not 1 <= limit <= budget.rows:
            raise ValueError("Query limit is outside the supported range.")
        holder: dict[str, Any] = {}
        ready = threading.Event()
        task = asyncio.create_task(asyncio.to_thread(self._run, sql, limit, holder, ready))
        deadline = time.monotonic() + budget.seconds
        try:
            while not task.done():
                if should_cancel is not None and should_cancel():
                    self._interrupt(holder, ready)
                    raise ReadOnlyQueryUnavailable("The query was cancelled.")
                if time.monotonic() >= deadline:
                    self._interrupt(holder, ready)
                    raise ReadOnlyQueryLimitExceeded(
                        "The query exceeded its execution time budget."
                    )
                await asyncio.wait({task}, timeout=0.25)
            result = task.result()
        finally:
            if not task.done():
                task.cancel()
        if len(str(result).encode("utf-8")) > budget.response_bytes:
            raise ReadOnlyQueryLimitExceeded("The query result exceeded its size budget.")
        return result

    @staticmethod
    def _interrupt(holder: dict[str, Any], ready: threading.Event) -> None:
        if ready.wait(timeout=1) and holder.get("conn") is not None:
            try:
                holder["conn"].interrupt()
            except Exception:  # noqa: BLE001  # reason: best effort; the connection closes anyway
                pass

    @staticmethod
    def _run(
        sql: str, limit: int, holder: dict[str, Any], ready: threading.Event
    ) -> dict[str, Any]:
        try:
            policies = access_policies.configured_policies()
        except ValueError as exc:
            ready.set()
            raise ReadOnlyQueryUnavailable(
                f"access_policies in phlo.yaml are invalid, so nothing is served: {exc}"
            ) from exc
        try:
            attachment = table_store_attachment(read_only=True)
            conn = open_connection(attachment)
        except Exception as exc:
            ready.set()
            raise ReadOnlyQueryUnavailable("The DuckDB lake could not be opened.") from exc
        holder["conn"] = conn
        ready.set()
        try:
            conn.execute("SET enable_external_access = false")
            conn.execute("SET lock_configuration = true")
            try:
                sql = apply_access_policies(sql, policies, LakeLayout.read(conn, attachment.alias))
            except AccessPolicyViolation as exc:
                raise ReadOnlyQueryInvalid(str(exc)) from exc
            try:
                cursor = conn.execute(f"SELECT * FROM ({sql}) AS phlo_query LIMIT {limit + 1}")
                description = cursor.description or []
                rows = cursor.fetchall()
            except Exception as exc:  # the driver raises its own error types
                raise ReadOnlyQueryRejected(
                    "DuckDB rejected the query.", error_name=type(exc).__name__
                ) from exc
        finally:
            conn.close()
        names = [column[0] for column in description]
        return {
            "columns": [
                {"name": name, "type": _neutral_type(str(column[1]))}
                for name, column in zip(names, description, strict=True)
            ],
            "rows": [dict(zip(names, row, strict=True)) for row in rows[:limit]],
            "has_more": len(rows) > limit,
        }
