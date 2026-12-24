"""Trino resource for executing queries and managing connections.

This module provides the TrinoResource class for interacting with Trino,
including connection management, query execution, and wait-for-readiness
functionality with automatic retry logic.

Classes:
    TrinoResource: Resource wrapper for Trino connections and queries.
    _ConfigFacade: Backward-compatible config shim for test patching.

Constants:
    TRINO_QUERY_ENGINE_SUPPORT: Capability support flags for query engine.

Functions:
    _is_transient_trino_error: Check if an exception indicates transient error.

Example:
    >>> from phlo_trino.resource import TrinoResource
    >>> trino = TrinoResource()
    >>> results = trino.execute("SELECT * FROM iceberg.my_schema.my_table")
    >>> trino.wait_ready(timeout=30.0)


Implements the Trino capability resource; nothing outside this package imports it.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Any

import pandas as pd
import phlo.telemetry as phlo_observe
from phlo.capabilities import (
    SAFE_MIN_RETENTION_HOURS,
    CapabilitySupport,
    EngineSession,
    MaintenanceExecutionError,
    MaintenanceExecutionPhase,
    MaintenancePreconditionError,
    QueryPreviewResult,
    QueryRows,
    RuntimeContext,
    resolve_runtime_ref,
)
from phlo.capabilities.refs import is_owned_ref, is_try_ref, is_wap_ref
from phlo.config.tls import http_scheme
from phlo.logging import get_logger
from phlo.references import LogicalRelation, quote_identifier
from trino.dbapi import connect

from phlo_trino import telemetry as trino_telemetry
from phlo_trino._errors import iter_exception_chain
from phlo_trino.settings import get_settings as get_trino_settings
from phlo_trino.sql_policy import require_governed_sql
from phlo_trino.type_mapping import apply_schema_types

logger = get_logger(__name__)

_MAINTENANCE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_CREATE_VIEW = re.compile(r"^\s*CREATE\s+VIEW\b", re.IGNORECASE)


# String literals, comments and quoted identifiers, in the order Trino's lexer
# tells them apart; anything between them is bare SQL.
_SQL_OPAQUE_TOKEN = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/|\"(?:[^\"]|\"\")*\"", re.DOTALL)


def _rename_catalog(sql: str, catalog: str, replacement: str) -> str:
    """Replace ``catalog`` where ``sql`` uses it as an identifier.

    String literals and comments are left as they are, so a view that only
    mentions the catalog in text keeps that text.
    """
    bare = re.compile(rf"(?<![\w-]){re.escape(catalog)}(?![\w-])", re.IGNORECASE)
    parts: list[str] = []
    position = 0
    for token in _SQL_OPAQUE_TOKEN.finditer(sql):
        parts.append(bare.sub(replacement, sql[position : token.start()]))
        text = token.group()
        is_name = text.startswith('"') and text[1:-1].replace('""', '"').lower() == catalog.lower()
        parts.append(replacement if is_name else text)
        position = token.end()
    parts.append(bare.sub(replacement, sql[position:]))
    return "".join(parts)


# Trino resolves this in catalog properties from its own environment.
TRINO_S3_ENDPOINT = "${ENV:S3_ENDPOINT}"
# Table formats with no catalog service, and the bundled catalog that reads each.
_FILE_TABLE_CATALOGS = {"delta": "delta"}

TRINO_QUERY_ENGINE_SUPPORT = CapabilitySupport(
    supports_refs=True,
    supports_time_travel=True,
)


class _ObservedCursor:
    """Proxy a Trino cursor so every ``execute`` emits a ``trino.query`` event.

    SQL text is never recorded (the SDK emits a stable sanitized query hash
    and class); the trino-side query id is attached when the cursor exposes it.
    Internal catalog DDL issued through ``bootstrap.cursor()`` connections is
    deliberately not traced — those statements are provisioning bookkeeping,
    not workload queries.
    """

    def __init__(
        self,
        cursor: Any,
        *,
        catalog: str | None,
        schema: str | None,
        ref: str | None = None,
        connection: Any = None,
    ) -> None:
        self._cursor = cursor
        self._catalog = catalog
        self._schema = schema
        self._ref = ref
        self._connection = connection
        self._query_scope: Any = None
        self._query_event: Any = None

    def execute(self, sql: str, params: Iterable[object] | None = None) -> Any:
        """Execute SQL inside a ``trino.query`` observe scope.

        Trino returns from ``execute`` after the first result page at most,
        so the scope stays open until the result set is consumed or the
        cursor closes — fetch-time errors and full duration are observed.
        """
        require_governed_sql(sql, ref=self._ref, catalog=self._catalog)
        self._finish_query(None)
        scope = trino_telemetry.trino_query(sql=sql, catalog=self._catalog, schema=self._schema)
        evt = scope.__enter__()
        phlo_observe.bind_run_entity(evt)
        try:
            self._cursor.execute(sql, params)
        except BaseException as exc:
            self._exit_scope(scope, (type(exc), exc, exc.__traceback__))
            raise
        self._query_scope = scope
        self._query_event = evt
        if getattr(self._cursor, "description", None) is None:
            # No result set to consume — the query is already complete.
            self._finish_query(None)
        # DB-API ``execute`` returns the cursor; returning the proxy keeps
        # chained ``.execute()`` calls observed instead of leaking the
        # inner cursor past the wrapper.
        return self

    def executemany(self, sql: str, params: Iterable[Iterable[object]]) -> _ObservedCursor:
        """Protect batch submission just like individual statements."""
        require_governed_sql(sql, ref=self._ref, catalog=self._catalog)
        self._cursor.executemany(sql, params)
        return self

    @property
    def connection(self) -> Any:
        """Return the governed connection rather than an unprotected escape."""
        return self._connection

    def _exit_scope(self, scope: Any, exc_info: tuple[Any, Any, Any] | None) -> None:
        """Exit a query scope; scope failure must never mask the caller's."""
        with suppress(Exception):
            scope.__exit__(*(exc_info or (None, None, None)))

    def _finish_query(self, exc_info: tuple[Any, Any, Any] | None) -> None:
        """Close the open ``trino.query`` scope exactly once."""
        scope, evt = self._query_scope, self._query_event
        self._query_scope = self._query_event = None
        if scope is None:
            return
        if evt is not None:
            with suppress(Exception):
                # DB-API reports -1 when the count is unknown, as for a SELECT.
                row_count = getattr(self._cursor, "rowcount", None)
                evt.set(
                    query_id=getattr(self._cursor, "query_id", None),
                    row_count=None if row_count is not None and row_count < 0 else row_count,
                    **_query_stats(getattr(self._cursor, "stats", None)),
                )
        self._exit_scope(scope, exc_info)

    def fetchall(self) -> Any:
        """Fetch remaining rows, ending the query observation on completion."""
        try:
            rows = self._cursor.fetchall()
        except BaseException as exc:
            self._finish_query((type(exc), exc, exc.__traceback__))
            raise
        self._finish_query(None)
        return rows

    def fetchone(self) -> Any:
        """Fetch one row; ``None`` marks the result set consumed."""
        try:
            row = self._cursor.fetchone()
        except BaseException as exc:
            self._finish_query((type(exc), exc, exc.__traceback__))
            raise
        if row is None:
            self._finish_query(None)
        return row

    def fetchmany(self, size: int | None = None) -> Any:
        """Fetch up to ``size`` rows; a short page ends the observation."""
        try:
            rows = self._cursor.fetchmany(size) if size is not None else self._cursor.fetchmany()
        except BaseException as exc:
            self._finish_query((type(exc), exc, exc.__traceback__))
            raise
        expected = size if size is not None else getattr(self._cursor, "arraysize", 1)
        if len(rows) < expected:
            self._finish_query(None)
        return rows

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cursor, name)

    def __iter__(self) -> Any:
        # Implicit special-method lookup bypasses __getattr__, so row
        # iteration must be delegated explicitly or `for row in cursor`
        # raises TypeError where the bare cursor worked.
        return self

    def __next__(self) -> Any:
        # The real trino.dbapi.Cursor is iterable via __iter__ alone — it has
        # no __next__ (``next(cursor)`` raises TypeError), so rows arrive
        # through fetchone(), which already ends the observation on
        # exhaustion or error.
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row

    def __enter__(self) -> _ObservedCursor:
        self._cursor.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        try:
            return self._cursor.__exit__(*exc)
        finally:
            # Consumption ends with the cursor; body exceptions are the
            # caller's, not the query's — fetch errors are already recorded.
            self._finish_query(None)

    def close(self) -> Any:
        """Close the wrapped cursor, ending any open query observation."""
        try:
            return self._cursor.close()
        finally:
            self._finish_query(None)


