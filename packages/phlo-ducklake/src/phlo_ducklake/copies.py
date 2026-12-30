"""Private copies of the lakehouse (``phlo.capabilities.LakeCopyStore``).

DuckLake keeps every table's state in a small catalogue database that points
at immutable Parquet files. A copy is therefore a copy of that database alone:
it reads the same files, and whatever is written to it adds files only the
copy knows. SQLite catalogues are copied to a file beside the live one, and
catalogues in Postgres or MotherDuck to a schema of the same database.

Two things keep the lakehouse and its copies apart:

- the live lakehouse deletes no file while a copy exists, since the copy may read
  it (:func:`release_files`);
- the files a copy wrote are handed to the live lakehouse's own list of files to
  delete when the copy goes, so they are not left behind.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.lake_copies import lake_copy_expired
from phlo.capabilities.refs import is_try_ref
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_ducklake.connection import (
    apply_settings,
    attach_catalogue,
    lake_connection,
    load_extensions,
    new_connection,
    quote_identifier,
    quote_literal,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from phlo_ducklake.settings import DuckLakeSettings

logger = get_logger(__name__)

COPY_BACKENDS = ("sqlite", "postgres", "motherduck")
_SUFFIX = ".sqlite"
_PARTIAL = ".partial"
# Kept next to DuckLake's own tables in a copy: the snapshot it started from.
_ORIGIN_TABLE = "phlo_copy_origin"
# Above any id a lakehouse reaches, and still a BIGINT.
_COPY_FILE_IDS = 1 << 60


def _check(ref: str) -> None:
    if not is_try_ref(ref):
        raise ValueError(f"{ref!r} is not a private copy phlo made")


def _backend(settings: DuckLakeSettings) -> tuple[str, str]:
    backend, location = settings.catalog()
    if backend not in COPY_BACKENDS:
        raise PhloConfigError(
            message=f"A DuckLake with a {backend} catalogue cannot be copied",
            suggestions=[
                "Use a sqlite (the default), postgres or motherduck catalogue in DUCKLAKE_CATALOG"
            ],
        )
    return backend, location


def _copies_dir(location: str) -> Path:
    path = Path(location)
    return path.with_name(f"{path.name}.copies")


def copy_settings(settings: DuckLakeSettings, ref: str) -> DuckLakeSettings:
    """Return the settings that open the copy ``ref``, over the same data directory."""
    _check(ref)
    backend, location = _backend(settings)
    # Resolved once here, so the copy keeps reading the live lakehouse's data.
    update: dict[str, Any] = {"ducklake_data_path": settings.data_path()}
    if backend == "sqlite":
        update["ducklake_catalog"] = f"sqlite:{_copies_dir(location) / (ref + _SUFFIX)}"
    else:
        update["ducklake_metadata_schema"] = ref
    return settings.model_copy(update=update)


@contextmanager
def _catalogue_database(settings: DuckLakeSettings) -> Generator[Any, None, None]:
    """A connection with the catalogue database itself attached as ``catalogue``."""
    conn = new_connection(settings.extension_directory())
    try:
        load_extensions(conn, settings.catalogue_extensions())
        apply_settings(conn, settings.engine_settings())
        attach_catalogue(conn, settings, "catalogue")
        yield conn
    finally:
        conn.close()


def _postgres_execute(conn: Any, sql: str) -> None:
    conn.execute(f"CALL postgres_execute('catalogue', {quote_literal(sql)})")


def open_copies(settings: DuckLakeSettings) -> list[str]:
    """Return every copy's ref, one still being made included."""
    backend, location = settings.catalog()
    if backend == "sqlite":
        directory = _copies_dir(location)
        if not directory.is_dir():
            return []
        names = {
            path.name.removesuffix(_PARTIAL).removesuffix(_SUFFIX)
            for path in directory.iterdir()
            if path.name.endswith((_SUFFIX, _SUFFIX + _PARTIAL))
        }
        return sorted(name for name in names if is_try_ref(name))
    if backend == "motherduck":
        with _catalogue_database(settings) as conn:
            rows = conn.execute(
                "SELECT schema_name FROM duckdb_schemas() WHERE database_name = 'catalogue'"
            ).fetchall()
        return sorted(str(name) for (name,) in rows if is_try_ref(str(name)))
    if backend == "postgres":
        with _catalogue_database(settings) as conn:
            rows = conn.execute(
                "SELECT * FROM postgres_query('catalogue', "
                "'SELECT nspname::text FROM pg_catalog.pg_namespace')"
            ).fetchall()
        return sorted(str(name) for (name,) in rows if is_try_ref(str(name)))
    # Nothing can have copied another backend's catalogue.
    return []


