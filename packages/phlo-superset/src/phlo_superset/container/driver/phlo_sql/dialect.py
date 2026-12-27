"""How SQLAlchemy writes queries for phlo's API, and asks it which tables there are.

The first part of a connection's address is the query engine's own SQL, such as
``duckdb+phlo://superset:TOKEN@phlo-api:4000/prod``, so that Superset writes that.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.engine import default
from sqlalchemy.exc import DBAPIError, NoSuchTableError
from sqlalchemy.types import UserDefinedType

from . import dbapi


class NamedType(UserDefinedType):
    """A column's type under the name that the query engine has for it."""

    cache_ok = True

    def __init__(self, name: str) -> None:
        self.name = name

    def get_col_spec(self, **_: Any) -> str:
        return self.name


class ByPhlo(default.DefaultDialect):
    """Plain SQL, which the query engines here share."""

    driver = "phlo"
    supports_statement_cache = True
    supports_native_boolean = True
    supports_native_decimal = True
    default_paramstyle = dbapi.paramstyle

    @classmethod
    # reason: SQLAlchemy 1.4 declares an attribute here and calls it as a class method
    def dbapi(cls) -> Any:  # ty: ignore[incompatible-attribute-override]
        return dbapi

    @classmethod
    def import_dbapi(cls) -> Any:
        """The same under the name that SQLAlchemy 2 has for it."""
        return dbapi

    def create_connect_args(self, url: Any) -> tuple[list[Any], dict[str, Any]]:
        wanted = {"host": url.host, "port": url.port, "token": url.password, "env": url.database}
        return [], {key: value for key, value in wanted.items() if value}

    def initialize(self, connection: Any) -> None:
        """Leave out the questions that SQLAlchemy asks a new database about itself."""
        self.server_version_info = None
        self.default_schema_name = None

    def do_ping(self, dbapi_connection: Any) -> bool:
        # Also answered before the first load, when there is no table to select from.
        dbapi_connection.ask("GET", "query/engines")
        return True

    @staticmethod
    def _listed(connection: Any, **query: Any) -> list[dict[str, Any]]:
        """Everything on one level: the schemas, a schema's tables or a table's columns."""
        api = connection.connection
        api = getattr(api, "dbapi_connection", None) or api
        found: list[dict[str, Any]] = []
        offset: int | None = 0
        while offset is not None:
            try:
                page = api.ask("GET", "query/catalog/objects", offset=offset, **query)
            except dbapi.Error as exc:
                # Superset shows these, and calls any other a fatal error.
                raise DBAPIError.instance("", None, exc, dbapi.Error) from exc
            found.extend(page["items"])
            offset = page["next_offset"]
        return found

    def get_schema_names(self, connection: Any, **_: Any) -> list[str]:
        return [item["name"] for item in self._listed(connection)]

    def _named(self, connection: Any, schema: str | None, kind: str) -> list[str]:
        schemas = [schema] if schema else self.get_schema_names(connection)
        return [
            item["name"]
            for one in schemas
            for item in self._listed(connection, schema=one)
            if item["kind"] == kind
        ]

    def get_table_names(self, connection: Any, schema: str | None = None, **_: Any) -> list[str]:
        return self._named(connection, schema, "table")

    def get_view_names(self, connection: Any, schema: str | None = None, **_: Any) -> list[str]:
        return self._named(connection, schema, "view")

    def has_table(
        self, connection: Any, table_name: str, schema: str | None = None, **_: Any
    ) -> bool:
        return bool(schema and self._listed(connection, schema=schema, table=table_name))

    def get_columns(
        self, connection: Any, table_name: str, schema: str | None = None, **_: Any
    ) -> Any:
        if not schema:
            raise NoSuchTableError(f"{table_name} (choose the schema that it is in)")
        columns = self._listed(connection, schema=schema, table=table_name)
        if not columns:
            raise NoSuchTableError(f"{schema}.{table_name}")
        return [
            {
                "name": column["name"],
                "type": NamedType(dbapi.type_name(column["data_type"]) or "UNKNOWN"),
                "nullable": bool(column["nullable"]),
                "default": None,
            }
            for column in columns
        ]

    # A lakehouse's tables have none of these, or keep them from tools.

    def get_pk_constraint(self, *_: Any, **__: Any) -> Any:
        return {"constrained_columns": [], "name": None}

    def get_foreign_keys(self, *_: Any, **__: Any) -> list[Any]:
        return []

    get_indexes = get_unique_constraints = get_check_constraints = get_foreign_keys

    def get_table_comment(self, *_: Any, **__: Any) -> Any:
        return {"text": None}


class DuckDBByPhlo(ByPhlo):
    """For a lakehouse whose queries DuckDB answers."""

    name = "duckdb"


class ClickHouseByPhlo(ByPhlo):
    """For a lakehouse whose queries ClickHouse answers."""

    name = "clickhouse"
