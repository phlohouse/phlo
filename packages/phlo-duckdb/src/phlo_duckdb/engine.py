"""DuckDB as phlo's ``query_engine``: queries run in-process on the selected table store.

DuckDB holds no data of its own here. Each connection asks the selected
``table_store`` how to attach its tables (``EngineAttachableTableStore``) and
makes that catalogue the default, so ``raw.events`` and ``lake.raw.events`` both
resolve. A store that cannot be attached is refused with a message naming it.
"""

from __future__ import annotations

import os
import re
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
from phlo.cache_folders import mark_cache
from phlo.capabilities.interfaces import (
    EngineAttachableTableStore,
    EngineAttachment,
    EngineSecret,
    EngineSession,
    QueryPreviewResult,
    QueryRows,
)
from phlo.capabilities.refs import is_owned_ref
from phlo.exceptions import PhloConfigError, redact_sensitive_text

from phlo_duckdb.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

ENGINE_NAME = "duckdb"


def quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _options_sql(options: Mapping[str, Any]) -> str:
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


def attach_sql(attachment: EngineAttachment) -> str:
    """Return the ``ATTACH`` statement for ``attachment``."""
    return (
        f"ATTACH {quote_literal(attachment.path)} AS {quote_identifier(attachment.alias)}"
        + _options_sql(attachment.options)
    )


