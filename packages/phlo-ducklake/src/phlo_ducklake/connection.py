"""Open DuckDB connections with the project's DuckLake attached.

Every write goes through its own short-lived connection, so a Dagster run, the
API and a person at the CLI never hold the lake open between operations. The
catalogue keeps paths relative to the data directory, and each attach names
the data directory this process sees, so the same lake opens from the host and
from inside the stack's containers.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from typing import Any

import duckdb
from phlo.capabilities.interfaces import EngineAttachment, EngineSecret
from phlo.exceptions import redact_sensitive_text
from phlo.helpers.sql import quote_identifier

from phlo_ducklake.settings import DuckLakeSettings, get_settings


def quote_literal(value: str) -> str:
    """Return ``value`` as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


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


def trust_stack_ca(conn: duckdb.DuckDBPyConnection) -> None:
    """Make DuckDB's HTTPS client trust the stack's CA when the project runs with TLS.

    DuckDB checks HTTPS against its own CA list, not ``SSL_CERT_FILE``. The
    bundle holds the stack's CA and the public roots, so a bucket outside the
    stack stays reachable.
    """
    from pathlib import Path

    from phlo.config import tls

    ca = tls.ca_file()
    if ca is None:
        return
    bundle = Path(ca).with_name(tls.CA_BUNDLE_FILE)
    conn.execute(f"SET ca_cert_file = {quote_literal(str(bundle if bundle.is_file() else ca))}")


def _secret_value_sql(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return quote_literal(str(value))


def secret_sql(name: str, secret: EngineSecret) -> str:
    """Return the statement that registers ``secret`` for this connection only.

    The statement carries the credentials: run it, never log it.
    """
    parts = [f"TYPE {secret.kind}"]
    parts.extend(
        f"{key.upper()} {_secret_value_sql(value)}"
        for key, value in secret.options.items()
        if value is not None
    )
    return f"CREATE OR REPLACE TEMPORARY SECRET {quote_identifier(name)} ({', '.join(parts)})"


# Errors another writer causes for a moment: a SQLite catalogue busy with a
# concurrent commit or first-time set-up, or a DuckLake commit that lost a race
# (two runs creating the same schema). Trying again after a short wait succeeds.
_TRANSIENT_ERRORS = (
    "database is locked",
    "failed to commit ducklake transaction",
    "transaction conflict",
)
RETRY_ATTEMPTS = 8


def is_transient(exc: BaseException) -> bool:
    """Whether ``exc`` comes from a concurrent writer and is worth retrying."""
    message = str(exc).lower()
    return isinstance(exc, duckdb.Error) and any(marker in message for marker in _TRANSIENT_ERRORS)


# Tests replace this rather than the process-wide time.sleep.
_backoff_sleep = time.sleep


def retry_transient[T](operation: Callable[[], T], *, attempts: int = RETRY_ATTEMPTS) -> T:
    """Run ``operation``, retrying it with jittered backoff while it fails transiently."""
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except duckdb.Error as exc:
            if attempt == attempts or not is_transient(exc):
                raise
            _backoff_sleep(min(2.0, 0.05 * 2**attempt) * (0.5 + random.random()))
    raise AssertionError("unreachable")


def attach(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Load the attachment's extensions, register its secrets and attach it under its alias."""
    load_extensions(conn, attachment.extensions)
    if "httpfs" in attachment.extensions:
        trust_stack_ca(conn)
    for index, secret in enumerate(attachment.secrets):
        conn.execute(secret_sql(f"phlo_{attachment.alias}_{index}", secret))
    statement = (
        f"ATTACH {quote_literal(attachment.path)} AS {quote_identifier(attachment.alias)}"
        + attach_options_sql(attachment.options)
    )
    # The first attach of a new SQLite catalogue creates its tables; another
    # process doing the same holds the file for a moment.
    try:
        retry_transient(lambda: conn.execute(statement))
    except duckdb.Error as exc:
        # DuckDB repeats the whole address, with the catalogue's password in it.
        raise type(exc)(redact_sensitive_text(str(exc))) from None


def lake_attachment(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> EngineAttachment:
    """Return how DuckDB attaches this project's lake."""
    settings = settings or get_settings()
    settings.refuse_data_left_on_disk()
    # Paths are stored relative to the data directory; the directory this
    # process sees (host or container) wins over the one recorded at creation.
    options: dict[str, Any] = {"data_path": settings.data_path(), "override_data_path": True}
    if metadata_schema := settings.metadata_schema():
        options["metadata_schema"] = metadata_schema
    if read_only:
        options["read_only"] = True
    secret = settings.object_store_secret()
    return EngineAttachment(
        alias=settings.ducklake_catalog_name,
        path=settings.attach_path(),
        options=options,
        extensions=settings.extensions(),
        secrets=(secret,) if secret else (),
        # A read-only engine locked away from other URLs still reads the lake's files.
        locations=(settings.data_path(),) if secret else (),
        path_is_secret=settings.catalog_has_password(),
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
    if read_only and settings.local_catalog_missing():
        # A read-only ATTACH cannot open a catalogue file that does not exist,
        # so the first read of a fresh project (a schema probe before the first
        # write) creates the empty lake, as the first write would.
        with lake_connection(settings):
            pass
    if not read_only:
        settings.prepare_local_paths()
    conn = new_connection(settings.extension_directory())
    try:
        attach(conn, lake_attachment(settings, read_only=read_only))
        yield conn
    finally:
        conn.close()
