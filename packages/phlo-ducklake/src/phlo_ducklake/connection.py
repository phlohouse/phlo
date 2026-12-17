"""Open DuckDB connections with the project's DuckLake attached.

Every write goes through its own short-lived connection, so a Dagster run, the
API and a person at the CLI never hold the lake open between operations. The
catalogue keeps paths relative to the data directory, and each attach names
the data directory this process sees, so the same lake opens from the host and
from inside the stack's containers.
"""

from __future__ import annotations

from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from typing import Any

import duckdb

from phlo.capabilities.interfaces import EngineAttachment
from phlo_ducklake.settings import DuckLakeSettings, get_settings


def quote_literal(value: str) -> str:
    """Return ``value`` as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    """Return ``value`` as a quoted SQL identifier."""
    return '"' + value.replace('"', '""') + '"'


def load_extensions(conn: duckdb.DuckDBPyConnection, extensions: Iterable[str]) -> None:
    """Load each extension, installing it into the extension directory on first use."""
    for name in extensions:
        try:
            conn.load_extension(name)
        except duckdb.Error:
            conn.install_extension(name)
            conn.load_extension(name)


def attach_options_sql(options: Mapping[str, Any]) -> str:
    """Render ``ATTACH`` options, for example ``(DATA_PATH '/lake/', READ_ONLY)``."""
    parts: list[str] = []
    for key, value in options.items():
        if value is True:
            parts.append(key.upper())
        elif value is False or value is None:
            continue
        elif isinstance(value, (int, float)):
            parts.append(f"{key.upper()} {value}")
        else:
            parts.append(f"{key.upper()} {quote_literal(str(value))}")
    return f" ({', '.join(parts)})" if parts else ""


def attach(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Load the attachment's extensions and attach it under its alias."""
    load_extensions(conn, attachment.extensions)
    conn.execute(
        f"ATTACH {quote_literal(attachment.path)} AS {quote_identifier(attachment.alias)}"
        + attach_options_sql(attachment.options)
    )


def lake_attachment(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> EngineAttachment:
    """Return how DuckDB attaches this project's lake."""
    settings = settings or get_settings()
    # Paths are stored relative to the data directory; the directory this
    # process sees (host or container) wins over the one recorded at creation.
    options: dict[str, Any] = {"data_path": settings.data_path(), "override_data_path": True}
    if read_only:
        options["read_only"] = True
    return EngineAttachment(
        alias=settings.ducklake_catalog_name,
        path=settings.attach_path(),
        options=options,
        extensions=settings.extensions(),
    )


def new_connection(extension_directory: str) -> duckdb.DuckDBPyConnection:
    """Return an in-memory DuckDB connection using ``extension_directory``."""
    # UTC sessions export TIMESTAMPTZ columns to Arrow with a UTC zone, whatever the host's.
    return duckdb.connect(config={"extension_directory": extension_directory, "TimeZone": "UTC"})


@contextmanager
def lake_connection(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Yield a connection with the lake attached; close it afterwards."""
    settings = settings or get_settings()
    if not read_only:
        settings.prepare_local_paths()
    conn = new_connection(settings.extension_directory())
    try:
        attach(conn, lake_attachment(settings, read_only=read_only))
        yield conn
    finally:
        conn.close()