def attach(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Attach ``attachment``; an error does not repeat the password in its address."""
    try:
        conn.execute(attach_sql(attachment))
    except duckdb.Error as exc:
        raise type(exc)(redact_sensitive_text(str(exc))) from None


def _secret_value_sql(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return quote_literal(str(value))


def secret_sql(name: str, secret: EngineSecret) -> str:
    """Return the statement that registers ``secret`` for this connection only."""
    parts = [f"TYPE {secret.kind}"]
    parts.extend(
        f"{key.upper()} {_secret_value_sql(value)}"
        for key, value in secret.options.items()
        if value is not None
    )
    return f"CREATE OR REPLACE TEMPORARY SECRET {quote_identifier(name)} ({', '.join(parts)})"


# Secret options that only say where a store is; every other option is a credential.
_ADDRESS_OPTIONS = frozenset(
    {"provider", "region", "endpoint", "use_ssl", "url_style", "scope", "account_id"}
)


def dbt_attach_path(attachment: EngineAttachment) -> str:
    """Return the attach path for a dbt profile, as an ``env_var()`` reference when secret.

    A path that carries a password (a Postgres catalogue's connection string)
    goes into this process's environment, which the dbt process inherits,
    instead of into the profile file in the project.
    """
    if not attachment.path_is_secret:
        return attachment.path
    name = f"PHLO_DUCKDB_ATTACH_{re.sub(r'[^A-Za-z0-9]', '_', attachment.alias).upper()}_PATH"
    os.environ[name] = attachment.path
    return "{{ env_var('" + name + "') }}"


def dbt_secret(index: int, secret: EngineSecret) -> dict[str, Any]:
    """Return ``secret`` as a dbt-duckdb profile entry that holds no credential.

    dbt writes its profile into the project, where it could be committed, so
    each credential becomes an ``env_var()`` reference and its value goes into
    this process's environment, which the dbt process phlo starts next inherits.
    """
    entry: dict[str, Any] = {"type": secret.kind}
    for key, value in secret.options.items():
        if value is None:
            continue
        if key in _ADDRESS_OPTIONS or isinstance(value, bool):
            entry[key] = value
            continue
        name = f"PHLO_DUCKDB_SECRET_{index}_{key.upper()}"
        os.environ[name] = str(value)
        entry[key] = "{{ env_var('" + name + "') }}"
    return entry


def dbt_settings(attachment: EngineAttachment) -> dict[str, str]:
    """Return the attachment's settings for a dbt profile, their values as ``env_var()``."""
    entries: dict[str, str] = {}
    for key, value in attachment.settings.items():
        name = f"PHLO_DUCKDB_SETTING_{re.sub(r'[^A-Za-z0-9]', '_', key).upper()}"
        os.environ[name] = value
        entries[key] = "{{ env_var('" + name + "') }}"
    return entries


def table_store_attachment(
    *, read_only: bool, runtime: Any = None, ref: str | None = None
) -> EngineAttachment:
    """Return how DuckDB attaches the selected table store, or raise PhloConfigError.

    ``ref`` names a private copy of the tables; the live ones are attached without it.
    """
    from phlo.capabilities import resolve_capability

    resolution = resolve_capability("table_store", runtime=runtime)
    if resolution is None:
        # A CLI process has not discovered plugins yet; do it once.
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
        resolution = resolve_capability("table_store", runtime=runtime)
    if resolution is None:
        raise PhloConfigError(
            message="DuckDB has no table store to query: none is installed or selected",
            suggestions=["Install phlo-ducklake and set capabilities.defaults.table_store"],
        )
    provider = resolution.provider
    on_ref = {"ref": ref} if ref else {}
    attachment = (
        provider.engine_attachment(ENGINE_NAME, read_only=read_only, **on_ref)
        if isinstance(provider, EngineAttachableTableStore)
        else None
    )
    if (
        attachment is None
        and not read_only
        and isinstance(provider, EngineAttachableTableStore)
        and provider.engine_attachment(ENGINE_NAME, read_only=True, **on_ref) is not None
    ):
        raise PhloConfigError(
            message=(f"DuckDB reads the {resolution.name!r} table store but cannot write it"),
            suggestions=[
                "Query it from notebooks, the Query page or previews with DuckDB",
                "Build pipelines and dbt models with a query engine that writes it "
                "(for example trino)",
            ],
        )
    if attachment is None and ref:
        raise PhloConfigError(
            message=f"DuckDB cannot read {ref!r} of the {resolution.name!r} table store",
            suggestions=["Use a query engine that reads it (for example trino)"],
        )
    if attachment is None:
        raise PhloConfigError(
            message=f"The {resolution.name!r} table store cannot be attached to DuckDB",
            suggestions=[
                "Use a table store DuckDB can attach, such as ducklake",
                "Or select a query engine that serves this table store (for example trino)",
            ],
        )
    return attachment


def tls_ca_statements() -> tuple[str, ...]:
    """Make DuckDB's HTTPS client trust the stack's CA when the project runs with TLS.

    DuckDB verifies HTTPS against its own CA list, not ``SSL_CERT_FILE``, so
    without this it cannot reach Nessie's Iceberg catalogue (or MinIO) over
    TLS. The bundle holds the stack's CA and the public roots, so stores
    outside the stack stay reachable.
    """
    from phlo.config import tls

    ca = tls.ca_file()
    if ca is None:
        return ()
    bundle = Path(ca).with_name(tls.CA_BUNDLE_FILE)
    if bundle.is_file():
        ca = str(bundle)
    return (
        f"INSTALL {quote_identifier('httpfs')}",
        f"LOAD {quote_identifier('httpfs')}",
        f"SET ca_cert_file = {quote_literal(ca)}",
    )


def setting_statements(attachment: EngineAttachment) -> tuple[str, ...]:
    """Return the SQL for the settings that DuckDB takes only before the first attach."""
    return tuple(
        f"SET {quote_identifier(name)} = {quote_literal(value)}"
        for name, value in attachment.settings.items()
    )


def setup_statements(attachment: EngineAttachment, *, extension_directory: str) -> tuple[str, ...]:
    """Return the SQL that gives a fresh DuckDB session the project's tables.

    The same steps ``open_connection`` takes, as statements another DuckDB
    process can run: extensions, settings, secrets, ``ATTACH`` and ``USE``. Settings
    and secrets carry credentials.
    """
    if attachment.filesystems:
        # A filesystem registered from Python cannot be handed over as SQL.
        raise PhloConfigError(
            message=(
                "The table store's files are read through a Python filesystem "
                f"({', '.join(fs.protocol for fs in attachment.filesystems)}), which a "
                "separate DuckDB process cannot use"
            ),
            suggestions=["Run this DuckDB work in-process, or keep the tables in an S3 bucket"],
        )
    if attachment.prepare:
        attachment.prepare()
    statements = [f"SET extension_directory = {quote_literal(extension_directory)}"]
    # Python's DuckDB has icu built in and other programs may not: without it
    # `now() - interval 1 day` is an error, and DuckDB does not load it for that by itself.
    for name in dict.fromkeys((*attachment.extensions, "icu")):
        statements.extend([f"INSTALL {quote_identifier(name)}", f"LOAD {quote_identifier(name)}"])
    statements.extend(tls_ca_statements())
    statements.extend(setting_statements(attachment))
    statements.extend(
        secret_sql(f"phlo_{attachment.alias}_{index}", secret)
        for index, secret in enumerate(attachment.secrets)
    )
    statements.append(attach_sql(attachment))
    target = quote_identifier(attachment.alias)
    if attachment.schema is not None:
        target = f"{target}.{quote_identifier(attachment.schema)}"
    statements.append(f"USE {target}")
    return tuple(statements)


def register_filesystems(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Register the fsspec filesystems the attachment's files are read through."""
    if not attachment.filesystems:
        return
    import fsspec

    for filesystem in attachment.filesystems:
        conn.register_filesystem(fsspec.filesystem(filesystem.protocol, **dict(filesystem.options)))


def load_extensions(conn: duckdb.DuckDBPyConnection, names: tuple[str, ...]) -> None:
    for name in names:
        # As SQL: `conn.load_extension` holds up every other thread of Python until it is done.
        load = f"LOAD {quote_identifier(name)}"
        try:
            conn.execute(load)
        except duckdb.Error:
            conn.execute(f"INSTALL {quote_identifier(name)}")
            conn.execute(load)
    # DuckDB can also have installed them by itself, on the load.
    [(folder,)] = conn.execute("SELECT current_setting('extension_directory')").fetchall()
    if folder and Path(folder).is_dir():
        mark_cache(Path(folder))


def use_attachment(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Make the attached catalogue the default, so ``raw.events`` needs no catalogue name.

    A catalogue without a ``main`` schema (an Iceberg REST catalogue, say) is selected
    through the attachment's ``schema``, or any schema it has; one with no schemas
    yet is left unselected, and its tables are named in full.
    """
    alias = quote_identifier(attachment.alias)
    if attachment.schema is None:
        try:
            conn.execute(f"USE {alias}")
            return
        except duckdb.CatalogException:
            pass
    schemas = [
        row[0]
        for row in conn.execute(
            "SELECT schema_name FROM duckdb_schemas() WHERE database_name = ? ORDER BY schema_name",
            [attachment.alias],
        ).fetchall()
    ]
    preferred = [name for name in (attachment.schema, "main") if name in schemas]
    chosen = (preferred or schemas or [None])[0]
    if chosen is not None:
        conn.execute(f"USE {alias}.{quote_identifier(chosen)}")


def start_duckdb(
    attachment: EngineAttachment, extension_directory: str | None = None
) -> duckdb.DuckDBPyConnection:
    """Return an in-memory DuckDB that is ready for the attachment, with nothing attached."""
    settings = get_settings()
    config: dict[str, Any] = {
        "extension_directory": extension_directory or settings.extension_directory(),
        "TimeZone": "UTC",
        # A person's own saved secrets are not for phlo's queries, so DuckDB looks where none
        # can be. Without `allow_persistent_secrets`, DuckLake cannot attach a catalogue in
        # PostgreSQL.
        "secret_directory": f"{os.devnull}/no-secrets",
    }
    if settings.duckdb_threads > 0:
        config["threads"] = settings.duckdb_threads
    if settings.duckdb_memory_limit.strip():
        config["memory_limit"] = settings.duckdb_memory_limit.strip()
    conn = duckdb.connect(config=config)
    try:
        load_extensions(conn, attachment.extensions)
        ca_statements = tls_ca_statements()
        if ca_statements:
            load_extensions(conn, ("httpfs",))
            conn.execute(ca_statements[-1])
        for statement in setting_statements(attachment):
            conn.execute(statement)
    except Exception:
        conn.close()
        raise
    return conn


def start_key(attachment: EngineAttachment, directory: str) -> tuple[Any, ...]:
    """What ``start_duckdb`` goes by: DuckDBs with the same key were started the same way.

    The process comes first, since a forked child has none of a DuckDB's threads.
    """
    settings = get_settings()
    return (
        os.getpid(),
        directory,
        attachment.extensions,
        tuple(attachment.settings.items()),
        settings.duckdb_threads,
        settings.duckdb_memory_limit,
        tls_ca_statements(),
    )


def _secret_names(attachment: EngineAttachment) -> list[str]:
    return [f"phlo_{attachment.alias}_{index}" for index in range(len(attachment.secrets))]


def _attach_store(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    register_filesystems(conn, attachment)
    for name, secret in zip(_secret_names(attachment), attachment.secrets, strict=True):
        conn.execute(secret_sql(name, secret))
    attach(conn, attachment)


def take_turn(attachment: EngineAttachment) -> AbstractContextManager[None]:
    """Make the store ready to attach; what this returns is held while it is attached."""
    if attachment.prepare:
        attachment.prepare()
    return attachment.turn() if attachment.turn else nullcontext()


def open_store(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Attach the store to a DuckDB that ``start_duckdb`` gave, and select it."""
    _attach_store(conn, attachment)
    use_attachment(conn, attachment)


def open_connection(
    attachment: EngineAttachment, *, extension_directory: str | None = None
) -> duckdb.DuckDBPyConnection:
    """Return an in-memory connection with ``attachment`` attached and selected."""
    conn = start_duckdb(attachment, extension_directory)
    try:
        open_store(conn, attachment)
    except Exception:
        conn.close()
        raise
    return conn


# DuckDBs between reads, with their extensions loaded and nothing attached:
# starting one takes longer than most reads. The key is ``start_key``.
_idle: dict[tuple[Any, ...], list[duckdb.DuckDBPyConnection]] = {}
# As many as one run builds assets at the same time. Each idle one takes about 5 MB.
MAX_IDLE = 8


def _only_selects(conn: duckdb.DuckDBPyConnection, sql: str) -> bool:
    try:
        statements = conn.extract_statements(sql)
    except duckdb.Error:
        return False
    return all(statement.type == duckdb.StatementType.SELECT for statement in statements)


class DuckDBEngine:
    """Run SQL with DuckDB against the selected table store."""

    # ``preview`` applies access_policies itself (see phlo_duckdb.access_policies).
    previews_apply_access_policies = True

    def __init__(self, *, read_only: bool = False, ref: str | None = None) -> None:
        self.read_only = read_only
        # The private copy this engine reads in place of the live tables.
        self.ref = ref
        # Catalog name of each private copy this process reads next to the live tables.
        self._ref_catalogs: dict[str, str] = {}

    def for_ref(self, ref: str) -> DuckDBEngine:
        """Return an engine on ``ref``, with only that attached.

        A private copy goes by the live catalogue's name, so a query written for
        the live tables reads the copy, whether or not it names the catalogue.
        """
        return DuckDBEngine(read_only=self.read_only, ref=ref)

    def provision_ref_query_catalog(self, ref: str) -> str:
        """Attach the private copy ``ref`` to this engine's queries, read only.

        DuckDB runs in the caller's process, so the catalog is an ``ATTACH``
        each later connection makes, and lasts as long as this engine does.
        """
        if not is_owned_ref(ref):
            raise ValueError("Only private copies phlo made can be attached")
        attachment = table_store_attachment(read_only=True, ref=ref)
        self._ref_catalogs[ref] = f"{attachment.alias}_{ref}"
        return self._ref_catalogs[ref]

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Stop attaching the private copy ``ref``."""
        if not is_owned_ref(ref):
            raise ValueError("Only private copies phlo made can be detached")
        self._ref_catalogs.pop(ref, None)

    @property
    def catalog(self) -> str:
        """Return the catalogue name the table store is attached under."""
        return table_store_attachment(read_only=True, ref=self.ref).alias

    @contextmanager
    def connect(
        self, *, read_only: bool | None = None
    ) -> Generator[duckdb.DuckDBPyConnection, None, None]:
        attachment = table_store_attachment(
            read_only=self.read_only if read_only is None else read_only, ref=self.ref
        )
        with take_turn(attachment):
            conn = open_connection(attachment)
            try:
                for ref, alias in list(self._ref_catalogs.items()):
                    copy = table_store_attachment(read_only=True, ref=ref)
                    attach(conn, replace(copy, alias=alias))
                yield conn
            finally:
                conn.close()

    @contextmanager
    def _reading(self, sql: str = "SELECT 1") -> Generator[duckdb.DuckDBPyConnection, None, None]:
        """Yield a read-only session to run ``sql`` in, on a DuckDB kept from an earlier read.

        A DuckDB is kept only when nothing but SELECTs ran in it: those cannot
        leave a setting, a table or another database behind for the next read.
        """
        attachment = table_store_attachment(read_only=True, ref=self.ref)
        if attachment.filesystems:
            # They stay registered, and may hold credentials.
            with self.connect(read_only=True) as conn:
                yield conn
            return
        directory = get_settings().extension_directory()
        idle = _idle.setdefault(start_key(attachment, directory), [])
        try:
            root = idle.pop()
        except IndexError:
            root = start_duckdb(attachment, directory)
        keep = False
        try:
            with take_turn(attachment):
                _attach_store(root, attachment)
                attached = [attachment.alias]
                for ref, alias in list(self._ref_catalogs.items()):
                    attach(
                        root, replace(table_store_attachment(read_only=True, ref=ref), alias=alias)
                    )
                    attached.append(alias)
                session = root.cursor()
                try:
                    use_attachment(session, attachment)
                    only_selects = _only_selects(session, sql)
                    yield session
                finally:
                    session.close()
                if only_selects:
                    for alias in attached:
                        root.execute(f"DETACH {quote_identifier(alias)}")
                    for name in _secret_names(attachment):
                        root.execute(f"DROP TEMPORARY SECRET {quote_identifier(name)}")
                    keep = len(idle) < MAX_IDLE
        finally:
            if keep:
                idle.append(root)
            else:
                root.close()

    def execute(
        self, sql: str, params: Any = None, schema: str | None = None
    ) -> list[tuple[Any, ...]]:
        """Run ``sql`` and return its rows (an empty list for statements without rows)."""
        with self.connect() as conn:
            if schema:
                conn.execute(f"USE {quote_identifier(self.catalog)}.{quote_identifier(schema)}")
            cursor = conn.execute(sql, params or [])
            return cursor.fetchall() if cursor.description else []

    def query(self, sql: str) -> QueryRows:
        """Run one statement and return its columns, DuckDB type names and rows."""
        with self._reading(sql) as conn:
            cursor = conn.execute(sql)
            description = cursor.description or []
            rows = cursor.fetchall()
        return QueryRows(
            columns=[column[0] for column in description],
            column_types=[str(column[1]) for column in description],
            rows=[tuple(row) for row in rows],
        )

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]:
        """Return ``(name, type)`` per column of a table or view, empty when it is absent."""
        with self._reading() as conn:
            rows = conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_catalog = ? AND lower(table_schema) = lower(?) "
                "AND lower(table_name) = lower(?) ORDER BY ordinal_position",
                [catalog, schema, table],
            ).fetchall()
        return [(str(name), str(data_type)) for name, data_type in rows]

    def preview(
        self, relation: str, *, limit: int, offset: int = 0, schema: str | None = None
    ) -> QueryPreviewResult:
        """Return one bounded page of ``relation``, with ``access_policies`` applied.

        Observatory's table pages read through here, so the policies for whoever
        looks apply, as on the read-only path.
        """
        from phlo_duckdb.access_policies import (
            LakeLayout,
            apply_access_policies,
            configured_policies,
        )

        policies = configured_policies()
        page = max(1, min(limit, 500))
        parts = [part for part in relation.split(".") if part]
        if schema and len(parts) == 1:
            parts = [schema, *parts]
        target = ".".join(quote_identifier(part.strip('"')) for part in parts)
        with self._reading() as conn:
            sql = apply_access_policies(
                f"SELECT * FROM {target}", policies, LakeLayout.read(conn, self.catalog)
            )
            cursor = conn.execute(
                f"SELECT * FROM ({sql}) AS phlo_preview "
                f"LIMIT {page + 1} OFFSET {max(0, int(offset))}"
            )
            description = cursor.description or []
            rows = cursor.fetchall()
        columns = [column[0] for column in description]
        return QueryPreviewResult(
            columns=columns,
            column_types=[str(column[1]) for column in description],
            rows=[dict(zip(columns, row, strict=True)) for row in rows[:page]],
            has_more=len(rows) > page,
        )

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        """Describe a DuckDB session on the table store (``SessionQueryEngine``).

        DuckDB runs in the caller's process, so the session is its setup SQL:
        the table store attached and selected, as ``connect`` does here. For a
        private copy (``ref``) only the copy is attached, under the live
        catalog's name, so nothing in the session can reach the live tables.
        """
        attachment = table_store_attachment(read_only=read_only, ref=ref or self.ref)
        return EngineSession(
            dialect=ENGINE_NAME,
            catalog=attachment.alias,
            schema=attachment.schema,
            setup_sql=setup_statements(
                attachment, extension_directory=get_settings().extension_directory()
            ),
        )

    def sql_function_names(self) -> frozenset[str]:
        """Every function name DuckDB accepts, upper-cased, for portability checks."""
        with duckdb.connect(config={"allow_persistent_secrets": False}) as conn:
            rows = conn.execute("SELECT DISTINCT upper(function_name) FROM duckdb_functions()")
            return frozenset(str(row[0]) for row in rows.fetchall())

    def dbt_profile_output(
        self, *, schema: str, threads: int | None = None, ref: str | None = None
    ) -> dict[str, Any]:
        """Return a dbt-duckdb output that attaches the table store and builds into it.

        For a private copy (``ref``) only the copy is attached, under the live
        catalog's name: whatever a model names, it cannot reach the live tables.
        """
        attachment = table_store_attachment(read_only=False, ref=ref or self.ref)
        settings = get_settings()
        options = {
            key: value
            for key, value in attachment.options.items()
            if value is not None and value is not False
        }
        return {
            "type": "duckdb",
            "path": ":memory:",
            "database": attachment.alias,
            "schema": schema,
            "threads": threads or settings.duckdb_dbt_threads,
            "extensions": list(attachment.extensions),
            **(
                {
                    "secrets": [
                        dbt_secret(index, secret) for index, secret in enumerate(attachment.secrets)
                    ]
                }
                if attachment.secrets
                else {}
            ),
            **(
                {
                    "filesystems": [
                        {"fs": filesystem.protocol, **dict(filesystem.options)}
                        for filesystem in attachment.filesystems
                    ]
                }
                if attachment.filesystems
                else {}
            ),
            "settings": {
                "extension_directory": settings.extension_directory(),
                "TimeZone": "UTC",
            },
            # dbt sets the ones above for every cursor, which is too late for these.
            **(
                {
                    "plugins": [
                        {
                            "module": "phlo_duckdb.dbt_plugin",
                            "config": {"before_attach": dbt_settings(attachment)},
                        }
                    ]
                }
                if attachment.settings
                else {}
            ),
            "attach": [
                {
                    "path": dbt_attach_path(attachment),
                    "alias": attachment.alias,
                    **({"options": options} if options else {}),
                }
            ],
        }
