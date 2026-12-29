"""Trino's read-only query path: the ref-scoped preview coordinator.

Registered under the ``read_only_query`` capability as ``trino`` (see
``phlo_api.plugin``), so the Query page and notebooks reach it only because
Trino is the selected query engine, never by name. Besides running queries it
lists and describes the preview catalogue (``ReadOnlyCatalog``), explains plans
(``ReadOnlyExplain``) and checks its own setup (``ReadOnlyQueryPreflight``).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from typing import Any

from phlo.capabilities.read_only_query import (
    ReadOnlyCatalogRelations,
    ReadOnlyQueryBudget,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
    TableDescription,
)

from phlo_api.api.v1_query_sql import validate_workspace_query
from phlo_api.observatory_api.v1_preview import (
    execute_preview,
    preview_catalog,
    preview_preflight,
)


async def _never() -> bool:
    return False


def _ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# Role tables are connector-dependent in Trino and usually refuse to be read.
_HIDDEN_METADATA = "('roles', 'applicable_roles', 'enabled_roles')"

# Another page's reads often hold every slot when someone opens a table: wait for one.
_DESCRIBE_BUDGET = ReadOnlyQueryBudget(admission_wait=10)


class TrinoReadOnlyQuery:
    """Validated, ref-scoped, budgeted queries through the preview Trino."""

    sql_dialect = "trino"
    display_name = "Trino"

    def scope(self, env: str, ref: str) -> str:
        return preview_catalog(env, ref)

    def validate(self, sql: str, scope: str) -> str:
        return validate_workspace_query(sql, scope)

    def preflight(self, env: str) -> list[dict[str, str]]:
        return preview_preflight(env)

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
        def progress(query_id: str | None, _next_uri: str | None) -> None:
            if query_id is not None and on_query_id is not None:
                on_query_id(query_id)

        return await execute_preview(
            sql,
            catalog=scope,
            disconnected=_never,
            limit=limit,
            on_progress=progress,
            should_cancel=should_cancel,
            budget=budget,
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
        return await self.run(
            f"EXPLAIN {sql}",
            scope=scope,
            limit=budget.rows,
            budget=budget,
            should_cancel=should_cancel,
            on_query_id=on_query_id,
        )

    def catalog_relations(self, scope: str) -> ReadOnlyCatalogRelations:
        meta = f"{_ident(scope)}.information_schema"
        return ReadOnlyCatalogRelations(
            schemas=f"SELECT schema_name FROM {meta}.schemata",
            tables=(
                f"SELECT table_schema, table_name, table_type FROM {meta}.tables "
                f"WHERE NOT (table_schema = 'information_schema' "
                f"AND table_name IN {_HIDDEN_METADATA})"
            ),
            columns=(
                "SELECT table_schema, table_name, column_name, data_type, is_nullable, "
                f"ordinal_position FROM {meta}.columns"
            ),
        )

    async def _read(self, scope: str, sql: str, limit: int) -> dict[str, Any] | None:
        """One bounded metadata read; ``None`` when Trino cannot answer it."""
        try:
            return await self.run(sql, scope=scope, limit=limit, budget=_DESCRIBE_BUDGET)
        except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded):
            return None

    async def _first(self, scope: str, sql: str) -> dict[str, Any]:
        rows = ((await self._read(scope, sql, 1)) or {}).get("rows") or []
        return rows[0] if rows else {}

    async def describe_table(
        self, scope: str, schema: str, table: str, kind: str, columns: list[tuple[str, str | None]]
    ) -> TableDescription:
        name = ".".join(_ident(part) for part in (scope, schema, table))
        described = await self._read(scope, f"SHOW COLUMNS FROM {name}", 100)
        comments = {
            str(row.get("Column")): str(row["Comment"])
            for row in (described or {}).get("rows", [])
            if row.get("Comment")
        }
        shown = await self._first(
            scope, f"SHOW CREATE {'VIEW' if kind == 'view' else 'TABLE'} {name}"
        )
        ddl = next((str(value) for value in shown.values() if value), None) or (
            await self._rebuilt_ddl(scope, schema, table, kind, columns, comments)
        )
        row_count = snapshot_id = committed_at = None
        if kind == "table":
            snapshots = _ident(f"{table}$snapshots")
            latest = await self._first(
                scope,
                "SELECT CAST(snapshot_id AS VARCHAR) AS snapshot_id, "
                "CAST(committed_at AS VARCHAR) AS committed_at, "
                "summary['total-records'] AS total_records "
                f"FROM {_ident(scope)}.{_ident(schema)}.{snapshots} "
                "ORDER BY committed_at DESC LIMIT 1",
            )
            if latest:
                snapshot_id = latest.get("snapshot_id")
                committed_at = latest.get("committed_at")
                with suppress(TypeError, ValueError, KeyError):
                    row_count = int(latest["total_records"])
        comment = await self._first(
            scope,
            "SELECT comment FROM system.metadata.table_comments WHERE catalog_name = "
            f"{_text(scope)} AND schema_name = {_text(schema)} AND table_name = {_text(table)}",
        )
        return TableDescription(
            ddl=ddl,
            comment=str(comment["comment"]) if comment.get("comment") else None,
            column_comments=comments,
            row_count=row_count,
            snapshot_id=snapshot_id,
            committed_at=committed_at,
        )

    async def _rebuilt_ddl(
        self,
        scope: str,
        schema: str,
        table: str,
        kind: str,
        columns: list[tuple[str, str | None]],
        comments: dict[str, str],
    ) -> str | None:
        """A definition from catalog metadata, for when Trino refuses SHOW CREATE.

        Read-only preview identities are not owners, and Trino only shows a
        definition to an owner. The view text and the table's columns and
        storage properties are still readable, which is what someone opening
        the Definition tab wants to see.
        """
        name = ".".join(_ident(part) for part in (scope, schema, table))
        if kind == "view":
            view = await self._first(
                scope,
                f"SELECT view_definition FROM {_ident(scope)}.information_schema.views "
                f"WHERE table_schema = {_text(schema)} AND table_name = {_text(table)}",
            )
            body = view.get("view_definition")
            if not body:
                return None
            return (
                f"-- Rebuilt from information_schema\nCREATE VIEW {name} AS\n{str(body).rstrip()}"
            )
        if not columns:
            return None
        lines = []
        for column, data_type in columns:
            line = f"   {_ident(column)} {data_type or 'unknown'}"
            if comments.get(column):
                line += " COMMENT " + _text(comments[column])
            lines.append(line)
        ddl = f"CREATE TABLE {name} (\n" + ",\n".join(lines) + "\n)"
        properties = _ident(f"{table}$properties")
        found = await self._read(
            scope, f"SELECT key, value FROM {_ident(scope)}.{_ident(schema)}.{properties}", 50
        )
        values = {
            str(row.get("key")): str(row.get("value")) for row in (found or {}).get("rows", [])
        }
        storage = []
        if values.get("format"):
            storage.append("format = " + _text(values["format"].split("/")[-1]))
        if values.get("format-version", "").isdigit():
            storage.append("format_version = " + values["format-version"])
        if values.get("location"):
            storage.append("location = " + _text(values["location"]))
        if storage:
            ddl += "\nWITH (\n   " + ",\n   ".join(storage) + "\n)"
        return "-- Rebuilt from the catalogue; partitioning and sort order are not shown\n" + ddl