class _GovernedConnection:
    """Apply the same SQL policy to direct DB-API connection cursors."""

    def __init__(self, connection: Any, *, ref: str | None, catalog: str, schema: str | None):
        self._connection = connection
        self._ref = ref
        self._catalog = catalog
        self._schema = schema

    def cursor(self, *args: Any, **kwargs: Any) -> _ObservedCursor:
        return _ObservedCursor(
            self._connection.cursor(*args, **kwargs),
            ref=self._ref,
            catalog=self._catalog,
            schema=self._schema,
            connection=self,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    def __enter__(self) -> _GovernedConnection:
        self._connection.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        return self._connection.__exit__(*exc)


class _ConfigFacade:
    """Backward-compatible config shim for tests patching `phlo_trino.resource.config`."""

    @property
    def trino_host(self) -> str:
        """Return the configured Trino service hostname."""
        return get_trino_settings().trino_host

    @property
    def trino_port(self) -> int:
        """Return the configured Trino HTTP port."""
        return get_trino_settings().trino_port

    @property
    def trino_catalog(self) -> str:
        """Return the configured default Trino catalog name."""
        return get_trino_settings().trino_catalog

    @property
    def default_catalog_ref(self) -> str:
        """Return the configured branch or tag used when no explicit ref is set."""
        return get_trino_settings().trino_default_ref


config = _ConfigFacade()


@dataclass
class TrinoResource:
    """Resource wrapper for Trino connections and query execution."""

    host: str | None = None
    port: int | None = None
    user: str = "dagster"
    catalog: str | None = None
    ref: str | None = None
    runtime: RuntimeContext | None = None
    # The user that queries run as, when it is another than the one that signs in.
    acting_as: str | None = None

    def _signed_in_user(self) -> str:
        """The user requests name: the signed-in identity when query sign-in is on."""
        return get_trino_settings().trino_signed_in_user(self.user)

    def wap_backend_identity(self) -> dict[str, Any]:
        """Expose the effective process connection without credentials."""
        return {
            "host": self.host or config.trino_host,
            "port": self.port or config.trino_port,
            "catalog": self.catalog or config.trino_catalog,
        }

    def wap_catalog_route(self, catalog: str) -> str:
        """Return the endpoint this engine uses to reach the named catalog kind."""
        if catalog != "nessie":
            raise ValueError(f"Trino cannot route WAP through a {catalog!r} catalog")
        return self._dynamic_catalog_properties("main")["iceberg.rest-catalog.uri"]

    def _resolved_ref(self) -> str | None:
        """Resolve the effective ref for catalog routing, falling back to the default."""
        return resolve_runtime_ref(
            self.runtime,
            support=TRINO_QUERY_ENGINE_SUPPORT,
            default_ref=self.ref or config.default_catalog_ref,
        )

    def _resolved_catalog(self) -> str:
        """Resolve the connection catalog, switching to a per-ref catalog off main."""
        base_catalog = self.catalog or config.trino_catalog
        ref = self._resolved_ref()
        # Non-main refs route to a dedicated per-ref catalog created by
        # _provision_catalog; its name must keep the {base}_{ref} convention.
        if ref and ref != "main":
            return f"{base_catalog}_{ref}"
        return base_catalog

    @staticmethod
    def _quote_catalog_identifier(name: str) -> str:
        """Return a validated Trino catalog identifier for dynamic-catalog SQL."""
        if not _CATALOG_IDENTIFIER.fullmatch(name):
            raise ValueError(f"Invalid Trino catalog identifier: {name!r}")
        return f'"{name}"'

    @staticmethod
    def _quote_sql_literal(value: str) -> str:
        """Return a SQL string literal without allowing property-value injection."""
        return "'" + value.replace("'", "''") + "'"

    def _dynamic_catalog_properties(self, ref: str) -> dict[str, str]:
        """Return the Iceberg REST catalog properties for one exact Nessie reference.

        A run catalog is the main ``iceberg`` catalog pointed at another
        reference (``iceberg.rest-catalog.prefix``, as ``iceberg_dev`` does),
        so it can do everything the main catalog can. Trino's ``nessie``
        catalog type cannot create views, which failed every dbt view model
        inside a WAP run (issue 1610).
        """
        scheme = http_scheme()
        from phlo.plugins.object_store import object_store_addressing

        store = object_store_addressing()
        catalog = {
            "iceberg.catalog.type": "rest",
            "iceberg.rest-catalog.uri": f"{scheme}://nessie:19120/iceberg",
            "iceberg.rest-catalog.prefix": ref,
            "iceberg.rest-catalog.warehouse": "warehouse",
        }
        if store.protocol != "s3":
            from phlo_trino.object_store_catalogs import filesystem_properties

            return {**catalog, **filesystem_properties(store.protocol, endpoint=store.endpoint)}
        return {
            **catalog,
            "fs.native-s3.enabled": "true",
            # Trino's own S3_ENDPOINT, as its main iceberg catalog reads it, so
            # a run catalog reaches the store the same way (https with TLS on).
            "s3.endpoint": TRINO_S3_ENDPOINT,
            "s3.path-style-access": "true" if store.path_style else "false",
            "s3.region": store.region,
        }

    def _provision_catalog(self, catalog: str, ref: str) -> None:
        """Create the deterministic in-memory catalog for a Nessie reference.

        ``CREATE CATALOG IF NOT EXISTS`` makes concurrent readers of the same
        run reference converge on one catalog without deleting or replacing a
        catalog owned by another run. S3 credentials stay in the Trino service
        environment and are never included in this SQL statement.
        """
        quoted_catalog = self._quote_catalog_identifier(catalog)
        properties = self._dynamic_catalog_properties(ref)
        rendered_properties = ", ".join(
            f'"{key}" = {self._quote_sql_literal(value)}' for key, value in properties.items()
        )
        statement = (
            f"CREATE CATALOG IF NOT EXISTS {quoted_catalog} USING iceberg "
            f"WITH ({rendered_properties})"
        )
        bootstrap = connect(
            host=self.host or config.trino_host,
            port=self.port or config.trino_port,
            user=self._signed_in_user(),
            catalog="system",
            schema="runtime",
            **get_trino_settings().trino_connect_args(),
        )
        try:
            with bootstrap.cursor() as cursor:
                cursor.execute(statement)
        finally:
            bootstrap.close()

    def _provision_resolved_catalog(self) -> None:
        """Provision the active run's or try's catalog before connecting to it."""
        base_catalog = self.catalog or config.trino_catalog
        ref = self._resolved_ref()
        if base_catalog != config.trino_catalog or ref is None or not is_owned_ref(ref):
            return
        self.provision_ref_query_catalog(ref)

    def provision_ref_query_catalog(self, ref: str) -> str:
        """Provision the deterministic query catalog of a WAP run or a try."""
        if not is_owned_ref(ref):
            raise ValueError("Only the catalogs of WAP runs and tries can be provisioned")
        base_catalog = self.catalog or config.trino_catalog
        if base_catalog != config.trino_catalog:
            raise ValueError("Only the configured Nessie catalog can be provisioned")
        catalog = f"{base_catalog}_{ref}"
        self._provision_catalog(catalog, ref)
        return catalog

    def branch_catalog(self) -> str:
        """The catalog of this resource's branch, made first when Trino has none for it.

        Trino comes with catalogs for ``main`` and ``dev``. Another branch, such
        as the one of a staging environment, gets its own here.
        """
        catalog, ref = self._resolved_catalog(), self._resolved_ref()
        base_catalog = self.catalog or config.trino_catalog
        if ref and catalog != base_catalog and base_catalog == config.trino_catalog:
            self._provision_catalog(catalog, ref)
        return catalog

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Remove a WAP run's or a try's query catalog after explicit cleanup.

        The deterministic name must be derived from this resource and the
        supplied ref, so callers cannot drop the shared main catalog or an
        unrelated catalog.
        """
        if not is_owned_ref(ref):
            raise ValueError("Only the catalogs of WAP runs and tries can be removed")
        base_catalog = self.catalog or config.trino_catalog
        if base_catalog != config.trino_catalog:
            raise ValueError("Only the configured Nessie catalog can be removed")
        catalog = f"{base_catalog}_{ref}"
        quoted_catalog = self._quote_catalog_identifier(catalog)
        bootstrap = connect(
            host=self.host or config.trino_host,
            port=self.port or config.trino_port,
            user=self._signed_in_user(),
            catalog="system",
            schema="runtime",
            **get_trino_settings().trino_connect_args(),
        )
        try:
            with bootstrap.cursor() as cursor:
                cursor.execute(f"DROP CATALOG IF EXISTS {quoted_catalog}")
        finally:
            bootstrap.close()

    def rebind_published_views(self, ref: str, target_ref: str) -> list[str]:
        """Point views published from a WAP run's ref at the target's catalog.

        A view built inside a run names the run's catalog
        (``iceberg_pipeline-run-<id>``), which is dropped once the run is
        published, so the view would stop working in the target. Each view in
        the target catalog whose definition names the run catalog is replaced
        by the same definition naming the target catalog. Idempotent: a view
        already rebound no longer names the run catalog.

        A try is the other way round: its copy starts with the live views,
        which name the live catalog, and they must read the copy instead.
        """
        if not (is_wap_ref(ref) or is_try_ref(target_ref)):
            raise ValueError(
                "Only views published from a WAP run or copied to a try can be rebound"
            )
        base_catalog = self.catalog or config.trino_catalog
        source = base_catalog if ref == "main" else f"{base_catalog}_{ref}"
        target = base_catalog if target_ref == "main" else f"{base_catalog}_{target_ref}"
        self._quote_catalog_identifier(source)
        quoted_target = self._quote_catalog_identifier(target)

        def session(schema: str) -> Any:
            # The view's own schema is the session's, as when it was built, so
            # any name it leaves unqualified resolves where it did before.
            return connect(
                host=self.host or config.trino_host,
                port=self.port or config.trino_port,
                user=self._signed_in_user(),
                catalog=target,
                schema=schema,
                **get_trino_settings().trino_connect_args(),
            )

        listing = session("information_schema")
        try:
            cursor = listing.cursor()
            cursor.execute(
                "SELECT table_schema, table_name "
                "FROM information_schema.views WHERE strpos(view_definition, ?) > 0",
                [source],
            )
            views = [(str(schema), str(name)) for schema, name in cursor.fetchall()]
        finally:
            listing.close()
        rebound: list[str] = []
        for schema, name in views:
            qualified = f"{quoted_target}.{quote_identifier(schema)}.{quote_identifier(name)}"
            connection = session(schema)
            try:
                cursor = connection.cursor()
                # SHOW CREATE VIEW keeps the view's comment, security mode and
                # location, so only the catalog it reads changes.
                cursor.execute(f"SHOW CREATE VIEW {qualified}")
                (statement,) = cursor.fetchone()
                replaced = _CREATE_VIEW.sub("CREATE OR REPLACE VIEW", str(statement), count=1)
                if replaced == statement:
                    raise ValueError(f"Unexpected SHOW CREATE VIEW output for {schema}.{name}")
                rewritten = _rename_catalog(replaced, source, quoted_target)
                if rewritten == replaced:
                    # It only shares a prefix with the run catalog, or names it
                    # in text alone: nothing to rebind.
                    continue
                cursor.execute(rewritten)
                cursor.fetchall()
            finally:
                connection.close()
            rebound.append(f"{schema}.{name}")
        return rebound

    def get_connection(
        self, schema: str | None = None, session_properties: dict[str, str] | None = None
    ):
        """Open a DB-API connection to Trino, provisioning any owned WAP catalog first.

        `schema` optionally scopes the connection; `session_properties` are set
        on it (for example a catalog's ``expire_snapshots_min_retention``).
        """
        self._provision_resolved_catalog()
        extra: dict[str, Any] = {}
        if session_properties:
            extra["session_properties"] = dict(session_properties)
        # Queries carry the run and step that asked for them, so Trino's own
        # query list and event listener can be read by run.
        stamp = phlo_observe.work_stamp()
        if stamp:
            extra["client_tags"] = [
                f"phlo_{key}={value.replace(',', '_')}" for key, value in stamp.items()
            ]
            extra["source"] = "phlo"
        connection = connect(
            host=self.host or config.trino_host,
            port=self.port or config.trino_port,
            user=self.acting_as or self._signed_in_user(),
            catalog=self._resolved_catalog(),
            schema=schema,
            **get_trino_settings().trino_connect_args(),
            **extra,
        )
        return _GovernedConnection(
            connection, ref=self._resolved_ref(), catalog=self._resolved_catalog(), schema=schema
        )

    def for_ref(self, ref: str) -> TrinoResource:
        """Return a resource configured for the requested Iceberg ref."""
        return TrinoResource(
            host=self.host,
            port=self.port,
            user=self.user,
            catalog=self.catalog,
            ref=ref,
            runtime=None,
            acting_as=self.acting_as,
        )

    @contextmanager
    def cursor(self, schema: str | None = None, session_properties: dict[str, str] | None = None):
        """Yield an active Trino cursor, closing cursor and connection on exit.

        The proxy's ``close`` finishes any open query observation before the
        inner cursor closes, so an abandoned result set still emits its
        ``trino.query`` event.
        """
        conn = (
            self.get_connection(schema=schema, session_properties=session_properties)
            if session_properties
            else self.get_connection(schema=schema)
        )
        try:
            cursor = conn.cursor()
            if not isinstance(cursor, _ObservedCursor):
                cursor = _ObservedCursor(
                    cursor,
                    ref=self._resolved_ref(),
                    catalog=self._resolved_catalog(),
                    schema=schema,
                    connection=conn,
                )
            try:
                yield cursor
            finally:
                cursor.close()
        finally:
            conn.close()

    def execute(
        self,
        sql: str,
        params: Iterable[object] | None = None,
        schema: str | None = None,
        session_properties: dict[str, str] | None = None,
    ):
        """Execute SQL with optional positional params; return rows, or [] without a result set."""
        params = list(params or [])
        with self.cursor(schema=schema, session_properties=session_properties) as cursor:
            cursor.execute(sql, params)
            if cursor.description is None:
                return []
            return cursor.fetchall()

    def _catalog_bookkeeping(self, sql: str, params: Iterable[object] | None = None) -> list[Any]:
        """Run one catalog bookkeeping statement on an ungoverned system connection."""
        bootstrap = connect(
            host=self.host or config.trino_host,
            port=self.port or config.trino_port,
            user=self._signed_in_user(),
            catalog="system",
            schema="runtime",
            **get_trino_settings().trino_connect_args(),
        )
        try:
            with bootstrap.cursor() as cursor:
                cursor.execute(sql, list(params or []))
                if cursor.description is None:
                    return []
                return cursor.fetchall()
        finally:
            bootstrap.close()

    def register_file_table(self, *, table_format: str, table_name: str, location: str) -> bool:
        """Make a table that lives only as files queryable (``FileTableRegistrar``).

        Trino reads such a table through the catalog whose connector reads its
        format, once the table is registered there. Registering again is a no-op.

        Registration is catalog bookkeeping, not a write to governed data: the
        files already exist and no table content changes. It therefore runs
        like catalog provisioning does, outside the main-write protection that
        guards workload SQL, so a project that protects main can still query
        the file tables it writes.
        """
        catalog = _FILE_TABLE_CATALOGS.get(table_format)
        if catalog is None:
            return False
        namespace, separator, table = table_name.partition(".")
        if not separator or not namespace or not table or "." in table:
            raise ValueError(f"Table name must be namespace.table, got: {table_name}")
        quoted_catalog = self._quote_catalog_identifier(catalog)
        quoted_namespace = self._quote_catalog_identifier(namespace)
        self._catalog_bookkeeping(
            f"CREATE SCHEMA IF NOT EXISTS {quoted_catalog}.{quoted_namespace}"
        )
        known = self._catalog_bookkeeping(
            f"SELECT 1 FROM {quoted_catalog}.information_schema.tables "
            "WHERE table_schema = ? AND table_name = ?",
            [namespace, table],
        )
        if known:
            return True
        try:
            self._catalog_bookkeeping(
                f"CALL {quoted_catalog}.system.register_table("
                f"schema_name => {self._quote_sql_literal(namespace)}, "
                f"table_name => {self._quote_sql_literal(table)}, "
                f"table_location => {self._quote_sql_literal(location)})"
            )
        except Exception as exc:
            # Two writers can announce a new table at the same moment.
            if "already exists" not in str(exc).lower():
                raise
        return True

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        """Describe the Trino session another SQL tool opens (``SessionQueryEngine``).

        Trino has no read-only session; ``read_only`` callers rely on the
        catalog's own grants. The catalog is the base one, or the one
        ``provision_ref_query_catalog`` makes for ``ref``.
        """
        del read_only
        settings = get_trino_settings()
        host = self.host or config.trino_host
        port = self.port or config.trino_port
        credentials = settings.trino_credentials()
        return EngineSession(
            dialect="trino",
            endpoint=f"{settings.trino_scheme()}://{host}:{port}",
            user=credentials[0] if credentials else self.user,
            password=credentials[1] if credentials else None,
            catalog=(
                self.provision_ref_query_catalog(ref)
                if ref
                else self.catalog or config.trino_catalog
            ),
            ca_file=getattr(settings, "_ca_file", None) or None,
        )

    def query(self, sql: str) -> QueryRows:
        """Run one statement and return its columns, Trino type names and rows."""
        with self.cursor() as cursor:
            cursor.execute(sql, [])
            if not cursor.description:
                raise ValueError("Trino did not return column metadata")
            description = cursor.description
            rows = [tuple(row) for row in cursor.fetchall()]
        return QueryRows(
            columns=[str(column[0]) for column in description],
            column_types=[str(column[1]) for column in description],
            rows=rows,
        )

    def is_nan(self, expression: str) -> str:
        """Trino's NaN predicate."""
        return f"is_nan({expression})"

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]:
        """Return ``(name, type)`` per column of a table or view, empty when it is absent."""
        rows = self.execute(
            f"SELECT column_name, data_type FROM {self._quote_catalog_identifier(catalog)}"
            ".information_schema.columns WHERE table_schema = ? AND table_name = ? "
            "ORDER BY ordinal_position",
            [schema.lower(), table.lower()],
        )
        return [(str(name), str(data_type)) for name, data_type in rows]

    def preview(
        self, relation: str, *, limit: int, offset: int = 0, schema: str | None = None
    ) -> QueryPreviewResult:
        """Return one bounded page, fetching one additional row to detect continuation."""
        page_size = max(1, min(limit, 500))
        statement = f"SELECT * FROM {relation}"
        if offset > 0:
            statement = f"{statement} OFFSET {offset}"
        statement = f"{statement} LIMIT {page_size + 1}"
        with self.cursor(schema=schema) as cursor:
            cursor.execute(statement, [])
            description = cursor.description or []
            columns = [str(column[0]) for column in description]
            column_types = [
                str(column[1]) if len(column) > 1 else "unknown" for column in description
            ]
            raw_rows = cursor.fetchall()
        rows = [dict(zip(columns, row, strict=False)) for row in raw_rows[:page_size]]
        return QueryPreviewResult(
            columns=columns,
            column_types=column_types,
            rows=rows,
            has_more=len(raw_rows) > page_size,
        )

    def compact_table(
        self,
        *,
        table_name: str,
        ref: str,
        expected_revision: str | int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, object]:
        """Execute table compaction against this resource's selected ref.

        The requested ref is checked against the connection catalog before any
        SQL is sent, so a caller cannot accidentally compact the default branch
        with a policy intended for another branch.
        """
        parts = table_name.split(".")
        if len(parts) != 2 or any(not _MAINTENANCE_IDENTIFIER.fullmatch(part) for part in parts):
            raise MaintenancePreconditionError(
                "Compaction table_name must be a namespace.table identifier containing only "
                "letters, numbers, and underscores."
            )
        requested_ref = ref or "main"
        effective_ref = self._resolved_ref() or "main"
        if effective_ref != requested_ref:
            raise MaintenancePreconditionError(
                f"Trino executor is configured for ref {effective_ref!r}, "
                f"but compaction requested {requested_ref!r}"
            )
        history_relation = ".".join(
            quote_identifier(part) for part in (*parts[:-1], f"{parts[-1]}$history")
        )
        try:
            snapshot_rows = self.execute(
                f"SELECT snapshot_id FROM {history_relation} "
                "WHERE is_current_ancestor ORDER BY made_current_at DESC LIMIT 1"
            )
        except Exception as exc:  # noqa: BLE001 - no mutation was submitted
            raise MaintenanceExecutionError(MaintenanceExecutionPhase.PREFLIGHT, exc) from exc
        current_snapshot_id = int(snapshot_rows[0][0]) if snapshot_rows else None
        if expected_revision != current_snapshot_id:
            raise MaintenancePreconditionError(
                "Iceberg snapshot changed before compaction: "
                f"expected {expected_revision!r}, current {current_snapshot_id!r}"
            )
        sql = f"ALTER TABLE {'.'.join(quote_identifier(part) for part in parts)} EXECUTE optimize"
        logger.info(
            "trino_iceberg_compaction_requested",
            table_name=table_name,
            ref=effective_ref,
            catalog=self._resolved_catalog(),
            operation_id=operation_id,
        )
        try:
            rows = self.execute(sql)
        except Exception as exc:  # noqa: BLE001 - DDL submission outcome is ambiguous
            raise MaintenanceExecutionError(MaintenanceExecutionPhase.SUBMISSION, exc) from exc
        return {
            "table_name": table_name,
            "ref": effective_ref,
            "catalog": self._resolved_catalog(),
            "sql": sql,
            "rows": rows,
        }

    def expire_snapshots_table(
        self,
        *,
        table_name: str,
        ref: str,
        expected_revision: str | int | None,
        retention_hours: int,
        retain_last: int,
        operation_id: str | None = None,
        allow_below_safe_floor: bool = False,
    ) -> dict[str, object]:
        """Submit guarded, non-atomic Iceberg snapshot expiry through Trino.

        The history read protects the selected catalog reference immediately
        before submission, but Trino's threshold procedure cannot bind an exact
        deletion set, serialize concurrent work on other Nessie references, or
        enforce the caller's retain-last count.
        """
        parts = table_name.split(".")
        if len(parts) != 2 or any(not _MAINTENANCE_IDENTIFIER.fullmatch(part) for part in parts):
            raise MaintenancePreconditionError(
                "Snapshot expiry table_name must be a namespace.table identifier containing only "
                "letters, numbers, and underscores."
            )
        if retention_hours <= 0 or retain_last < 1:
            raise MaintenancePreconditionError(
                "Snapshot expiry requires positive retention_hours and retain_last."
            )
        requested_ref = ref or "main"
        effective_ref = self._resolved_ref() or "main"
        if effective_ref != requested_ref:
            raise MaintenancePreconditionError(
                f"Trino executor is configured for ref {effective_ref!r}, "
                f"but snapshot expiry requested {requested_ref!r}"
            )
        history_relation = ".".join(
            quote_identifier(part) for part in (*parts[:-1], f"{parts[-1]}$history")
        )
        try:
            snapshot_rows = self.execute(
                f"SELECT snapshot_id FROM {history_relation} "
                "WHERE is_current_ancestor ORDER BY made_current_at DESC LIMIT 1"
            )
        except Exception as exc:  # noqa: BLE001 - no mutation was submitted
            raise MaintenanceExecutionError(MaintenanceExecutionPhase.PREFLIGHT, exc) from exc
        current_snapshot_id = int(snapshot_rows[0][0]) if snapshot_rows else None
        if expected_revision != current_snapshot_id:
            raise MaintenancePreconditionError(
                "Iceberg snapshot changed before snapshot expiry: "
                f"expected {expected_revision!r}, current {current_snapshot_id!r}"
            )
        relation = ".".join(quote_identifier(part) for part in parts)
        sql = (
            f"ALTER TABLE {relation} EXECUTE expire_snapshots("
            f"retention_threshold => '{retention_hours}h')"
        )
        logger.info(
            "trino_iceberg_snapshot_expiry_requested",
            table_name=table_name,
            ref=effective_ref,
            catalog=self._resolved_catalog(),
            retention_hours=retention_hours,
            retain_last=retain_last,
            operation_id=operation_id,
        )
        # Trino's Iceberg connector refuses a threshold under its own minimum
        # (7d by default). Only a window the user chose explicitly (passed
        # with allow_below_safe_floor) lowers it, for this statement only.
        session_properties = None
        if allow_below_safe_floor and retention_hours < SAFE_MIN_RETENTION_HOURS:
            session_properties = {
                f"{self._resolved_catalog()}.expire_snapshots_min_retention": f"{retention_hours}h"
            }
        try:
            rows = self.execute(sql, session_properties=session_properties)
        except Exception as exc:  # noqa: BLE001 - DDL submission outcome is ambiguous
            raise MaintenanceExecutionError(MaintenanceExecutionPhase.SUBMISSION, exc) from exc
        return {
            "table_name": table_name,
            "ref": effective_ref,
            "catalog": self._resolved_catalog(),
            "sql": sql,
            "session_properties": session_properties or {},
            "preflight": {"snapshot_id": current_snapshot_id},
            "retain_last": {
                "requested": retain_last,
                "enforced": False,
                "reason": "trino_expire_snapshots_supports_retention_threshold_only",
            },
            "rows": rows,
        }

    def read_dataframe(
        self,
        query: str | LogicalRelation,
        params: Iterable[object] | None = None,
        *,
        schema: str | None = None,
        schema_class: type[Any] | None = None,
    ) -> pd.DataFrame:
        """Execute a read query and return results as a pandas DataFrame.

        `query` is a SQL string or a logical relation read with ``SELECT *``;
        `schema_class`, when given, applies lightweight Pandera-style type
        coercion. RuntimeError carries SQL/relation context when execution
        fails.
        """
        sql = self._read_dataframe_sql(query)
        params_list = list(params or [])
        context = _query_context(query, sql)
        try:
            with self.cursor(schema=schema) as cursor:
                cursor.execute(sql, params_list)
                columns = _columns_from_description(cursor.description)
                rows = [] if cursor.description is None else cursor.fetchall()
        except Exception as exc:  # noqa: BLE001 - attach query context for workflow authors
            raise RuntimeError(f"Trino query failed for {context}: {exc}") from exc

        try:
            frame = pd.DataFrame(rows, columns=columns)
            if schema_class is not None:
                frame = apply_schema_types(frame, schema_class)
            return frame
        except Exception as exc:  # noqa: BLE001 - attach query context for workflow authors
            schema_context = (
                f" with schema {schema_class.__name__}" if schema_class is not None else ""
            )
            raise RuntimeError(
                f"Trino DataFrame conversion failed for {context}{schema_context}: {exc}"
            ) from exc

    def read_table(
        self,
        table: str | LogicalRelation,
        *,
        columns: Iterable[str] | None = None,
        limit: int | None = None,
        params: Iterable[object] | None = None,
        schema: str | None = None,
        schema_class: type[Any] | None = None,
    ) -> pd.DataFrame:
        """Read a table or logical relation into a pandas DataFrame.

        Selects all columns unless `columns` narrows them; `limit` bounds the
        row count and must be non-negative.
        """
        selected = _render_columns(columns)
        relation = _render_table(table)
        sql = f"SELECT {selected} FROM {relation}"
        if limit is not None:
            if limit < 0:
                raise ValueError("limit must be non-negative")
            sql = f"{sql} LIMIT {limit}"
        return self.read_dataframe(sql, params=params, schema=schema, schema_class=schema_class)

    def _read_dataframe_sql(self, query: str | LogicalRelation) -> str:
        if isinstance(query, LogicalRelation):
            return f"SELECT * FROM {query.render()}"
        return query

    def wait_ready(
        self,
        *,
        timeout: float = 60.0,
        interval: float = 1.0,
        schema: str | None = None,
    ) -> None:
        """Wait for Trino to accept queries, retrying on startup/connection errors.

        Polls with "SELECT 1" every `interval` seconds until `timeout`
        expires. Transient errors are retried; non-transient ones raise
        immediately, and TimeoutError is raised once the deadline passes.

        Example:
            >>> trino = TrinoResource()
            >>> trino.wait_ready(timeout=30.0, interval=2.0)
        """
        deadline = time.monotonic() + timeout
        last_error: Exception | None = None
        interval = max(interval, 0.0)
        while time.monotonic() < deadline:
            try:
                self.execute("SELECT 1", schema=schema)
                logger.info(
                    "trino_wait_ready_succeeded",
                    host=self.host or config.trino_host,
                    port=self.port or config.trino_port,
                    schema=schema,
                )
                return
            except Exception as exc:  # noqa: BLE001 - surface real error after timeout
                if not _is_transient_trino_error(exc):
                    logger.exception(
                        "trino_wait_ready_non_transient_error",
                        host=self.host or config.trino_host,
                        port=self.port or config.trino_port,
                        schema=schema,
                    )
                    raise
                last_error = exc
                logger.debug(
                    "trino_wait_ready_retry",
                    host=self.host or config.trino_host,
                    port=self.port or config.trino_port,
                    schema=schema,
                    retry_interval_seconds=interval,
                )
                time.sleep(interval)
        logger.error(
            "trino_wait_ready_timeout",
            host=self.host or config.trino_host,
            port=self.port or config.trino_port,
            schema=schema,
            timeout_seconds=timeout,
        )
        raise TimeoutError(f"Trino not ready after {timeout:.1f}s") from last_error


_QUERY_STATS = {
    "processedRows": "rows_read",
    "processedBytes": "bytes_read",
    "peakMemoryBytes": "peak_memory_bytes",
    "queuedTimeMillis": "queued_ms",
    "cpuTimeMillis": "cpu_ms",
}


def _query_stats(stats: Any) -> dict[str, Any]:
    """What Trino reports it did for a finished query."""
    if not isinstance(stats, dict):
        return {}
    return {
        name: stats[key]
        for key, name in _QUERY_STATS.items()
        if isinstance(stats.get(key), int | float)
    }


def _is_transient_trino_error(exc: Exception) -> bool:
    """Return True when the exception chain looks transient enough to retry."""
    for error in iter_exception_chain(exc):
        message = str(error).lower()
        if "server_starting_up" in message:
            return True
        if any(
            snippet in message
            for snippet in (
                "connection refused",
                "failed to establish",
                "max retries exceeded",
                "temporarily unavailable",
                "connection reset",
                "connection aborted",
                "timed out",
            )
        ):
            return True
        # errno values are Linux socket codes: ECONNRESET, ECONNREFUSED, EHOSTUNREACH.
        errno = getattr(error, "errno", None)
        if errno in {104, 111, 113}:
            return True
        error_code = getattr(error, "error_code", None)
        if error_code:
            error_name = getattr(error_code, "name", None)
            if error_name and "server_starting_up" in str(error_name).lower():
                return True
            error_value = getattr(error_code, "code", None)
            if error_value and "server_starting_up" in str(error_value).lower():
                return True
        error_name = getattr(error, "error_name", None)
        if error_name and "server_starting_up" in str(error_name).lower():
            return True
        module_name = getattr(error.__class__, "__module__", "")
        class_name = error.__class__.__name__.lower()
        if module_name.startswith(("urllib3", "requests")):
            return True
        if "connectionerror" in class_name or "connection" in class_name:
            return True
    return False


def _columns_from_description(description: Any) -> list[str] | None:
    if description is None:
        return None
    columns: list[str] = []
    for column in description:
        name = getattr(column, "name", None)
        if name is None:
            name = column[0]
        columns.append(str(name))
    return columns


def _render_columns(columns: Iterable[str] | None) -> str:
    if columns is None:
        return "*"
    rendered = list(columns)
    if not rendered:
        return "*"
    return ", ".join("*" if column == "*" else quote_identifier(column) for column in rendered)


def _render_table(table: str | LogicalRelation) -> str:
    if isinstance(table, LogicalRelation):
        return table.render()
    return ".".join(quote_identifier(part) for part in table.split("."))


def _query_context(query: str | LogicalRelation, sql: str) -> str:
    if isinstance(query, LogicalRelation):
        return f"relation {query!r}"
    return f"SQL {_sanitize_sql_context(sql)!r}"


def _sanitize_sql_context(sql: str, *, max_length: int = 300) -> str:
    sanitized: list[str] = []
    in_string = False
    index = 0
    while index < len(sql):
        char = sql[index]
        if in_string:
            if char == "'":
                if index + 1 < len(sql) and sql[index + 1] == "'":
                    index += 2
                    continue
                in_string = False
            index += 1
            continue
        if char == "'":
            sanitized.append("'?'")
            in_string = True
        else:
            sanitized.append(char)
        index += 1
    rendered = "".join(sanitized)
    if len(rendered) > max_length:
        return f"{rendered[: max_length - 3]}..."
    return rendered