def create_copy(settings: DuckLakeSettings, ref: str, *, source: str) -> None:
    """Copy the catalogue ``source`` (the live one for ``main``) as ``ref``."""
    _check(ref)
    backend, _ = _backend(settings)
    if ref in open_copies(settings):
        raise PhloConfigError(message=f"The lakehouse already has a copy {ref!r}")
    origin = settings if source == "main" else copy_settings(settings, source)
    if settings.local_catalog_missing():
        # A lakehouse nothing has written to yet is an empty lakehouse.
        with lake_connection(settings):
            pass
    if backend == "sqlite":
        _create_sqlite(settings, ref, origin)
    elif backend == "motherduck":
        _create_motherduck(settings, ref, origin)
    else:
        _create_postgres(settings, ref, origin)
    logger.info("ducklake_copy_created", ref=ref, source=source)


def _create_sqlite(settings: DuckLakeSettings, ref: str, origin: DuckLakeSettings) -> None:
    target = Path(copy_settings(settings, ref).catalog()[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    # The partial file exists before the live catalogue is read, so a clean-up
    # that starts meanwhile already sees a copy and keeps the files it needs.
    partial = target.with_name(target.name + _PARTIAL)
    try:
        source_uri = f"{Path(origin.catalog()[1]).absolute().as_uri()}?mode=ro"
        with (
            closing(sqlite3.connect(partial)) as copy,
            closing(sqlite3.connect(source_uri, uri=True, timeout=30)) as live,
        ):
            live.backup(copy)
            copy.execute(f"DROP TABLE IF EXISTS {_ORIGIN_TABLE}")
            copy.execute(f"CREATE TABLE {_ORIGIN_TABLE} (snapshot_id BIGINT)")
            copy.execute(
                f"INSERT INTO {_ORIGIN_TABLE} SELECT max(snapshot_id) FROM ducklake_snapshot"
            )
            copy.commit()
        partial.replace(target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def _create_postgres(settings: DuckLakeSettings, ref: str, origin: DuckLakeSettings) -> None:
    source_schema = origin.metadata_schema() or "public"
    old, new = quote_literal(source_schema), quote_literal(ref)
    with _catalogue_database(settings) as conn:
        # Committed first, so a clean-up that starts meanwhile sees the copy.
        _postgres_execute(conn, f"CREATE SCHEMA {quote_identifier(ref)}")
        try:
            # DuckDB opens a Postgres transaction as REPEATABLE READ, so every
            # table is copied as of one moment while others keep writing.
            conn.execute("BEGIN")
            _postgres_execute(
                conn,
                "DO $phlo$ DECLARE name text; BEGIN "
                "FOR name IN SELECT tablename FROM pg_catalog.pg_tables "
                f"WHERE schemaname = {old} AND tablename LIKE 'ducklake\\_%' LOOP "
                f"EXECUTE format('CREATE TABLE %I.%I (LIKE %I.%I INCLUDING ALL)', "
                f"{new}, name, {old}, name); "
                f"EXECUTE format('INSERT INTO %I.%I SELECT * FROM %I.%I', "
                f"{new}, name, {old}, name); END LOOP; "
                f"EXECUTE format('CREATE TABLE %I.%I AS SELECT max(snapshot_id) AS snapshot_id "
                f"FROM %I.ducklake_snapshot', {new}, '{_ORIGIN_TABLE}', {new}); END $phlo$",
            )
            conn.execute("COMMIT")
        except BaseException:
            _drop_schema(settings, ref)
            raise


def _create_motherduck(settings: DuckLakeSettings, ref: str, origin: DuckLakeSettings) -> None:
    source = origin.metadata_schema() or "main"
    copy = f"catalogue.{quote_identifier(ref)}"
    with _catalogue_database(settings) as conn:
        # Committed first, so a clean-up that starts meanwhile sees the copy.
        conn.execute(f"CREATE SCHEMA {copy}")
        try:
            conn.execute("BEGIN")
            tables = conn.execute(
                "SELECT table_name FROM duckdb_tables() WHERE database_name = 'catalogue' "
                "AND schema_name = ? AND starts_with(table_name, 'ducklake_')",
                [source],
            ).fetchall()
            for (table,) in tables:
                name = quote_identifier(table)
                conn.execute(
                    f"CREATE TABLE {copy}.{name} AS "
                    f"SELECT * FROM catalogue.{quote_identifier(source)}.{name}"
                )
            conn.execute(
                f"CREATE TABLE {copy}.{_ORIGIN_TABLE} AS "
                f"SELECT max(snapshot_id) AS snapshot_id FROM {copy}.ducklake_snapshot"
            )
            conn.execute("COMMIT")
        except BaseException:
            _drop_schema(settings, ref)
            raise


def _drop_schema(settings: DuckLakeSettings, ref: str) -> None:
    with _catalogue_database(settings) as conn:
        if settings.catalog()[0] == "motherduck":
            conn.execute(f"DROP SCHEMA IF EXISTS catalogue.{quote_identifier(ref)} CASCADE")
        else:
            _postgres_execute(conn, f"DROP SCHEMA IF EXISTS {quote_identifier(ref)} CASCADE")


def _join(base: str, path: str, relative: Any) -> str:
    return f"{base}{path}" if relative else path


def _files_written(settings: DuckLakeSettings) -> list[tuple[int, str, bool]]:
    """``(id, path, path is under the data directory)`` of the files only this copy wrote."""
    files: list[tuple[int, str, bool]] = []
    with lake_connection(settings) as conn:
        metadata = settings.metadata_database()
        for table, id_column in (
            ("ducklake_data_file", "data_file_id"),
            ("ducklake_delete_file", "delete_file_id"),
        ):
            rows = conn.execute(
                f"SELECT f.{id_column}, f.path, f.path_is_relative, t.path, t.path_is_relative, "
                "s.path, s.path_is_relative "
                f"FROM {metadata}.{table} f "
                f"JOIN {metadata}.ducklake_table t ON t.table_id = f.table_id "
                f"JOIN {metadata}.ducklake_schema s ON s.schema_id = t.schema_id "
                f"WHERE f.begin_snapshot > (SELECT max(snapshot_id) FROM {metadata}.{_ORIGIN_TABLE})"
            ).fetchall()
            for file_id, path, relative, table_path, table_rel, schema_path, schema_rel in rows:
                full = _join(
                    _join(schema_path or "", table_path or "", table_rel), str(path), relative
                )
                under_data = bool(relative and table_rel and schema_rel)
                files.append((int(file_id), full, under_data))
    return sorted(set(files))


def _finished(copy: DuckLakeSettings) -> bool:
    """Whether making this copy completed (its origin is recorded last)."""
    if copy.catalog()[0] == "sqlite":
        return not copy.local_catalog_missing()
    with _catalogue_database(copy) as conn:
        if copy.catalog()[0] == "motherduck":
            return bool(
                conn.execute(
                    "SELECT 1 FROM duckdb_tables() WHERE database_name = 'catalogue' "
                    "AND schema_name = ? AND table_name = ?",
                    [copy.metadata_schema(), _ORIGIN_TABLE],
                ).fetchall()
            )
        found = conn.execute(
            "SELECT * FROM postgres_query('catalogue', "
            + quote_literal(
                "SELECT 1 FROM pg_catalog.pg_tables WHERE schemaname = "
                f"{quote_literal(copy.metadata_schema())} AND tablename = '{_ORIGIN_TABLE}'"
            )
            + ")"
        ).fetchall()
    return bool(found)


def drop_copy(settings: DuckLakeSettings, ref: str) -> None:
    """Delete the copy and queue the files only it wrote for the live lakehouse to delete."""
    _check(ref)
    backend, _ = _backend(settings)
    if ref not in open_copies(settings):
        return
    copy = copy_settings(settings, ref)
    # A copy that was never finished took no writes, and has no catalogue to ask.
    written = _files_written(copy) if _finished(copy) else []
    if written:
        queue = f"{settings.metadata_database()}.ducklake_files_scheduled_for_deletion"
        with lake_connection(settings) as conn:
            # The copy numbered its files as the live lakehouse numbers its own: keep them apart.
            conn.executemany(
                f"INSERT INTO {queue} (data_file_id, path, path_is_relative, schedule_start) "
                "VALUES (?, ?, ?, now())",
                [[_COPY_FILE_IDS + file_id, path, relative] for file_id, path, relative in written],
            )
    if backend == "sqlite":
        target = Path(copy.catalog()[1])
        for suffix in ("", _PARTIAL, "-wal", "-shm", "-journal"):
            target.with_name(target.name + suffix).unlink(missing_ok=True)
    else:
        _drop_schema(settings, ref)
    logger.info("ducklake_copy_dropped", ref=ref, files_written=len(written))


def release_files(settings: DuckLakeSettings) -> bool:
    """Whether the live lakehouse may delete files no snapshot of its own uses.

    Copies past their keep time are dropped first. While another one is open
    the files stay queued, and the next clean-up after it goes deletes them.
    """
    remaining = []
    for ref in open_copies(settings):
        if lake_copy_expired(ref):
            drop_copy(settings, ref)
        else:
            remaining.append(ref)
    if remaining:
        logger.info("ducklake_files_kept_for_copies", copies=remaining)
    return not remaining
