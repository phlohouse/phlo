"""Snowflake query engine: queries, previews and a session for other SQL tools.

A relation phlo names is ``database.schema.table`` or shorter. Each part is
quoted when it is not a plain upper-case-insensitive identifier, so a table
phlo-transform created (stored upper case) and one quoted in mixed case are
both found.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from phlo.capabilities import CapabilitySupport
from phlo.capabilities.interfaces import EngineSession, QueryPreviewResult, QueryRows
from phlo.exceptions import PhloConfigError

from phlo_snowflake.client import SnowflakeClient
from phlo_snowflake.settings import SnowflakeSettings, get_settings

SNOWFLAKE_QUERY_ENGINE_SUPPORT = CapabilitySupport(
    supports_snapshots=False,
    supports_time_travel=False,
)

_PLAIN = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def quote_identifier(name: str) -> str:
    """Quote one identifier part the way Snowflake resolves it.

    Plain names are upper-cased (Snowflake folds unquoted names), everything
    else is quoted as written.
    """
    if _PLAIN.match(name):
        return f'"{name.upper()}"'
    return '"' + name.replace('"', '""') + '"'


def _relation(relation: str, schema: str | None) -> str:
    parts = [part.strip('"') for part in relation.split(".")]
    if schema is not None and len(parts) == 1:
        parts = [schema, *parts]
    return ".".join(quote_identifier(part) for part in parts)


@dataclass
class SnowflakeQueryEngine:
    """The project's Snowflake account as a phlo query engine."""

    settings: SnowflakeSettings | None = None
    _client: SnowflakeClient | None = field(default=None, init=False, repr=False)

    def _settings(self) -> SnowflakeSettings:
        return self.settings or get_settings()

    def client(self) -> SnowflakeClient:
        """Return the SQL API client, created on first use."""
        if self._client is None:
            self._client = SnowflakeClient(self._settings())
        return self._client

    def execute(self, sql: str, params: Any = None, schema: str | None = None) -> list[list[Any]]:
        """Run SQL (``?`` placeholders bind ``params``) and return its rows as lists."""
        result = self.client().execute(sql, bindings=list(params or []) or None, schema=schema)
        return [list(row) for row in result.rows]

    def query(self, sql: str) -> QueryRows:
        """Run one statement and return its columns, Snowflake type names and rows."""
        result = self.client().execute(sql)
        return QueryRows(columns=result.columns, column_types=result.column_types, rows=result.rows)

    def is_nan(self, expression: str) -> str:
        """Snowflake's NaN predicate (NaN equals itself in Snowflake)."""
        return f"({expression} = 'NaN'::FLOAT)"

    def preview(
        self, relation: str, *, limit: int, offset: int = 0, schema: str | None = None
    ) -> QueryPreviewResult:
        """Read a bounded relation page through the neutral query-engine contract."""
        page_size = max(1, min(limit, 500))
        result = self.client().execute(
            f"SELECT * FROM {_relation(relation, schema)} "
            f"LIMIT {page_size + 1} OFFSET {max(0, offset)}"
        )
        return QueryPreviewResult(
            columns=result.columns,
            column_types=result.column_types,
            rows=[dict(zip(result.columns, row, strict=True)) for row in result.rows[:page_size]],
            has_more=len(result.rows) > page_size,
        )

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        """Describe the session another SQL tool opens (``SessionQueryEngine``).

        The database is the session's catalogue. Account, warehouse, role and
        the credential are named options; the credential is one of ``token``,
        ``private_key_file`` or ``private_key``. ``read_only`` callers rely on
        the role's own grants.
        """
        del read_only
        if ref:
            raise PhloConfigError(message="Snowflake keeps no private copies of the lakehouse")
        settings = self._settings()
        options = {
            "account": settings.snowflake_account,
            "warehouse": settings.snowflake_warehouse,
            "role": settings.snowflake_role,
            "database": settings.snowflake_database,
            "token": settings.snowflake_token,
            "private_key_file": settings.snowflake_private_key_file,
            "private_key": settings.snowflake_private_key,
        }
        return EngineSession(
            dialect="snowflake",
            endpoint=settings.endpoint(),
            user=settings.snowflake_user or None,
            catalog=settings.snowflake_database or None,
            schema=settings.snowflake_schema or None,
            options={name: value for name, value in options.items() if value},
        )
