"""DuckLake table store: phlo's table-store contract on local Parquet and a catalogue file.

Every write is one DuckDB transaction, so it lands as one DuckLake snapshot or
not at all. DuckLake has snapshots but no branches, so the store accepts only
the ``main`` ref and refuses others instead of writing somewhere unexpected.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable, Collection, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from phlo import telemetry
from phlo.capabilities.change_merge import (
    CURRENT_VIEW_SUFFIX,
    DELETED_AT_COLUMN,
    ROW_HASH_COLUMN,
    STORE_COLUMNS,
    ChangeMergePolicy,
)
from phlo.capabilities.interfaces import (
    BucketAddress,
    CatalogueHome,
    CatalogueMove,
    CatalogueService,
    DroppedTable,
    EngineAttachment,
    FilesHome,
    FilesMove,
    HostedCatalogue,
    LakeSize,
    TableColumn,
    TableDetails,
    TableExport,
    TableStateObservation,
    TableStoreSupport,
)
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_ducklake import catalogue_move, copies, files_move
from phlo_ducklake.connection import (
    lake_attachment,
    lake_connection,
    new_connection,
    quote_identifier,
    retry_transient,
)
from phlo_ducklake.dropped import (
    NamedRange,
    bringing_back,
    dropped_tables,
    names_in_use,
    names_of,
)
from phlo_ducklake.names import TableName
from phlo_ducklake.schema import (
    SCHEMA_POLICIES,
    SchemaPolicy,
    align,
    arrow_table,
    create_table_sql,
    is_untyped,
    pandera_to_arrow,
    plan_write,
    stored_schema,
    table_arrow_schema,
    validate_declared_schema,
    without_untyped,
)
from phlo_ducklake.settings import DuckLakeSettings, get_settings

logger = get_logger(__name__)

# DuckLake partition transforms (ALTER TABLE ... SET PARTITIONED BY).
PARTITION_TRANSFORMS = frozenset({"identity", "year", "month", "day", "hour"})

DUCKLAKE_TABLE_STORE_SUPPORT = TableStoreSupport(
    supports_refs=False,
    partition_transforms=PARTITION_TRANSFORMS,
    supports_snapshots=True,
    supports_compaction=True,
    supports_vacuum=True,
    schema_policies=SCHEMA_POLICIES,
    merge_policies=frozenset({"change_detection", "soft_delete", "current_view"}),
)


def check_ref(override_ref: str | None) -> None:
    """Accept the default ref only; DuckLake has no branches."""
    if override_ref in (None, "", "main"):
        return
    raise PhloConfigError(
        message=f"The DuckLake table store has no branches; got ref {override_ref!r}",
        suggestions=[
            "Write to the main ref (set wap.enabled: false in phlo.yaml for a DuckLake project)",
            "Use the Iceberg table store with Nessie for branch-isolated writes",
        ],
    )


class DuckLakeResource:
    """Table store backed by the project's DuckLake."""

    def __init__(self, settings: DuckLakeSettings | None = None) -> None:
        self._settings = settings

    @property
    def settings(self) -> DuckLakeSettings:
        return self._settings or get_settings()

    @property
    def support(self) -> TableStoreSupport:
        return DUCKLAKE_TABLE_STORE_SUPPORT

    @property
    def catalog_name(self) -> str:
        return self.settings.ducklake_catalog_name

    def _name(self, table_name: str) -> TableName:
        return TableName.parse(table_name, self.settings.ducklake_default_namespace)

    def connect(self, *, read_only: bool = False) -> Any:
        """Return a context manager yielding a DuckDB connection with the lakehouse attached."""
        return lake_connection(self.settings, read_only=read_only)

    # -- Engine attachment -------------------------------------------------

    def engine_attachment(
        self, engine: str, *, read_only: bool = False, ref: str | None = None
    ) -> EngineAttachment | None:
        """Tell DuckDB how to attach the lakehouse; other engines cannot read it directly.

        ``ref`` attaches a private copy of the lakehouse instead of the live one.
        """
        # ast-grep-ignore: no-tool-name-check, reason: DuckLake is an extension of DuckDB, so no other engine attaches it
        if engine != "duckdb":
            return None
        if ref not in (None, "", "main"):
            if ref not in self.list_lake_copies():
                raise PhloConfigError(message=f"The lakehouse has no copy {ref!r}")
            return lake_attachment(copies.copy_settings(self.settings, ref), read_only=read_only)
        if not read_only:
            self.settings.prepare_local_paths()
        return lake_attachment(self.settings, read_only=read_only)

    def table_root(self) -> str:
        """Return the folder that holds the schemas (``TableFolderStore``)."""
        return self.settings.data_path()

    # -- Private copies (LakeCopyStore) ------------------------------------

    def create_lake_copy(self, ref: str, *, source: str) -> None:
        """Copy the catalogue as it is now; the copy reads the same data files."""
        copies.create_copy(self.settings, ref, source=source)

    def list_lake_copies(self) -> list[str]:
        """Return the refs of the copies that exist."""
        return copies.open_copies(self.settings)

    def drop_lake_copy(self, ref: str) -> None:
        """Delete the copy, and the files only it wrote once no other copy is open."""
        copies.drop_copy(self.settings, ref)
        with self.connect() as conn:
            self._delete_unused_files(conn)

    def _delete_unused_files(self, conn: Any) -> list[str]:
        """Delete the files no snapshot uses any more, unless a private copy may read them."""
        if not copies.release_files(self.settings):
            return []
        return [
            str(row[0])
            for row in conn.execute(
                f"CALL ducklake_cleanup_old_files({_literal(self.catalog_name)}, "
                "cleanup_all => true)"
            ).fetchall()
        ]

    # -- Schemas -----------------------------------------------------------

    def schema_from_validation_schema(self, validation_schema: type[Any]) -> pa.Schema:
        """Arrow schema for a Pandera model, including the dlt and phlo metadata columns."""
        return pandera_to_arrow(validation_schema)

    def schema_from_arrow(self, arrow_schema: Any) -> pa.Schema:
        """Use the staged Arrow schema with every column nullable."""
        return pa.schema([pa.field(f.name, f.type, nullable=True) for f in arrow_schema])

    def _table_schema(self, conn: Any, name: TableName) -> pa.Schema | None:
        return table_arrow_schema(conn, self.catalog_name, name.namespace, name.table)

    # -- Table lifecycle ---------------------------------------------------

    def ensure_table(
        self,
        *,
        table_name: str,
        schema: Any,
        partition_spec: Sequence[tuple[str, str] | str] | None = None,
        override_ref: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> pa.Schema:
        """Create the table when absent; otherwise check the declaration against it."""
        check_ref(override_ref)
        if not isinstance(schema, pa.Schema):
            raise PhloConfigError(
                message="The DuckLake table store takes a pyarrow.Schema",
                suggestions=["Pass validation_schema or a pyarrow schema as table_schema"],
            )
        name = self._name(table_name)
        partitions = _partition_sql(partition_spec)
        schema = without_untyped(schema)
        # Runs starting together may race to create the schema; the loser retries.
        return retry_transient(
            lambda: self._ensure_table_once(name, schema, partitions, schema_policy)
        )

    def _ensure_table_once(
        self,
        name: TableName,
        schema: pa.Schema,
        partitions: Sequence[str],
        schema_policy: SchemaPolicy,
    ) -> pa.Schema:
        with self.connect() as conn:
            existing = self._table_schema(conn, name)
            if existing is not None:
                validate_declared_schema(
                    existing, schema, table_name=str(name), schema_policy=schema_policy
                )
                if partitions:
                    self._warn_other_partitions(conn, name, partitions)
                return existing
            stored_schema(schema, self.settings.extension_directory())
            with _labelled_transaction(conn, self.catalog_name, name, "create"):
                self._create(conn, name, schema, partitions)
            logger.info("ducklake_table_created", table_name=str(name))
            return self._table_schema(conn, name) or schema

    def _create(
        self, conn: Any, name: TableName, schema: pa.Schema, partitions: Sequence[str]
    ) -> None:
        """Create the table in the open transaction."""
        qualified = name.qualified(self.catalog_name)
        conn.execute(
            f"CREATE SCHEMA IF NOT EXISTS "
            f"{quote_identifier(self.catalog_name)}.{quote_identifier(name.namespace)}"
        )
        conn.execute(create_table_sql(qualified, schema))
        if partitions:
            conn.execute(f"ALTER TABLE {qualified} SET PARTITIONED BY ({', '.join(partitions)})")

    def _warn_other_partitions(self, conn: Any, name: TableName, partitions: Sequence[str]) -> None:
        held = _partition_sql(_table_partition_spec(conn, self.settings, name), check=False)
        if held != list(partitions):
            logger.warning(
                f"partition_spec asks for ({', '.join(partitions)}), but {name} is partitioned by "
                f"({', '.join(held) or 'nothing'}). It counts only when a table is created, so "
                "the table stays as it is.",
                table_name=str(name),
            )

    def table_exists(self, table_name: str) -> bool:
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            return self._table_schema(conn, name) is not None

    # -- Writes ------------------------------------------------------------

    def _write(
        self, mode: Literal["append", "merge", "overwrite"], **kwargs: Any
    ) -> dict[str, int]:
        """Write in one snapshot, retried when a concurrent writer held the catalogue."""
        return retry_transient(lambda: self._write_once(mode, **kwargs))

    def _write_once(
        self,
        mode: Literal["append", "merge", "overwrite"],
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None,
        schema_policy: SchemaPolicy,
        unique_key: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
    ) -> dict[str, int]:
        check_ref(override_ref)
        name = self._name(table_name)
        incoming = pq.read_table(str(data_path))
        if mode == "merge":
            incoming = _deduplicate(
                incoming,
                unique_key or "",
                deduplication_method,
                deduplication_order_by,
                self.settings.extension_directory(),
            )
        with self.connect() as conn:
            target = self._table_schema(conn, name)
            if target is None:
                raise PhloConfigError(
                    message=f"Table {name} does not exist; ensure_table creates it first"
                )
            incoming = _without_untyped_extras(incoming, target)
            additions = plan_write(
                incoming.schema, target, table_name=str(name), schema_policy=schema_policy
            )
            target = pa.schema([*target, *additions])
            if schema_policy == "drop_extra":
                incoming = incoming.select([c for c in incoming.column_names if c in target.names])
            staged = align(incoming, target, table_name=str(name))  # noqa: F841  # reason: scanned by DuckDB
            qualified = name.qualified(self.catalog_name)
            columns = ", ".join(quote_identifier(field.name) for field in target)
            conn.execute("BEGIN")
            try:
                for field in additions:
                    conn.execute(
                        f"ALTER TABLE {qualified} ADD COLUMN {quote_identifier(field.name)} "
                        f"{_sql_type(conn, field)}"
                    )
                rows_deleted = 0
                if mode == "overwrite":
                    rows_deleted = int(
                        conn.execute(f"SELECT count(*) FROM {qualified}").fetchall()[0][0]
                    )
                    conn.execute(f"DELETE FROM {qualified}")
                if mode == "merge":
                    key = quote_identifier(_require_key(unique_key, target))
                    rows_deleted = int(
                        conn.execute(
                            f"SELECT count(*) FROM {qualified} t "
                            f"WHERE t.{key} IN (SELECT s.{key} FROM staged s)"
                        ).fetchall()[0][0]
                    )
                    if rows_deleted:
                        conn.execute(
                            f"DELETE FROM {qualified} WHERE {key} IN (SELECT {key} FROM staged)"
                        )
                conn.execute(f"INSERT INTO {qualified} ({columns}) SELECT {columns} FROM staged")
                _ensure_snapshot_macro(conn, self.catalog_name)
                _label_commit(conn, self.catalog_name, name, mode)
                conn.execute("COMMIT")
            except Exception:
                _rollback(conn)
                raise
            result = {"rows_inserted": len(incoming), "rows_deleted": rows_deleted}
            _record_commit(
                conn, self.settings, name, mode, added=len(incoming), removed=rows_deleted
            )
        logger.debug(f"ducklake_{mode}_completed", table_name=str(name), **result)
        return result

    def append_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> dict[str, int]:
        """Append a staged Parquet file in one snapshot."""
        return self._write(
            "append",
            table_name=table_name,
            data_path=data_path,
            override_ref=override_ref,
            schema_policy=schema_policy,
        )

    def merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> dict[str, int]:
        """Upsert by ``unique_key``: replace matching rows and insert the rest in one snapshot."""
        return self._write(
            "merge",
            table_name=table_name,
            data_path=data_path,
            override_ref=override_ref,
            schema_policy=schema_policy,
            unique_key=unique_key,
            deduplication_method=deduplication_method,
            deduplication_order_by=deduplication_order_by,
        )

    def change_merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        policy: ChangeMergePolicy,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> dict[str, int]:
        """Upsert only new and changed rows and soft-delete missing keys, in one snapshot.

        With ``policy.change_detection`` a content hash (``_phlo_row_hash``) of
        every source column except load metadata and ``hash_exclude`` decides
        whether a row changed. With ``policy.soft_delete`` the batch is the
        full set of live rows (per ``delete_scope`` values when set): other
        live keys get ``_phlo_deleted_at``, and a key that returns is live
        again. Nothing is committed when no row changed. Retried when a
        concurrent writer held the catalogue.
        """
        return retry_transient(
            lambda: self._change_merge_once(
                table_name=table_name,
                data_path=data_path,
                unique_key=unique_key,
                policy=policy,
                override_ref=override_ref,
                deduplication_method=deduplication_method,
                deduplication_order_by=deduplication_order_by,
                schema_policy=schema_policy,
            )
        )

    def _change_merge_once(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        policy: ChangeMergePolicy,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> dict[str, int]:
        check_ref(override_ref)
        name = self._name(table_name)
        incoming = _deduplicate(
            pq.read_table(str(data_path)),
            unique_key,
            deduplication_method,
            deduplication_order_by,
            self.settings.extension_directory(),
        )
        incoming = incoming.drop_columns(
            [column for column in incoming.column_names if column in STORE_COLUMNS]
        )
        policy.check_columns(incoming.column_names, table_name=str(name))
        with self.connect() as conn:
            target = self._table_schema(conn, name)
            if target is None:
                raise PhloConfigError(
                    message=f"Table {name} does not exist; ensure_table creates it first"
                )
            incoming = _without_untyped_extras(incoming, target)
            additions = plan_write(
                incoming.schema, target, table_name=str(name), schema_policy=schema_policy
            )
            store_fields = [
                field
                for field, wanted in (
                    (pa.field(ROW_HASH_COLUMN, pa.string()), policy.change_detection),
                    (pa.field(DELETED_AT_COLUMN, pa.timestamp("us", tz="UTC")), policy.soft_delete),
                )
                if wanted and field.name not in target.names
            ]
            target = pa.schema([*target, *additions, *store_fields])
            if schema_policy == "drop_extra":
                incoming = incoming.select([c for c in incoming.column_names if c in target.names])
            # After drop_extra, so the hash and scope only name columns that are written.
            dropped_scope = [c for c in policy.delete_scope if c not in incoming.column_names]
            if dropped_scope:
                raise PhloConfigError(
                    message=f"soft_delete scope columns {dropped_scope} are not columns of {name}",
                    suggestions=["Add them to the table, or use a scope the table keeps"],
                )
            hashed = policy.hashed_columns(incoming.column_names, unique_key)
            if policy.change_detection and not hashed:
                raise PhloConfigError(
                    message=f"change_detection has no columns to hash in {name}",
                    suggestions=["Remove columns from hash_exclude"],
                )
            staged = align(incoming, target, table_name=str(name))  # noqa: F841  # reason: scanned by DuckDB
            qualified = name.qualified(self.catalog_name)
            key = quote_identifier(_require_key(unique_key, target))
            columns = ", ".join(quote_identifier(field.name) for field in target)
            has_hash = ROW_HASH_COLUMN in target.names
            has_deleted = DELETED_AT_COLUMN in target.names
            row_hash = quote_identifier(ROW_HASH_COLUMN)
            deleted_at = quote_identifier(DELETED_AT_COLUMN)
            if policy.change_detection:
                fields = ", ".join(
                    f"{quote_identifier(c)} := {quote_identifier(c)}" for c in hashed
                )
                select = (
                    f"SELECT * REPLACE (md5(CAST(to_json(struct_pack({fields})) AS VARCHAR)) "
                    f"AS {row_hash}) FROM staged"
                )
            else:
                select = "SELECT * FROM staged"
            conn.execute(f"CREATE TEMP TABLE phlo_incoming AS {select}")
            changed = [
                "t.phlo_key IS NULL",
                *(
                    [f"t.{row_hash} IS DISTINCT FROM i.{row_hash}"]
                    if policy.change_detection
                    else []
                ),
                *([f"t.{deleted_at} IS NOT NULL"] if has_deleted else []),
            ]
            if not policy.change_detection:
                changed = ["TRUE"]
            live = ", ".join(
                [
                    f"{key} AS phlo_key",
                    *([row_hash] if has_hash else []),
                    *([deleted_at] if has_deleted else []),
                ]
            )
            # DuckDB writes one database per transaction, so the plan is a
            # query re-read inside it rather than a temporary table.
            changed_sql = (
                "SELECT i.*, t.phlo_key IS NULL AS phlo_new FROM phlo_incoming i "
                f"LEFT JOIN (SELECT {live} FROM {qualified}) t ON t.phlo_key = i.{key} "
                f"WHERE {' OR '.join(changed)}"
            )
            conn.execute("BEGIN")
            try:
                for field in [*additions, *store_fields]:
                    conn.execute(
                        f"ALTER TABLE {qualified} ADD COLUMN {quote_identifier(field.name)} "
                        f"{_sql_type(conn, field)}"
                    )
                counts = _first_row(
                    conn.execute(
                        "SELECT count(*) FILTER (WHERE phlo_new), "
                        f"count(*) FILTER (WHERE NOT phlo_new) FROM ({changed_sql})"
                    )
                ) or (0, 0)
                inserted, updated = int(counts[0]), int(counts[1])
                if inserted or updated:
                    # Collected first: once written, the rows no longer look changed.
                    rows = arrow_table(conn, f"SELECT * FROM ({changed_sql})")
                    conn.register("phlo_changed", rows)
                if updated:
                    # An UPDATE, so DuckLake's change feed shows updates, not delete + insert.
                    assignments = ", ".join(
                        f"{quote_identifier(field.name)} = c.{quote_identifier(field.name)}"
                        for field in target
                        if field.name != unique_key
                    )
                    conn.execute(
                        f"UPDATE {qualified} AS t SET {assignments} FROM phlo_changed c "
                        f"WHERE NOT c.phlo_new AND t.{key} = c.{key}"
                    )
                if inserted:
                    conn.execute(
                        f"INSERT INTO {qualified} ({columns}) "
                        f"SELECT {columns} FROM phlo_changed WHERE phlo_new"
                    )
                deleted = 0
                # An empty batch is more likely an outage than an emptied source.
                if policy.soft_delete and len(incoming):
                    # A row is in scope when its whole scope tuple is in the batch,
                    # not when each value turns up in some row of it.
                    scope = (
                        " AND EXISTS (SELECT 1 FROM phlo_incoming s WHERE "
                        + " AND ".join(
                            f"s.{quote_identifier(c)} IS NOT DISTINCT FROM t.{quote_identifier(c)}"
                            for c in policy.delete_scope
                        )
                        + ")"
                        if policy.delete_scope
                        else ""
                    )
                    row = _first_row(
                        conn.execute(
                            f"UPDATE {qualified} AS t SET {deleted_at} = ? "
                            f"WHERE t.{deleted_at} IS NULL AND t.{key} NOT IN (SELECT {key} FROM phlo_incoming "
                            f"WHERE {key} IS NOT NULL){scope}",
                            [datetime.now(UTC)],
                        )
                    )
                    deleted = int(row[0]) if row else 0
                view_changed = (
                    self._ensure_current_view(
                        conn, name, target, replace=bool(inserted or updated or deleted)
                    )
                    if policy.current_view
                    else False
                )
                # A column the additive policy brings in is kept even when no row
                # changed (it may be hash-excluded); store-only columns are not.
                changed = bool(inserted or updated or deleted or view_changed or additions)
                if changed:
                    _ensure_snapshot_macro(conn, self.catalog_name)
                    _label_commit(conn, self.catalog_name, name, "merge")
                    conn.execute("COMMIT")
                else:
                    # Nothing changed: no snapshot, and no store columns added for nothing.
                    conn.execute("ROLLBACK")
            except Exception:
                _rollback(conn)
                raise
            if changed:
                _record_commit(
                    conn, self.settings, name, "merge", added=inserted + updated, removed=deleted
                )
        result = {
            "rows_inserted": inserted,
            "rows_updated": updated,
            "rows_unchanged": len(incoming) - inserted - updated,
            "rows_deleted": deleted,
        }
        logger.info("ducklake_change_merge_completed", table_name=str(name), **result)
        return result

    def _has_current_view(self, conn: Any, name: TableName) -> bool:
        view = _current_view(name)
        found = _first_row(
            conn.execute(
                "SELECT count(*) FROM duckdb_views() WHERE database_name = ? "
                "AND schema_name = ? AND view_name = ?",
                [self.catalog_name, view.namespace, view.table],
            )
        )
        return bool(found and found[0])

    def _ensure_current_view(
        self, conn: Any, name: TableName, target: pa.Schema, *, replace: bool
    ) -> bool:
        """Create (or, when the table changed, refresh) ``<namespace>_current.<table>``.

        Returns whether the view was written.
        """
        view = _current_view(name)
        lake = quote_identifier(self.catalog_name)
        if not replace and self._has_current_view(conn, name):
            return False
        store = [c for c in target.names if c in STORE_COLUMNS]
        exclude = f" EXCLUDE ({', '.join(quote_identifier(c) for c in store)})" if store else ""
        where = (
            f" WHERE {quote_identifier(DELETED_AT_COLUMN)} IS NULL"
            if DELETED_AT_COLUMN in target.names
            else ""
        )
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {lake}.{quote_identifier(view.namespace)}")
        conn.execute(
            f"CREATE OR REPLACE VIEW {view.qualified(self.catalog_name)} AS "
            f"SELECT *{exclude} FROM {name.qualified(self.catalog_name)}{where}"
        )
        return True

    def overwrite_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
        schema_policy: SchemaPolicy = "strict",
    ) -> dict[str, int]:
        """Replace every row with the staged file in one snapshot."""
        return self._write(
            "overwrite",
            table_name=table_name,
            data_path=data_path,
            override_ref=override_ref,
            schema_policy=schema_policy,
        )

    def alter_table(
        self,
        *,
        table_name: str,
        changes: Sequence[str],
        check: Callable[[Callable[[str | None], bool]], None],
    ) -> None:
        """Run every ``ALTER TABLE`` change in one snapshot, or none of them.

        ``check`` may refuse first. It gets a function that says whether the table
        has a row that is null in a column, or any row at all for None.
        """
        name = self._name(table_name)
        qualified = name.qualified(self.catalog_name)

        def alter() -> None:
            with (
                self.connect() as conn,
                _labelled_transaction(conn, self.catalog_name, name, "alter"),
            ):

                def holds(column: str | None) -> bool:
                    where = f" WHERE {quote_identifier(column)} IS NULL" if column else ""
                    found = conn.execute(f"SELECT 1 FROM {qualified}{where} LIMIT 1").fetchall()
                    return bool(found)

                check(holds)
                for change in changes:
                    conn.execute(f"ALTER TABLE {qualified} {change}")
                target = self._table_schema(conn, name)
                if target is not None and self._has_current_view(conn, name):
                    self._ensure_current_view(conn, name, target, replace=True)

        retry_transient(alter)

    def drop_table(self, *, table_name: str, override_ref: str | None = None) -> bool:
        """Remove the table; its rows stay readable in the lakehouse's history until it expires."""
        check_ref(override_ref)
        name = self._name(table_name)

        def drop() -> bool:
            with self.connect() as conn:
                if self._table_schema(conn, name) is None:
                    return False
                with _labelled_transaction(conn, self.catalog_name, name, "drop"):
                    conn.execute(f"DROP TABLE {name.qualified(self.catalog_name)}")
                return True

        return retry_transient(drop)

    def dropped_tables(
        self,
        *,
        since: datetime | None = None,
        table_name: str | None = None,
        ignored: Callable[[str], bool] | None = None,
        override_ref: str | None = None,
    ) -> Iterator[DroppedTable]:
        """Yield the dropped tables that the lakehouse's history still holds, the last one first."""
        check_ref(override_ref)
        table = str(self._name(table_name)) if table_name else None
        with self.connect(read_only=True) as conn:
            found = list(
                dropped_tables(
                    conn,
                    self.settings.metadata_database(),
                    since=since,
                    table=table,
                    ignored=ignored,
                )
            )
        yield from found

    def names_in_use(self, names: Collection[str], *, override_ref: str | None = None) -> set[str]:
        """Return those of ``names`` that a dropped table cannot come back under."""
        check_ref(override_ref)
        with self.connect(read_only=True) as conn:
            return names_in_use(conn, self.catalog_name, names)

    def restore_dropped_table(
        self,
        *,
        dropped: DroppedTable,
        as_name: str | None = None,
        by: str | None = None,
        override_ref: str | None = None,
    ) -> str:
        """Copy the rows that the table had before the drop into a table of its name."""
        check_ref(override_ref)
        self._refuse_protected()
        name = self._name(as_name or dropped.table)

        def restore() -> None:
            latest = next(self.dropped_tables(table_name=dropped.table), None)
            if latest is None or latest.drop_id != dropped.drop_id:
                raise LookupError(f"{dropped.table} was brought back, or dropped again, meanwhile.")
            with self.connect() as conn:
                statements = bringing_back(
                    conn,
                    catalog=self.catalog_name,
                    metadata=self.settings.metadata_database(),
                    table_id=int(dropped.drop_id),
                    name=name,
                    by=by,
                )
                conn.execute("BEGIN")
                try:
                    for statement in statements:
                        conn.execute(statement)
                    conn.execute("COMMIT")
                except BaseException:
                    _rollback(conn)
                    raise

        retry_transient(restore)
        logger.info("ducklake_table_undropped", table_name=dropped.table, restored_as=str(name))
        return str(name)

    @staticmethod
    def _refuse_protected() -> None:
        from phlo.plugins.observatory_settings import get_operational_settings

        if get_operational_settings().protect_main:
            raise PermissionError(
                "Direct writes to main are protected, and DuckLake has no branches."
            )

    def delete_rows(
        self, *, table_name: str, predicate: str, override_ref: str | None = None
    ) -> dict[str, int]:
        """Delete rows matching a SQL predicate and report how many went."""
        check_ref(override_ref)
        name = self._name(table_name)
        qualified = name.qualified(self.catalog_name)

        def delete() -> int:
            with (
                self.connect() as conn,
                _labelled_transaction(conn, self.catalog_name, name, "delete"),
            ):
                deleted = _first_row(conn.execute(f"DELETE FROM {qualified} WHERE {predicate}"))
            return int(deleted[0]) if deleted else 0

        return {"rows_deleted": retry_transient(delete)}

    # -- Readback ----------------------------------------------------------

    def observe_table_state(
        self, *, table_name: str, override_ref: str | None = None
    ) -> TableStateObservation:
        """Report whether the table exists, its latest snapshot and a schema hash."""
        check_ref(override_ref)
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            schema = self._table_schema(conn, name)
            if schema is None:
                return TableStateObservation(state="absent")
            snapshot = _latest_table_snapshot(conn, self.settings, name)
        schema_hash = hashlib.sha256(
            json.dumps(
                [[f.name, str(f.type), f.nullable] for f in schema], separators=(",", ":")
            ).encode()
        ).hexdigest()
        return TableStateObservation(
            state="present",
            revision=str(snapshot) if snapshot is not None else None,
            schema_hash=schema_hash,
            metadata={"catalog": self.catalog_name, "table_store": "ducklake"},
        )

    def observe_table_schema(self, *, table_name: str, override_ref: str | None = None) -> Any:
        """Return the table's Arrow schema, or ``None`` when the table does not exist."""
        check_ref(override_ref)
        with self.connect(read_only=True) as conn:
            return self._table_schema(conn, self._name(table_name))

    def max_column_value(
        self, *, table_name: str, column: str, override_ref: str | None = None
    ) -> Any:
        """Return the largest value of ``column``, or ``None`` when absent or empty."""
        check_ref(override_ref)
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            schema = self._table_schema(conn, name)
            if schema is None or column not in schema.names:
                return None
            row = _first_row(
                conn.execute(
                    f"SELECT max({quote_identifier(column)}) FROM {name.qualified(self.catalog_name)}"
                )
            )
        return row[0] if row else None

    # -- History -----------------------------------------------------------

    def list_snapshots(self, *, table_name: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return the lakehouse snapshots that changed this table, newest first."""
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            return _table_snapshots(conn, self.settings, name, limit=limit)

    def rollback_to_snapshot(self, *, table_name: str, snapshot_id: int | str) -> dict[str, Any]:
        """Restore the table's rows as of ``snapshot_id`` as a new snapshot.

        DuckLake history is append-only, so a rollback writes the old contents
        forward; the snapshots in between stay readable until they expire. A
        column that was added since stays, without values, and one that was
        dropped since comes back.
        """
        name = self._name(table_name)
        version = int(snapshot_id)
        retry_transient(lambda: self._rollback_once(name, version))
        return {"rolled_back_to": version}

    def _rollback_once(self, name: TableName, version: int) -> None:
        qualified = name.qualified(self.catalog_name)
        with self.connect() as conn:
            # The table can have had another name then. Read before the transaction: a SQLite
            # catalogue that is being read cannot commit.
            metadata = self.settings.metadata_database()
            names = names_of(conn, metadata, name)
            old = next((named for named in names if named.covers(version)), None)
            if old is None:
                raise LookupError(f"Table {name} did not exist at snapshot {version}")
            source = (
                f"{TableName(old.namespace, old.table).qualified(self.catalog_name)} "
                f"AT (VERSION => {version})"
            )
            columns, dropped = _pair_columns(
                _numbered_columns(conn, metadata, old.table_id, source, version),
                _numbered_columns(conn, metadata, names[0].table_id, qualified, None),
                same_table=old.table_id == names[0].table_id,
                version=version,
            )
            into = ", ".join(quote_identifier(now) for _then, now in columns)
            values = ", ".join(quote_identifier(then) for then, _now in columns)
            with _labelled_transaction(conn, self.catalog_name, name, "rollback"):
                conn.execute(f"CREATE TEMP TABLE phlo_rollback AS SELECT * FROM {source}")
                conn.execute(f"DELETE FROM {qualified}")
                for column, kind in dropped:
                    conn.execute(
                        f"ALTER TABLE {qualified} ADD COLUMN {quote_identifier(column)} {kind}"
                    )
                conn.execute(f"INSERT INTO {qualified} ({into}) SELECT {values} FROM phlo_rollback")

    def outside_backup(self) -> str | None:
        """The catalogue, when it is not the project's own (``OutsideTableStore``).

        A bucket elsewhere is no hindrance: the catalogue in the backup says which files
        each table had.
        """
        return self.settings.outside_catalog()

    # -- Where the files are (MovableFilesStore) ---------------------------

    def files_home(self) -> FilesHome:
        """Where the Parquet files are now."""
        return files_move.files_home(self.settings)

    def plan_files_move(self, bucket: BucketAddress | None) -> FilesMove:
        """Plan their move to ``bucket``, or with None to where the project keeps them itself."""
        return files_move.plan_files_move(self.settings, bucket)

    # -- Where the catalogue is (MovableCatalogueStore) --------------------

    def catalogue_services(self) -> tuple[CatalogueService, ...]:
        """The services that can keep the catalogue."""
        return catalogue_move.SERVICES

    def catalogue_home(self) -> CatalogueHome | None:
        """Where the catalogue is, when a service keeps it."""
        return catalogue_move.catalogue_home(self.settings)

    def plan_catalogue_move(self, to: HostedCatalogue | None) -> CatalogueMove:
        """Plan its move to a service, or with None back into the project."""
        return catalogue_move.plan_catalogue_move(self.settings, to)

    # -- Copying between stores (TableTransferStore) -----------------------

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        """Return every table in the lakehouse as ``namespace.table``."""
        check_ref(override_ref)
        with self.connect(read_only=True) as conn:
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = ? AND table_type = 'BASE TABLE' ORDER BY 1, 2",
                [self.catalog_name],
            ).fetchall()
        return [str(TableName(namespace, table)) for namespace, table in rows]

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        """Say what a table is made of (``TableInventory``)."""
        check_ref(override_ref)
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            columns = conn.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_catalog = ? AND table_schema = ? AND table_name = ? "
                "ORDER BY ordinal_position",
                [self.catalog_name, name.namespace, name.table],
            ).fetchall()
            return TableDetails(
                columns=tuple(
                    TableColumn(column, kind, nullable == "NO")
                    for column, kind, nullable in columns
                ),
                snapshot_id=_latest_table_snapshot(conn, self.settings, name),
                partitioning=tuple(_table_partition_spec(conn, self.settings, name)),
            )

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        """Return the table's exact row count."""
        check_ref(override_ref)
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            row = _first_row(
                conn.execute(f"SELECT count(*) FROM {name.qualified(self.catalog_name)}")
            )
        return int(row[0]) if row else 0

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        """Write the table's current rows as Parquet files of up to a million rows each."""
        check_ref(override_ref)
        name = self._name(table_name)
        directory.mkdir(parents=True, exist_ok=True)
        with self.connect(read_only=True) as conn:
            schema = self._table_schema(conn, name)
            if schema is None:
                raise PhloConfigError(message=f"Table {name} does not exist in the lakehouse")
            partition_spec = _table_partition_spec(conn, self.settings, name)
            # One snapshot for the count and every file, so they agree.
            conn.execute("BEGIN")
            row = _first_row(
                conn.execute(f"SELECT count(*) FROM {name.qualified(self.catalog_name)}")
            )
            rows = int(row[0]) if row else 0
            # A relation streams into Arrow; a DB-API result would copy every row.
            relation = conn.sql(f"SELECT * FROM {name.qualified(self.catalog_name)}")
            if relation is None:
                raise PhloConfigError(message=f"Table {name} returned no relation to export")
            # DuckDB 1.5 renamed fetch_arrow_reader to to_arrow_reader.
            open_reader = getattr(relation, "to_arrow_reader", None) or relation.fetch_arrow_reader
            reader = open_reader(EXPORT_BATCH_ROWS)
            files: list[Path] = []
            for index, batch in enumerate(_batches(reader)):
                path = directory / f"part-{index:05d}.parquet"
                pq.write_table(pa.Table.from_batches([batch]).cast(schema), path)
                files.append(path)
            conn.execute("COMMIT")
        if not files:
            # An empty table still exports one file, so replacing with it empties the target.
            path = directory / "part-00000.parquet"
            pq.write_table(schema.empty_table(), path)
            files.append(path)
        return TableExport(
            table_name=str(name),
            schema=schema,
            files=tuple(files),
            rows=rows,
            partition_spec=tuple(partition_spec),
        )

    def import_table(
        self,
        *,
        export: TableExport,
        replace: bool = False,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Create the table from the export's schema and load its files in one snapshot.

        With ``replace``, a table whose columns differ gets those of the export.
        """
        check_ref(override_ref)
        name = self._name(export.table_name)
        partitions = _partition_sql(list(export.partition_spec) or None)
        stored = stored_schema(export.schema, self.settings.extension_directory())
        return retry_transient(
            lambda: self._import_once(name, export, stored, partitions, replace=replace)
        )

    def _import_once(
        self,
        name: TableName,
        export: TableExport,
        stored: pa.Schema,
        partitions: Sequence[str],
        *,
        replace: bool,
    ) -> dict[str, int]:
        qualified = name.qualified(self.catalog_name)
        columns = ", ".join(quote_identifier(field.name) for field in export.schema)
        with self.connect() as conn:
            target = self._table_schema(conn, name)
            existing = 0
            if target is not None:
                row = _first_row(conn.execute(f"SELECT count(*) FROM {qualified}"))
                existing = int(row[0]) if row else 0
            if existing and not replace:
                raise PhloConfigError(
                    message=f"Table {name} already has {existing} rows",
                    suggestions=["Pass --replace to replace them"],
                )
            if target is not None and not replace:
                validate_declared_schema(
                    target, export.schema, table_name=str(name), schema_policy="strict"
                )
            fits = target is not None and (not replace or target.equals(stored))
            with _labelled_transaction(conn, self.catalog_name, name, "import"):
                if target is not None and fits:
                    conn.execute(f"DELETE FROM {qualified}")
                else:
                    if target is not None:
                        conn.execute(f"DROP TABLE {qualified}")
                    self._create(conn, name, export.schema, partitions)
                inserted = 0
                for path in export.files:
                    result = _first_row(
                        conn.execute(
                            f"INSERT INTO {qualified} ({columns}) SELECT {columns} "
                            f"FROM read_parquet({_literal(str(path))})"
                        )
                    )
                    inserted += int(result[0]) if result else 0
        return {"rows_inserted": inserted, "rows_deleted": existing}

    # -- Table revisions (TableRevisionStore) -----------------------------

    def get_catalog(self, override_ref: str | None = None) -> Any:
        """Return a catalogue that loads tables in the snapshot-table shape readers use."""
        check_ref(override_ref)
        from phlo_ducklake.revisions import DuckLakeRevisionCatalog

        return DuckLakeRevisionCatalog(self)

    def rollback_table(
        self,
        *,
        table_name: str,
        snapshot_id: int,
        ref: str,
        expected_metadata_location: str | None = None,
    ) -> dict[str, Any]:
        """Roll ``table_name`` back to ``snapshot_id`` once its revision is confirmed.

        The lakehouse has no branches, so a protected ``main`` cannot be rolled back here.
        """
        check_ref(ref)
        from phlo.capabilities.interfaces import StaleTableRevision

        self._refuse_protected()
        table = self.get_catalog(ref).load_table(table_name)
        if (
            expected_metadata_location is not None
            and table.metadata_location != expected_metadata_location
        ):
            raise StaleTableRevision("Table revision changed; refresh snapshot history.")
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(f"Snapshot {snapshot_id} is not in {table_name}'s history")
        return self.rollback_to_snapshot(table_name=table_name, snapshot_id=snapshot_id)

    # -- Maintenance -------------------------------------------------------

    def compact(self, *, table_name: str, override_ref: str | None = None) -> dict[str, Any]:
        """Flush inlined rows to Parquet and merge the table's small adjacent files."""
        check_ref(override_ref)
        return retry_transient(lambda: self._compact_once(self._name(table_name)))

    def _compact_once(self, name: TableName) -> dict[str, Any]:
        catalog = _literal(self.catalog_name)
        with self.connect() as conn:
            conn.execute(
                f"CALL ducklake_flush_inlined_data({catalog}, schema_name => "
                f"{_literal(name.namespace)}, table_name => {_literal(name.table)})"
            )
            merged = conn.execute(
                f"CALL ducklake_merge_adjacent_files({catalog}, {_literal(name.table)}, "
                f"schema => {_literal(name.namespace)})"
            ).fetchall()
        files_merged = sum(int(row[2]) for row in merged if len(row) > 2)
        return {"compaction": {"files_merged": files_merged, "files_written": len(merged)}}

    def join_small_files(self, *, table_name: str) -> None:
        """Join the table's small files (table size capability)."""
        self.compact(table_name=table_name)

    def lake_size(
        self, *, older_than_hours: int, table_names: Collection[str] | None = None
    ) -> LakeSize:
        """Say what the tables take up, from the sizes the catalogue keeps of every file.

        Data that only earlier snapshots use counts as old, and as freeable once
        a snapshot older than ``older_than_hours`` was the last to use it. Files
        that wait to be deleted have no size in the catalogue, so they are not counted.
        """
        from phlo_ducklake.sizes import lake_size

        wanted = None if table_names is None else {str(self._name(name)) for name in table_names}
        cutoff = datetime.now(UTC) - timedelta(hours=older_than_hours)
        with self.connect(read_only=True) as conn:
            return lake_size(
                conn, self.settings.metadata_database(), cutoff=cutoff, table_names=wanted
            )

    def vacuum(self, *, table_name: str, retain_hours: int = 168) -> dict[str, Any]:
        """Expire lakehouse snapshots older than ``retain_hours`` and delete their unreferenced files.

        DuckLake keeps one history for the whole lakehouse, so this applies to every table.
        """
        result = self._expire(retain_hours, dry_run=False)
        return {"files_removed": len(result["files"]), "removed_files": result["files"]}

    def _expire(self, older_than_hours: int, *, dry_run: bool) -> dict[str, Any]:
        cutoff = datetime.now(UTC) - timedelta(hours=older_than_hours)
        catalog = _literal(self.catalog_name)
        flag = "true" if dry_run else "false"
        with self.connect(read_only=dry_run) as conn:
            snapshots = conn.execute(
                f"CALL ducklake_expire_snapshots({catalog}, dry_run => {flag}, "
                f"older_than => {_literal(cutoff.isoformat())}::TIMESTAMPTZ)"
            ).fetchall()
            files: list[str] = []
            if not dry_run:
                files = self._delete_unused_files(conn)
        return {"snapshots": [row[0] for row in snapshots], "files": files}

    # -- Build history -----------------------------------------------------

    def build_snapshot_marker(self) -> dict[str, Any]:
        """Record a starting build and return its marker: a build id and the current snapshot.

        The build is registered in a ``phlo_build_runs`` table next to
        DuckLake's own tables in the catalogue database (not a lakehouse table, so
        no snapshot), which is how a squash sees builds that ran at the same time.
        """
        build_id = uuid.uuid4().hex
        # Not read-only: a build may be the first thing to open a new lakehouse.
        with self.connect() as conn:
            snapshot = self._current_snapshot(conn)
            runs = self._build_runs(conn)
            conn.execute(
                f"INSERT INTO {runs} (build_id, start_snapshot, started_at) VALUES (?, ?, ?)",
                [build_id, snapshot, time.time()],
            )
        return {"build_id": build_id, "snapshot": snapshot}

    def squash_build_snapshots(
        self, marker: Any, *, schemas: Collection[str], succeeded: bool = True
    ) -> dict[str, Any]:
        """Expire the snapshots a finished build left between its start and its final state.

        DuckLake history is lake-wide and every statement of a build commits,
        so a build of many models leaves as many half-built states. dbt's
        commits carry no label, so a snapshot counts as the build's when every
        change in it is in one of the build's ``schemas`` and it carries no
        commit message (phlo labels all of its own writes). The build's last
        such snapshot is its final state and stays, as does the state before
        it and anything another writer committed. Nothing is expired when the
        build failed, or when another build ran at any time during this one,
        since their unlabelled snapshots cannot be told apart. The files only
        expired snapshots referenced are deleted.
        """
        build_id, start = _build_marker(marker)
        wanted = {schema.lower() for schema in schemas}
        catalog = _literal(self.catalog_name)
        with self.connect() as conn:
            latest = self._current_snapshot(conn)
            runs = self._build_runs(conn)
            now = time.time()
            conn.execute(
                f"UPDATE {runs} SET end_snapshot = ?, finished_at = ? WHERE build_id = ?",
                [latest, now, build_id],
            )
            # A finished build is only needed while a build that overlapped it
            # is running or finished recently; one that never reported its end
            # stops counting after a day.
            cutoff = now - BUILD_RUN_KEEP_SECONDS
            conn.execute(
                f"DELETE FROM {runs} WHERE build_id IN (SELECT r.build_id FROM {runs} r "
                "WHERE (r.finished_at IS NULL AND r.started_at < ?) "
                "OR (r.finished_at < ? AND NOT EXISTS (SELECT 1 FROM "
                f"{runs} o WHERE o.build_id <> r.build_id "
                "AND (o.finished_at IS NULL OR o.finished_at >= ?) "
                "AND o.start_snapshot < r.end_snapshot "
                "AND (o.end_snapshot IS NULL OR o.end_snapshot > r.start_snapshot))))",
                [cutoff, cutoff, cutoff],
            )
            if not succeeded:
                return self._squash_result(0, 0, 0, skipped="build failed")
            others = _first_row(
                conn.execute(
                    f"SELECT count(*) FROM {runs} WHERE build_id <> ? AND start_snapshot < ? "
                    "AND (end_snapshot IS NULL OR end_snapshot > ?)",
                    [build_id, latest, start],
                )
            )
            if others and others[0]:
                return self._squash_result(0, 0, 0, skipped="another build ran at the same time")
            rows = conn.execute(
                f"SELECT snapshot_id, changes, author, commit_message, commit_extra_info "
                f"FROM {quote_identifier(self.catalog_name)}.snapshots() "
                "WHERE snapshot_id > ? AND snapshot_id <= ? ORDER BY snapshot_id",
                [start, latest],
            ).fetchall()
            owners = _change_owners(conn, self.settings.metadata_database())
            built = [
                int(snapshot_id)
                for snapshot_id, changes, author, message, extra in rows
                if not (author or message or extra)
                and (touched := _changed_schemas(changes or {}, owners)) is not None
                and touched <= wanted
            ]
            # The last of the build's snapshots is the state it left: keep it.
            expired = built[:-1]
            files: list[Any] = []
            if expired:
                versions = ", ".join(str(version) for version in expired)
                conn.execute(
                    f"CALL ducklake_expire_snapshots({catalog}, versions => [{versions}])"
                ).fetchall()
                files = self._delete_unused_files(conn)
        return self._squash_result(len(expired), len(rows) - len(expired), len(files))

    @staticmethod
    def _squash_result(expired: int, kept: int, files: int, skipped: str | None = None) -> dict:
        result: dict[str, Any] = {
            "snapshots_expired": expired,
            "snapshots_kept": kept,
            "files_removed": files,
        }
        if skipped:
            result["skipped"] = skipped
        logger.info("ducklake_build_snapshots_squashed", **result)
        return result

    def _current_snapshot(self, conn: Any) -> int:
        row = _first_row(
            conn.execute(f"SELECT id FROM {quote_identifier(self.catalog_name)}.current_snapshot()")
        )
        return int(row[0]) if row else 0

    def _build_runs(self, conn: Any) -> str:
        """Return the qualified build registry table, creating it once."""
        runs = f"{self.settings.metadata_database()}.{BUILD_RUNS_TABLE}"
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {runs} (build_id VARCHAR PRIMARY KEY, "
            "start_snapshot BIGINT NOT NULL, end_snapshot BIGINT, "
            "started_at DOUBLE NOT NULL, finished_at DOUBLE)"
        )
        return runs

    # -- Retention ---------------------------------------------------------

    def _older_than(self, conn: Any, name: TableName, column: str, cutoff: datetime) -> str:
        schema = self._table_schema(conn, name)
        if schema is None:
            raise LookupError(f"Table {name} does not exist")
        if column not in schema.names:
            raise PhloConfigError(message=f"Table {name} has no column {column!r}")
        column_type = schema.field(column).type
        if cutoff.tzinfo is None:
            raise ValueError("Retention cutoff must be timezone-aware")
        if pa.types.is_timestamp(column_type):
            literal = (
                f"{_literal(cutoff.isoformat())}::TIMESTAMPTZ"
                if column_type.tz
                else f"{_literal(cutoff.astimezone(UTC).replace(tzinfo=None).isoformat())}::TIMESTAMP"
            )
        elif pa.types.is_date(column_type):
            literal = f"{_literal(cutoff.astimezone(UTC).date().isoformat())}::DATE"
        elif pa.types.is_string(column_type) or pa.types.is_large_string(column_type):
            # ISO-8601 text sorts chronologically (for example _phlo_partition_date).
            literal = _literal(cutoff.astimezone(UTC).date().isoformat())
            _refuse_other_dates(conn, name.qualified(self.catalog_name), str(name), column)
        else:
            raise PhloConfigError(
                message=f"Retention needs a date or timestamp column; {name}.{column} is {column_type}"
            )
        return f"{quote_identifier(column)} < {literal}"

    def count_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> int:
        check_ref(override_ref)
        name = self._name(table_name)
        with self.connect(read_only=True) as conn:
            predicate = self._older_than(conn, name, column, cutoff)
            row = _first_row(
                conn.execute(
                    f"SELECT count(*) FROM {name.qualified(self.catalog_name)} WHERE {predicate}"
                )
            )
        return int(row[0]) if row else 0

    def delete_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> dict[str, int]:
        check_ref(override_ref)
        name = self._name(table_name)

        def delete() -> int:
            with self.connect() as conn:
                predicate = self._older_than(conn, name, column, cutoff)
                with _labelled_transaction(conn, self.catalog_name, name, "retention"):
                    row = _first_row(
                        conn.execute(
                            f"DELETE FROM {name.qualified(self.catalog_name)} WHERE {predicate}"
                        )
                    )
            return int(row[0]) if row else 0

        return {"rows_deleted": retry_transient(delete)}

    def _write_out_deletes(self, name: TableName) -> None:
        """Write the files that hold deleted rows again without them.

        A delete only marks the rows, and the file that the table still reads keeps them.
        Earlier snapshots, and private copies, go on reading the old files until they expire.
        """
        with self.connect() as conn:
            if self._table_schema(conn, name) is None:
                return
            conn.execute(
                f"CALL ducklake_rewrite_data_files({_literal(self.catalog_name)}, "
                f"{_literal(name.table)}, schema => {_literal(name.namespace)}, "
                "delete_threshold => 0)"
            ).fetchall()

    def expire_history(
        self,
        *,
        table_name: str,
        older_than_hours: int,
        dry_run: bool = True,
        override_ref: str | None = None,
    ) -> dict[str, Any]:
        """Expire lakehouse snapshots older than the window so deleted rows become unreadable."""
        check_ref(override_ref)
        if not dry_run:
            name = self._name(table_name)
            retry_transient(lambda: self._write_out_deletes(name))
        result = self._expire(older_than_hours, dry_run=dry_run)
        count = len(result["snapshots"])
        detail = (
            "DuckLake keeps one history for the whole lakehouse: snapshots older than the "
            "window are expired for every table."
        )
        if not count:
            return {"status": "noop", "snapshots_expired": 0, "detail": detail}
        return {
            "status": "planned" if dry_run else "succeeded",
            "snapshots_expired": count,
            "detail": detail,
        }


def _current_view(name: TableName) -> TableName:
    """The view with the rows of ``name`` that are not deleted."""
    return TableName(f"{name.namespace}{CURRENT_VIEW_SUFFIX}", name.table)


def _first_row(result: Any) -> tuple[Any, ...] | None:
    """Return a result's first row, reading the result to the end.

    DuckDB 2 keeps a partly read ``execute()`` result open and refuses other work on
    the connection until it is finished, so a one-row lookup must not stop at
    ``fetchone()``.
    """
    rows = result.fetchall()
    return rows[0] if rows else None


def _without_untyped_extras(incoming: pa.Table, target: pa.Schema) -> pa.Table:
    """Leave out new columns that are all null: they get their type with their first value."""
    untyped = [
        field.name
        for field in incoming.schema
        if field.name not in target.names and is_untyped(field.type)
    ]
    return incoming.drop_columns(untyped) if untyped else incoming


type _Columns = dict[int, tuple[str, str]]


def _numbered_columns(
    conn: Any, metadata: str, table_id: int, source: str, version: int | None
) -> _Columns:
    """The name and the type of each column of ``source``, by the number DuckLake gave it."""
    there = (
        "end_snapshot IS NULL"
        if version is None
        else f"begin_snapshot <= {version} AND (end_snapshot IS NULL OR end_snapshot > {version})"
    )
    kinds = {
        str(row[0]): str(row[1])
        for row in conn.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
    }
    return {
        int(column_id): (str(column), kinds[str(column)])
        for column_id, column in conn.execute(
            f"SELECT column_id, column_name FROM {metadata}.ducklake_column WHERE table_id = ? "
            f"AND parent_column IS NULL AND {there} ORDER BY column_order",
            [table_id],
        ).fetchall()
    }


def _pair_columns(
    then: _Columns, now: _Columns, *, same_table: bool, version: int
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Pair the columns of an old version with the table's own, and list those dropped since.

    A renamed column keeps its number. A table that was brought back has new numbers, and
    is matched by name.
    """
    today = dict(now)
    pairs: list[tuple[str, str]] = []
    dropped: list[int] = []
    for column_id, (column, kind) in then.items():
        if same_table and column_id in today:
            held, held_kind = today.pop(column_id)
            # A plain type can only have been widened. A nested one can have other fields now.
            if held_kind != kind and (kind.startswith(("STRUCT", "MAP")) or kind.endswith("]")):
                raise PhloConfigError(
                    message=f"Column {held!r} changed its type since snapshot {version}, "
                    "so the table cannot be rolled back to it"
                )
            pairs.append((column, held))
        else:
            dropped.append(column_id)
    by_name = {held.lower(): (held, held_kind) for held, held_kind in today.values()}
    again: list[tuple[str, str]] = []
    for column_id in dropped:
        column, kind = then[column_id]
        found = by_name.pop(column.lower(), None)
        if found is not None and found[1] != kind:
            raise PhloConfigError(
                message=f"Column {column!r} was {kind} at snapshot {version} and is {found[1]} "
                "now, so the table cannot be rolled back to it",
                suggestions=[f"Rename or drop the column {found[0]!r}, then roll back"],
            )
        if found is None:
            taken = next((pair for pair in pairs if pair[1].lower() == column.lower()), None)
            if taken is not None:
                raise PhloConfigError(
                    message=f"Column {column!r} was dropped since snapshot {version}, and "
                    f"{taken[0]!r} has its name now, so the table cannot be rolled back to it",
                    suggestions=[f"Give the column {taken[1]!r} another name, then roll back"],
                )
            again.append((column, kind))
        pairs.append((column, found[0] if found else column))
    return pairs, again


def _refuse_other_dates(conn: Any, qualified: str, name: str, column: str) -> None:
    """Refuse text that does not start with a date such as 2026-12-01, which sorts by age."""
    ident = quote_identifier(column)
    row = _first_row(
        conn.execute(
            f"SELECT count(*) FROM {qualified} WHERE {ident} IS NOT NULL "
            f"AND NOT regexp_matches({ident}, '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}')"
        )
    )
    if row and row[0]:
        raise PhloConfigError(
            message=f"{name}.{column} has {row[0]} value(s) that do not start with a date such as "
            "2026-12-01, so phlo cannot tell which rows are old. Nothing was deleted.",
            suggestions=["Age rows by a date or timestamp column, or write the text as 2026-12-01"],
        )


def _literal(value: str) -> str:
    from phlo_ducklake.connection import quote_literal

    return quote_literal(value)


def _sql_type(conn: Any, field: pa.Field) -> str:
    from phlo_ducklake.schema import duckdb_column_types

    return duckdb_column_types(pa.schema([field]))[0]


def _require_key(unique_key: str | None, target: pa.Schema) -> str:
    if not unique_key or unique_key not in target.names:
        raise PhloConfigError(message=f"Merge key {unique_key!r} is not a column of the table")
    return unique_key


def _deduplicate(
    table: pa.Table,
    key: str,
    method: str | None,
    order_by: str | None,
    extension_directory: str,
) -> pa.Table:
    """Keep one row per key: the first or last in ``order_by`` (or file) order.

    Without an explicit method, duplicate keys in one batch are an error, so a
    merge never picks a winner silently.
    """
    if key not in table.column_names:
        raise PhloConfigError(message=f"Merge key {key!r} is not in the staged data")
    if method not in (None, "first", "last"):
        raise PhloConfigError(message=f"Unknown deduplication_method {method!r}")
    if order_by is not None and order_by not in table.column_names:
        raise PhloConfigError(message=f"deduplication_order_by column {order_by!r} is not staged")
    if nulls := table.column(key).null_count:
        raise PhloConfigError(
            message=f"Merge key {key!r} is null in {nulls} staged row(s), so they cannot be "
            "matched with rows of the table",
            suggestions=["Fill in the key, leave those rows out, or load with append"],
        )
    conn = new_connection(extension_directory)
    try:
        conn.register("staged", table)
        row = _first_row(
            conn.execute(f"SELECT count(*) - count(DISTINCT {quote_identifier(key)}) FROM staged")
        )
        dupes = row[0] if row else 0
        if not dupes:
            return table
        if method is None:
            raise PhloConfigError(
                message=f"Staged batch has {dupes} duplicate value(s) of merge key {key!r}",
                suggestions=["Set deduplication=True with deduplication_method first or last"],
            )
        order = quote_identifier(order_by) if order_by else "phlo_row_number"
        direction = "ASC" if method == "first" else "DESC"
        return arrow_table(
            conn,
            f"SELECT * EXCLUDE (phlo_row_number) FROM ("
            f"SELECT *, row_number() OVER () AS phlo_row_number FROM staged) "
            f"QUALIFY row_number() OVER (PARTITION BY {quote_identifier(key)} "
            f"ORDER BY {order} {direction}, phlo_row_number {direction}) = 1 "
            f"ORDER BY phlo_row_number",
        )
    finally:
        conn.close()


def _partition_sql(
    partition_spec: Sequence[tuple[str, str] | str] | None, *, check: bool = True
) -> list[str]:
    if not partition_spec:
        return []
    parts: list[str] = []
    for entry in partition_spec:
        column, transform = (entry, "identity") if isinstance(entry, str) else entry
        if check and transform not in PARTITION_TRANSFORMS:
            raise PhloConfigError(
                message=f"DuckLake cannot partition by {transform!r}",
                suggestions=[f"Use one of: {', '.join(sorted(PARTITION_TRANSFORMS))}"],
            )
        ident = quote_identifier(column)
        parts.append(ident if transform == "identity" else f"{transform}({ident})")
    return parts


EXPORT_BATCH_ROWS = 1_000_000


def _batches(reader: Any) -> Any:
    while True:
        try:
            yield reader.read_next_batch()
        except StopIteration:
            return


def _table_partition_spec(
    conn: Any, settings: DuckLakeSettings, name: TableName
) -> list[tuple[str, str]]:
    metadata = settings.metadata_database()
    return [
        (str(column), str(transform))
        for column, transform in conn.execute(
            f"SELECT c.column_name, p.transform FROM {metadata}.ducklake_partition_column p "
            f"JOIN {metadata}.ducklake_partition_info i USING (partition_id, table_id) "
            f"JOIN {metadata}.ducklake_column c ON c.table_id = p.table_id "
            "AND c.column_id = p.column_id AND c.end_snapshot IS NULL "
            f"JOIN {metadata}.ducklake_table t ON t.table_id = p.table_id "
            f"JOIN {metadata}.ducklake_schema s ON s.schema_id = t.schema_id "
            "WHERE i.end_snapshot IS NULL AND t.end_snapshot IS NULL AND s.end_snapshot IS NULL "
            "AND s.schema_name = ? AND t.table_name = ? ORDER BY p.partition_key_index",
            [name.namespace, name.table],
        ).fetchall()
    ]


def _snapshot_ids(
    conn: Any,
    settings: DuckLakeSettings,
    name: TableName,
    *,
    limit: int | None = None,
    names: Sequence[NamedRange] | None = None,
) -> list[int]:
    """Return the snapshots that changed the table, newest first.

    Read from the catalogue's own table: ``snapshots()`` unpacks the changes of
    every snapshot the lakehouse has, for whichever table. ``names`` is what ``names_of``
    says, when the caller has asked that already.
    """
    metadata = settings.metadata_database()
    if names is None:
        names = names_of(conn, metadata, name)
    if not names:
        return []
    ids = sorted({named.table_id for named in names})
    # A snapshot that ends one name without beginning the next is the one that dropped it.
    begins = {named.begin for named in names}
    drops = {named.end for named in names if named.end is not None} - begins
    # ``changes_made`` lists changes as ``inserted_into_table:12,created_table:"raw"."events"``.
    changed = rf"(^|,)[a-z_]+:({'|'.join(map(str, ids))})(,|$)"
    rows = conn.execute(
        f"SELECT snapshot_id FROM {metadata}.ducklake_snapshot_changes "
        "WHERE (regexp_matches(changes_made, ?) OR list_contains(?::BIGINT[], snapshot_id)) "
        "AND NOT list_contains(?::BIGINT[], snapshot_id) ORDER BY snapshot_id DESC LIMIT ?",
        [changed, sorted(begins), sorted(drops), limit],
    ).fetchall()
    return [int(row[0]) for row in rows]


def _table_snapshots(
    conn: Any,
    settings: DuckLakeSettings,
    name: TableName,
    *,
    limit: int | None = None,
    names: Sequence[NamedRange] | None = None,
) -> list[dict[str, Any]]:
    """Describe the snapshots that changed the table, newest first."""
    wanted = _snapshot_ids(conn, settings, name, limit=limit, names=names)
    snapshots: list[dict[str, Any]] = []
    for snapshot_id, timestamp, changes, extra in conn.execute(
        f"SELECT snapshot_id, snapshot_time, changes, commit_extra_info "
        f"FROM {quote_identifier(settings.ducklake_catalog_name)}.snapshots() "
        "WHERE list_contains(?::BIGINT[], snapshot_id) ORDER BY snapshot_id DESC",
        [wanted],
    ).fetchall():
        snapshot = {
            "snapshot_id": int(snapshot_id),
            "timestamp": timestamp.isoformat() if timestamp else None,
            "operation": ",".join(sorted((changes or {}).keys())),
            "changes": dict(changes or {}),
        }
        snapshot.update(_commit_labels(extra))
        snapshots.append(snapshot)
    return snapshots


def _latest_table_snapshot(conn: Any, settings: DuckLakeSettings, name: TableName) -> int | None:
    newest = _snapshot_ids(conn, settings, name, limit=1)
    return newest[0] if newest else None


def _label_commit(conn: Any, catalog: str, name: TableName, operation: str) -> None:
    """Label the open transaction's snapshot with the asset run it belongs to.

    The logical partition a backfill or replay loads is then readable next to
    the snapshot (``commit_extra_info``), and the lakehouse's ``snapshot_for_date``
    macro finds the snapshot for a partition date.
    """
    from phlo.capabilities.write_scope import current_table_write_scope

    scope = current_table_write_scope()
    info: dict[str, Any] = {"table": str(name), "operation": operation}
    if scope is not None:
        info.update(scope.as_dict())
    message = " ".join(
        part
        for part in (info.get("asset_key"), operation, str(name), info.get("partition_key"))
        if part
    )
    conn.execute(
        f"CALL {quote_identifier(catalog)}.set_commit_message('phlo', ?, extra_info => ?)",
        [message, json.dumps(info, sort_keys=True)],
    )


def _record_commit(
    conn: Any,
    settings: DuckLakeSettings,
    name: TableName,
    operation: str,
    *,
    added: int,
    removed: int,
) -> None:
    """Record the write this connection just committed in the run it belongs to.

    Small writes are kept inside DuckLake's catalogue instead of in a file;
    those have no size to report. Nothing here may fail a committed write.
    """
    if not telemetry.enabled():
        return
    attributes: dict[str, Any] = {
        "table": str(name),
        "operation": operation,
        "rows_added": added,
        "rows_removed": removed,
    }
    try:
        catalog = quote_identifier(settings.ducklake_catalog_name)
        metadata = settings.metadata_database()
        snapshot = int(
            conn.execute(f"SELECT id FROM {catalog}.last_committed_snapshot()").fetchall()[0][0]
        )
        attributes["snapshot_id_after"] = str(snapshot)
        written, total = conn.execute(
            "SELECT sum(f.file_size_bytes) FILTER (WHERE f.begin_snapshot = ?), "
            f"sum(f.file_size_bytes) FROM {metadata}.ducklake_data_file f "
            f"JOIN {metadata}.ducklake_table t USING (table_id) "
            f"JOIN {metadata}.ducklake_schema s USING (schema_id) "
            "WHERE s.schema_name = ? AND t.table_name = ? "
            "AND t.end_snapshot IS NULL AND s.end_snapshot IS NULL "
            "AND f.begin_snapshot <= ? AND (f.end_snapshot IS NULL OR f.end_snapshot > ?)",
            [snapshot, name.namespace, name.table, snapshot, snapshot],
        ).fetchall()[0]
        if written is not None:
            attributes["bytes_written"] = int(written)
        if total is not None:
            attributes["table_bytes"] = int(total)
    except (duckdb.Error, IndexError, TypeError, ValueError):
        logger.debug("ducklake_commit_size_unavailable", table_name=str(name), exc_info=True)
    telemetry.emit(
        "table.commit",
        category="storage",
        attributes=attributes,
        correlation={"table": str(name)},
        producer="ducklake",
    )


BUILD_RUNS_TABLE = "phlo_build_runs"
# A build that never finished (its process died) stops blocking squashes after this.
BUILD_RUN_KEEP_SECONDS = 24 * 3600


def _build_marker(marker: Any) -> tuple[str, int]:
    """Return the build id and start snapshot of a marker from build_snapshot_marker."""
    if not isinstance(marker, Mapping) or "build_id" not in marker or "snapshot" not in marker:
        raise PhloConfigError(message=f"Not a DuckLake build marker: {marker!r}")
    return str(marker["build_id"]), int(marker["snapshot"])


@contextmanager
def _labelled_transaction(
    conn: Any, catalog: str, name: TableName, operation: str
) -> Generator[None, None, None]:
    """Run the block in one transaction committed with phlo's label, or roll it back."""
    conn.execute("BEGIN")
    try:
        yield
        _ensure_snapshot_macro(conn, catalog)
        _label_commit(conn, catalog, name, operation)
        conn.execute("COMMIT")
    except BaseException:
        _rollback(conn)
        raise


def _rollback(conn: Any) -> None:
    """Roll back after a failure without hiding it.

    A failed COMMIT (a DuckLake commit conflict, for example) has already ended
    the transaction, and a second ROLLBACK error would replace the real cause.
    """
    try:
        conn.execute("ROLLBACK")
    except Exception as exc:  # reason: the original error is re-raised by the caller
        logger.debug("ducklake_rollback_skipped", error=str(exc))


SNAPSHOT_MACRO = "snapshot_for_date"


def _ensure_snapshot_macro(conn: Any, catalog: str) -> None:
    """Create the lakehouse's ``main.snapshot_for_date(d[, table_name])`` macro once.

    It returns the newest snapshot a phlo write made for a partition on or
    before ``d`` (optionally to one table), so time travel follows the logical
    date of data loaded in date order, a backfill included, rather than the
    wall-clock time of its commits:
    ``SET VARIABLE s = lake.main.snapshot_for_date('2026-01-31');`` then
    ``SELECT * FROM lake.raw.events AT (VERSION => getvariable('s'))``.
    """
    lake = quote_identifier(catalog)
    conn.execute(
        f"CREATE MACRO IF NOT EXISTS {lake}.main.{SNAPSHOT_MACRO}(d, table_name := NULL) AS ("
        f"SELECT max(snapshot_id) FROM {lake}.snapshots() WHERE author = 'phlo' "
        "AND json_extract_string(commit_extra_info, '$.partition_key') <= CAST(d AS VARCHAR) "
        "AND (table_name IS NULL "
        "OR json_extract_string(commit_extra_info, '$.table') = table_name))"
    )


def _commit_labels(extra: Any) -> dict[str, Any]:
    """Return the asset, partition and run a phlo-labelled snapshot belongs to."""
    if not extra:
        return {}
    try:
        info = json.loads(extra)
    except (TypeError, ValueError):
        return {}
    if not isinstance(info, dict):
        return {}
    return {key: info[key] for key in ("asset_key", "partition_key", "run_id") if info.get(key)}


# Change kinds whose values are view or macro ids; other id-valued kinds name tables.
_VIEW_CHANGES = ("views_",)
_MACRO_CHANGES = ("macros_",)


def _change_owners(conn: Any, metadata: str) -> dict[str, dict[str, str]]:
    """Map table, view, macro and schema ids to the schema name that holds them."""
    schemas = {
        str(schema_id): str(schema_name)
        for schema_id, schema_name in conn.execute(
            f"SELECT schema_id, schema_name FROM {metadata}.ducklake_schema"
        ).fetchall()
    }

    def owners(table: str, id_column: str) -> dict[str, str]:
        try:
            rows = conn.execute(f"SELECT {id_column}, schema_id FROM {metadata}.{table}").fetchall()
        except duckdb.Error:
            return {}
        return {str(item): schemas.get(str(schema), "") for item, schema in rows}

    return {
        "schema": schemas,
        "table": owners("ducklake_table", "table_id"),
        "view": owners("ducklake_view", "view_id"),
        "macro": owners("ducklake_macro", "macro_id"),
    }


def _changed_schemas(changes: dict[str, Any], owners: dict[str, dict[str, str]]) -> set[str] | None:
    """Return the schemas a snapshot's changes touched, or None when one cannot be told."""
    touched: set[str] = set()
    for kind, values in changes.items():
        for value in values or []:
            text = str(value)
            if kind.startswith("schemas_"):
                schema = owners["schema"].get(text, text) if text.isdigit() else text
            elif not text.isdigit():
                # Created objects are named schema.name.
                schema = _unquote(text.split(".", 1)[0]) if "." in text else ""
            elif kind.startswith(_VIEW_CHANGES):
                schema = owners["view"].get(text, "")
            elif any(marker in kind for marker in _MACRO_CHANGES):
                schema = owners["macro"].get(text, "")
            else:
                schema = owners["table"].get(text, "")
            if not schema:
                return None
            touched.add(schema.lower())
    return touched


def _unquote(identifier: str) -> str:
    if len(identifier) >= 2 and identifier[0] == identifier[-1] == '"':
        return identifier[1:-1].replace('""', '"')
    return identifier
