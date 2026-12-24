"""DuckDB's read-only query path for the Observatory Query page and notebooks.

Each statement runs on a fresh connection that attaches the table store read
only, then turns off file-system access and locks the configuration, so a
query can read the lake's tables and nothing else: no files, no other
databases, no settings changes. SQL is also checked before it runs: one query,
no mutations, no table functions, and only the lake's catalog. The lake has no
refs, so it serves a single environment: the project's default one.

It also lists and describes the attached catalog (``ReadOnlyCatalog``) and
explains plans (``ReadOnlyExplain``), on the same locked connection.

``access_policies`` in ``phlo.yaml`` apply to every query and plan here,
whoever runs it (see ``phlo_duckdb.access_policies``); a two-part name that is
not a schema of the lake, such as the hidden DuckLake catalogue, is refused.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import Callable
from typing import Any

from phlo.capabilities.read_only_query import (
    ReadOnlyCatalogRelations,
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
    TableDescription,
    unreadable_sql,
)
from phlo.config.project import get_default_environment_ref
from phlo.exceptions import redact_sensitive_text
from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from phlo_duckdb import access_policies
from phlo_duckdb.access_policies import AccessPolicyViolation, LakeLayout, apply_access_policies
from phlo_duckdb.engine import (
    open_store,
    quote_literal,
    start_duckdb,
    table_store_attachment,
    take_turn,
)

_MAX_SQL_BYTES = 64 * 1024
# Where a caller's validated SQL goes in a statement, once access policies apply.
_USER_SQL = "\x00phlo_user_sql\x00"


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
        default, _ = get_default_environment_ref()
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
        except SqlglotError as exc:
            raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc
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
        on_query_id: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        return await self._bounded(
            f"SELECT * FROM ({_USER_SQL}) AS phlo_query LIMIT {limit + 1}",
            limit,
            budget,
            should_cancel,
            user_sql=sql,
        )

    async def explain(
        self,
        sql: str,
        *,
        scope: str,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None = None,
        on_query_id: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        return await self._bounded(
            f"EXPLAIN {_USER_SQL}", budget.rows, budget, should_cancel, user_sql=sql
        )

    def catalog_relations(self, scope: str) -> ReadOnlyCatalogRelations:
        catalog = quote_literal(scope)
        return ReadOnlyCatalogRelations(
            schemas=(
                "SELECT schema_name FROM information_schema.schemata "
                f"WHERE catalog_name = {catalog}"
            ),
            tables=(
                "SELECT table_schema, table_name, table_type FROM information_schema.tables "
                f"WHERE table_catalog = {catalog}"
            ),
            columns=(
                "SELECT table_schema, table_name, column_name, data_type, is_nullable, "
                f"ordinal_position FROM information_schema.columns WHERE table_catalog = {catalog}"
            ),
        )

    async def describe_table(
        self, scope: str, schema: str, table: str, kind: str, columns: list[tuple[str, str | None]]
    ) -> TableDescription:
        budget = ReadOnlyQueryBudget(rows=100, seconds=10)
        where = f"database_name = {quote_literal(scope)} AND schema_name = {quote_literal(schema)}"
        name = quote_literal(table)
        if kind == "view":
            source = (
                "SELECT sql, comment, NULL AS estimated_size FROM duckdb_views() "
                f"WHERE {where} AND view_name = {name}"
            )
        else:
            source = (
                "SELECT sql, comment, estimated_size FROM duckdb_tables() "
                f"WHERE {where} AND table_name = {name}"
            )
        found = (await self._bounded(source, 1, budget, None))["rows"]
        described = (
            await self._bounded(
                "SELECT column_name, comment FROM duckdb_columns() WHERE "
                f"{where} AND table_name = {quote_literal(table)} AND comment IS NOT NULL",
                budget.rows,
                budget,
                None,
            )
        )["rows"]
        row = found[0] if found else {}
        ddl = row.get("sql")
        if ddl and not str(ddl).lstrip().upper().startswith("CREATE"):
            ddl = None
        size = row.get("estimated_size")
        return TableDescription(
            ddl=str(ddl).strip() if ddl else None,
            comment=str(row["comment"]) if row.get("comment") else None,
            column_comments={str(item["column_name"]): str(item["comment"]) for item in described},
            row_count=int(size) if isinstance(size, int) and kind == "table" else None,
        )

    async def _bounded(
        self,
        statement: str,
        limit: int,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None,
        *,
        user_sql: str | None = None,
    ) -> dict[str, Any]:
        """Run ``statement``; with ``user_sql``, its policy-applied form replaces ``_USER_SQL``."""
        if not 1 <= limit <= budget.rows:
            raise ValueError("Query limit is outside the supported range.")
        holder: dict[str, Any] = {}
        ready = threading.Event()
        task = asyncio.create_task(
            asyncio.to_thread(self._run, statement, limit, holder, ready, user_sql)
        )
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
            # Best effort; the connection closes anyway.
            with contextlib.suppress(Exception):
                holder["conn"].interrupt()

    @staticmethod
    def _run(
        statement: str,
        limit: int,
        holder: dict[str, Any],
        ready: threading.Event,
        user_sql: str | None = None,
    ) -> dict[str, Any]:
        try:
            policies = access_policies.configured_policies()
        except ValueError as exc:
            ready.set()
            raise ReadOnlyQueryUnavailable(
                f"access_policies in phlo.yaml are invalid, so nothing is served: {exc}"
            ) from exc
        with contextlib.ExitStack() as opened:
            try:
                attachment = table_store_attachment(read_only=True)
                # Before the turn: the first start downloads the extensions.
                conn = start_duckdb(attachment)
                try:
                    opened.enter_context(take_turn(attachment))
                finally:
                    # Closed before the turn is over, or without one.
                    opened.callback(conn.close)
                open_store(conn, attachment)
            except Exception as exc:
                ready.set()
                raise ReadOnlyQueryUnavailable(
                    f"The DuckDB lake could not be opened. {redact_sensitive_text(str(exc))}"
                ) from exc
            holder["conn"] = conn
            ready.set()
            if attachment.locations:
                # The store's own locations (catalog, table files) stay
                # readable; every other file and URL is closed below.
                listed = ", ".join(quote_literal(location) for location in attachment.locations)
                conn.execute(f"SET allowed_directories = [{listed}]")
            conn.execute("SET enable_external_access = false")
            conn.execute("SET lock_configuration = true")
            if user_sql is not None:
                try:
                    applied = apply_access_policies(
                        user_sql, policies, LakeLayout.read(conn, attachment.alias)
                    )
                except AccessPolicyViolation as exc:
                    raise ReadOnlyQueryInvalid(str(exc)) from exc
                statement = statement.replace(_USER_SQL, applied)
            try:
                cursor = conn.execute(statement)
                description = cursor.description or []
                rows = cursor.fetchall()
            except Exception as exc:  # the driver raises its own error types
                raise ReadOnlyQueryRejected(
                    f"DuckDB rejected the query ({type(exc).__name__}).",
                    error_name=type(exc).__name__,
                ) from exc
        names = [column[0] for column in description]
        return {
            "columns": [
                {"name": name, "type": _neutral_type(str(column[1]))}
                for name, column in zip(names, description, strict=True)
            ],
            "rows": [dict(zip(names, row, strict=True)) for row in rows[:limit]],
            "has_more": len(rows) > limit,
        }
