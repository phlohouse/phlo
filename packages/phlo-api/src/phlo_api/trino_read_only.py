"""Trino's read-only query path: the ref-scoped preview coordinator.

Registered under the ``read_only_query`` capability as ``trino`` (see
``phlo_api.plugin``), so notebooks reach it only because Trino is the selected
query engine, never by name.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from phlo.capabilities.read_only_query import ReadOnlyQueryBudget

from phlo_api.api.v1_query_sql import validate_workspace_query
from phlo_api.observatory_api.v1_preview import execute_preview, preview_catalog


async def _never() -> bool:
    return False


class TrinoReadOnlyQuery:
    """Validated, ref-scoped, budgeted queries through the preview Trino."""

    sql_dialect = "trino"
    display_name = "Trino"

    def scope(self, env: str, ref: str) -> str:
        return preview_catalog(env, ref)

    def validate(self, sql: str, scope: str) -> str:
        return validate_workspace_query(sql, scope)

    async def run(
        self,
        sql: str,
        *,
        scope: str,
        limit: int,
        budget: ReadOnlyQueryBudget,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        return await execute_preview(
            sql,
            catalog=scope,
            disconnected=_never,
            limit=limit,
            should_cancel=should_cancel,
            budget=budget,
        )
