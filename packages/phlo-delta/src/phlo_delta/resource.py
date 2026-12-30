"""Delta Lake resource wrapper for phlo table store interface.

This module provides the DeltaResource class that wraps Delta Lake table
operations and integrates with the phlo resource provider system. It handles
table lifecycle operations, data ingestion, and maintenance operations.

Example:
    from phlo_delta.resource import DeltaResource

    resource = DeltaResource()
    table = resource.get_table("raw.events")
    resource.append_parquet("raw.events", "/data/events.parquet")

Table-store adapter boundary: implements the TableStoreSupport contract from
phlo.capabilities.interfaces; no repository module imports it directly.
"""

from __future__ import annotations

import hashlib
import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from phlo.capabilities.interfaces import (
    TableColumn,
    TableDetails,
    TableExport,
    TableStateObservation,
    TableStoreSupport,
)
from phlo.config.env import resolve_project_root
from phlo.exceptions import PhloConfigError
from phlo.helpers.io import announce_file_table
from phlo.logging import get_logger
from phlo.plugins.stack_hosts import outside_address

from phlo_delta import retention as delta_retention
from phlo_delta import transfer
from phlo_delta.settings import get_settings
from phlo_delta.tables import (
    append_to_table,
    delete_rows_from_table,
    ensure_table,
    list_table_versions,
    merge_to_table,
    overwrite_table,
    remove_orphan_files,
    rollback_table_to_version,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from pathlib import Path

    import pyarrow as pa
    from pandera.pandas import DataFrameModel

logger = get_logger(__name__)


def _load_delta_table() -> type[Any]:
    """Load the optional DeltaTable runtime lazily to avoid an import-time
    dependency on deltalake.
    """
    return cast(Any, importlib.import_module("deltalake")).DeltaTable


def _resolve_delta_ref(override_ref: str | None) -> None:
    """Validate the override ref for Delta operations: accept ``None``/``main``
    for table-store interface compatibility and reject branch-like overrides,
    since Delta tables in phlo are not branch-aware.

    Raises PhloConfigError when an unsupported override_ref is provided.

    Example:
        _resolve_delta_ref(None)  # OK
        _resolve_delta_ref("main")  # OK
        _resolve_delta_ref("dev")  # Raises PhloConfigError

    """
    if override_ref in (None, "", "main"):
        return
    raise PhloConfigError(
        message=f"Delta table_store does not support refs; got override_ref={override_ref!r}",
        suggestions=[
            "Use the default main ref when writing to Delta tables",
            "Use resource.support.supports_refs to branch behaviour before calling table-store operations",
            "Use phlo-iceberg if you need Nessie branch-aware table writes",
        ],
    )


def _partition_columns_from_spec(
    partition_spec: Sequence[tuple[str, str] | str] | None,
) -> list[str] | None:
    """Convert shared partition_spec tuples into Delta partition columns;
    returns None when there is no partitioning.

    Delta Lake only supports identity partitioning here, so transforms such as
    ``day`` or ``bucket`` must be rejected explicitly. Raises PhloConfigError
    on invalid spec format or unsupported transforms.

    Example:
        cols = _partition_columns_from_spec([("date", "identity")])
        # Returns: ["date"]

    """
    if not partition_spec:
        return None

    partition_columns: list[str] = []
    for entry in partition_spec:
        if isinstance(entry, str):
            partition_columns.append(entry)
            continue

        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            raise PhloConfigError(
                message="Delta partition_spec entries must be column names or (column, transform) pairs",
                suggestions=[
                    "Use partition_spec=[('column', 'identity')] for Delta tables",
                    "Or omit partition_spec entirely for unpartitioned Delta tables",
                ],
            )

        source_name, transform_name = entry
        if not isinstance(source_name, str) or not isinstance(transform_name, str):
            raise PhloConfigError(
                message="Delta partition_spec entries must contain string column and transform names",
                suggestions=[
                    "Use partition_spec=[('column', 'identity')] for Delta tables",
                ],
            )
        if transform_name != "identity":
            raise PhloConfigError(
                message=f"Delta table_store only supports identity partition transforms, got {transform_name!r}",
                suggestions=[
                    "Use partition_spec=[('column', 'identity')] with Delta",
                    "Use phlo-iceberg for transform-based partitioning like day/month/bucket",
                ],
            )
        partition_columns.append(source_name)

    return partition_columns


# Table locations this process has already made queryable through the query engine.
_ANNOUNCED: set[str] = set()


@dataclass
class DeltaResource:
    """Resource wrapper implementing the phlo table-store protocol for Delta Lake.

    Example:
        resource = DeltaResource()
        table = resource.ensure_table("raw.events", schema)
        stats = resource.append_parquet("raw.events", "/data/file.parquet")

    """

    @property
    def support(self) -> TableStoreSupport:
        """Return Delta table-store support metadata."""
        return TableStoreSupport(
            supports_refs=False,
            partition_transforms=frozenset({"identity"}),
            supports_snapshots=True,
            supports_compaction=True,
            supports_vacuum=True,
        )

    def table_root(self) -> str:
        """Return the folder that holds the schemas (``TableFolderStore``)."""
        return get_settings().delta_warehouse_path

    def table_uri(self, table_name: str) -> str:
        """Construct the full S3 URI for a fully qualified table name.

        Example:
            uri = resource.table_uri("raw.events")
            # Returns: "s3://lake/warehouse/delta/raw/events"

        """
        from phlo_delta.tables import _resolve_table_uri

        return _resolve_table_uri(table_name)

    def get_table(self, table_name: str) -> Any:
        """Return a configured DeltaTable handle for a fully qualified table name.

        Example:
            table = resource.get_table("raw.events")
            version = table.version()

        """
        from deltalake import DeltaTable

        from phlo_delta.tables import _resolve_table_uri

        table_uri = _resolve_table_uri(table_name)
        opts = get_settings().get_storage_options()
        return DeltaTable(table_uri, storage_options=opts)

    def observe_table_state(
        self, *, table_name: str, override_ref: str | None = None
    ) -> TableStateObservation:
        """Report whether the table exists, its version and a schema hash.

        Raises any storage error other than a missing table, so an unreachable
        bucket is never mistaken for one.
        """
        from deltalake.exceptions import TableNotFoundError

        _resolve_delta_ref(override_ref)
        try:
            table = self.get_table(table_name)
        except TableNotFoundError:
            return TableStateObservation(state="absent")
        return TableStateObservation(
            state="present",
            revision=str(table.version()),
            schema_hash=hashlib.sha256(table.schema().to_json().encode()).hexdigest(),
            metadata={"table_store": "delta"},
        )

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        """Return every table in the warehouse folder as ``namespace.table``.

        Delta has no catalogue: a table is a folder with a ``_delta_log``.
        """
        import pyarrow.fs as pafs
        from deltalake.exceptions import TableNotFoundError
        from deltalake.fs import DeltaStorageHandler

        _resolve_delta_ref(override_ref)
        settings = get_settings()
        try:
            handler = DeltaStorageHandler(
                settings.delta_warehouse_path, settings.get_storage_options()
            )
        except TableNotFoundError:
            return []  # A local warehouse folder that no load has made yet.
        warehouse = pafs.PyFileSystem(handler)

        def folders(path: str) -> list[str]:
            entries = warehouse.get_file_info(pafs.FileSelector(path, allow_not_found=True))
            return [entry.path for entry in entries if entry.type == pafs.FileType.Directory]

        return sorted(
            table.replace("/", ".")
            for namespace in folders("")
            for table in folders(namespace)
            if f"{table}/_delta_log" in folders(table)
        )

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        """Say what a table is made of (``TableInventory``)."""
        _resolve_delta_ref(override_ref)
        table = self.get_table(table_name)
        metadata = table.metadata()
        return TableDetails(
            columns=tuple(
                TableColumn(
                    field.name, getattr(field.type, "type", str(field.type)), not field.nullable
                )
                for field in table.schema().fields
            ),
            location=self.table_uri(table_name),
            snapshot_id=table.version(),
            partitioning=tuple((column, "identity") for column in metadata.partition_columns),
            properties=dict(metadata.configuration),
        )

    def schema_from_validation_schema(
        self, validation_schema: type[DataFrameModel] | type[Any]
    ) -> pa.Schema:
        """Convert a Pandera DataFrameModel into a PyArrow schema suitable for
        Delta Lake table creation.

        Example:
            from my_schemas import EventSchema
            schema = resource.schema_from_validation_schema(EventSchema)

        """
        from phlo_delta.schema_conversion import pandera_to_delta

        return pandera_to_delta(validation_schema)

    def schema_from_arrow(self, arrow_schema: Any) -> pa.Schema:
        """Delta tables are created from the Arrow schema itself."""
        return arrow_schema

    def ensure_table(
        self,
        table_name: str,
        schema: pa.Schema,
        partition_spec: Sequence[tuple[str, str] | str] | None = None,
        override_ref: str | None = None,
    ) -> Any:
        """Create the table if missing and return its DeltaTable handle.

        Raises PhloConfigError when an unsupported override_ref is provided.

        Example:
            table = resource.ensure_table(
                "raw.events",
                schema,
                partition_spec=[("date", "identity")]
            )

        """
        _resolve_delta_ref(override_ref)
        table = ensure_table(
            table_name=table_name,
            schema=schema,
            partition_columns=_partition_columns_from_spec(partition_spec),
        )
        self._announce(table_name)
        return table

    def _announce(self, table_name: str) -> None:
        """Make the table queryable through the project's query engine, once per process.

        Delta has no catalogue service, so an engine only sees a table it has
        been told about. Which engine that is, and how it registers the
        table, is the engine's business.
        """
        location = self.table_uri(table_name)
        if location in _ANNOUNCED:
            return
        if announce_file_table(table_format="delta", table_name=table_name, location=location):
            logger.info("delta_table_registered_with_query_engine", table_name=table_name)
            # Only a table the engine took is done; a project whose engine is
            # not there yet is asked again on the next write.
            _ANNOUNCED.add(location)

    def append_parquet(
        self,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Append parquet data from data_path into the table and return write
        statistics (rows_inserted, rows_deleted).

        Raises PhloConfigError when an unsupported override_ref is provided;
        append failures propagate after logging.

        Example:
            result = resource.append_parquet("raw.events", "/data/events.parquet")
            print(f"Inserted {result['rows_inserted']} rows")

        """
        _resolve_delta_ref(override_ref)
        logger.debug(
            "delta_resource_append_requested",
            table_name=table_name,
            source=data_path,
        )
        try:
            result = append_to_table(table_name=table_name, data_path=str(data_path))
        except Exception as exc:
            logger.error(
                "delta_resource_append_failed",
                table_name=table_name,
                source=data_path,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            raise
        self._announce(table_name)
        logger.debug(
            "delta_resource_append_completed",
            table_name=table_name,
            source=data_path,
            rows_inserted=result.get("rows_inserted", 0),
            rows_deleted=result.get("rows_deleted", 0),
        )
        return result

    def merge_parquet(
        self,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        override_ref: str | None = None,
        *,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
    ) -> dict[str, int]:
        """Upsert parquet data into the table keyed by unique_key and return
        write statistics (rows_inserted, rows_updated, rows_deleted).

        Batch-local duplicate keys are deduplicated deterministically before
        the merge executes (``deduplication_method``/``deduplication_order_by``).

        Raises PhloConfigError when an unsupported override_ref is provided;
        merge failures propagate after logging.

        Example:
            result = resource.merge_parquet(
                "raw.events", "/data/events.parquet", unique_key="event_id"
            )

        """
        _resolve_delta_ref(override_ref)
        logger.debug(
            "delta_resource_merge_requested",
            table_name=table_name,
            source=data_path,
            unique_key=unique_key,
        )
        try:
            result = merge_to_table(
                table_name=table_name,
                data_path=data_path,
                unique_key=unique_key,
                deduplication_method=deduplication_method,
                deduplication_order_by=deduplication_order_by,
            )
        except Exception as exc:
            logger.error(
                "delta_resource_merge_failed",
                table_name=table_name,
                source=data_path,
                unique_key=unique_key,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            raise
        self._announce(table_name)
        logger.debug(
            "delta_resource_merge_completed",
            table_name=table_name,
            source=data_path,
            unique_key=unique_key,
            rows_inserted=result.get("rows_inserted", 0),
            rows_deleted=result.get("rows_deleted", 0),
        )
        return result

    def overwrite_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Replace all table data with parquet from data_path and return write
        statistics.

        Raises PhloConfigError when an unsupported override_ref is provided;
        overwrite failures propagate after logging.

        Example:
            result = resource.overwrite_parquet(
                table_name="raw.events",
                data_path="/data/events.parquet"
            )

        """
        _resolve_delta_ref(override_ref)
        logger.debug(
            "delta_resource_overwrite_requested",
            table_name=table_name,
            source=data_path,
        )
        try:
            result = overwrite_table(table_name=table_name, data_path=str(data_path))
        except Exception as exc:
            logger.error(
                "delta_resource_overwrite_failed",
                table_name=table_name,
                source=data_path,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            raise
        self._announce(table_name)
        logger.debug(
            "delta_resource_overwrite_completed",
            table_name=table_name,
            source=data_path,
            rows_inserted=result.get("rows_inserted", 0),
            rows_deleted=result.get("rows_deleted", 0),
        )
        return result

    def delete_rows(
        self,
        *,
        table_name: str,
        predicate: str,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Delete rows matching a SQL predicate; rows_deleted is -1 because
        predicate deletes do not return a count.

        Raises PhloConfigError when an unsupported override_ref is provided;
        delete failures propagate after logging.

        Example:
            result = resource.delete_rows(
                table_name="raw.events",
                predicate="created_at < '2024-01-01'"
            )

        """
        _resolve_delta_ref(override_ref)
        logger.debug(
            "delta_resource_delete_rows_requested",
            table_name=table_name,
            predicate=predicate,
        )
        try:
            result = delete_rows_from_table(table_name=table_name, predicate=predicate)
        except Exception as exc:
            logger.error(
                "delta_resource_delete_rows_failed",
                table_name=table_name,
                predicate=predicate,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            raise
        logger.info(
            "delta_resource_delete_rows_completed",
            table_name=table_name,
            predicate=predicate,
        )
        return result

    def compact(self, *, table_name: str, override_ref: str | None = None) -> dict[str, object]:
        """Coalesce small files into larger ones via Delta OPTIMIZE.

        Example:
            result = resource.compact(table_name="raw.events")
            print(f"Compaction metrics: {result['compaction']}")

        """
        from phlo_delta.tables import _resolve_table_uri

        _resolve_delta_ref(override_ref)
        table_uri = _resolve_table_uri(table_name)
        opts = get_settings().get_storage_options()
        delta_table_cls = _load_delta_table()

        logger.debug("delta_resource_compact_requested", table_name=table_name)
        dt = delta_table_cls(table_uri, storage_options=opts)
        result = dt.optimize.compact()
        logger.info("delta_resource_compact_completed", table_name=table_name)
        return {"compaction": result}

    def list_snapshots(self, *, table_name: str, limit: int = 10) -> list[dict]:
        """Return version-history metadata dicts (version, timestamp, operation,
        parameters), most recent first.

        Example:
            versions = resource.list_snapshots(table_name="raw.events", limit=5)
            for v in versions:
                print(f"Version {v['version']}: {v['operation']}")

        """
        return list_table_versions(table_name=table_name, limit=limit)

    def rollback_to_snapshot(self, *, table_name: str, snapshot_id: int | str) -> dict:
        """Restore a table to a historical version via time travel, returning
        ``{"rolled_back_to": <version>}``; rollback failures propagate after
        logging.

        Example:
            result = resource.rollback_to_snapshot(
                table_name="raw.events",
                snapshot_id=42
            )
            print(f"Rolled back to version {result['rolled_back_to']}")

        """
        logger.debug(
            "delta_resource_rollback_requested",
            table_name=table_name,
            version=snapshot_id,
        )
        try:
            result = rollback_table_to_version(table_name=table_name, version=int(snapshot_id))
        except Exception as exc:
            logger.error(
                "delta_resource_rollback_failed",
                table_name=table_name,
                version=snapshot_id,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            raise
        logger.info(
            "delta_resource_rollback_completed",
            table_name=table_name,
            version=snapshot_id,
        )
        return result

    def vacuum(self, *, table_name: str, retain_hours: int = 168) -> dict:
        """Delete data files no longer needed past retain_hours (default 7 days),
        returning files_removed count and removed_files list; vacuum failures
        propagate after logging.

        Example:
            result = resource.vacuum(table_name="raw.events", retain_hours=72)
            print(f"Removed {result['files_removed']} files")

        """
        logger.debug(
            "delta_resource_vacuum_requested",
            table_name=table_name,
            retain_hours=retain_hours,
        )
        result = remove_orphan_files(table_name=table_name, retain_hours=retain_hours)
        logger.info(
            "delta_resource_vacuum_completed",
            table_name=table_name,
            files_removed=result["files_removed"],
        )
        return result

    # -- Copying between stores (TableTransferStore) and out of backups ------

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        """Return the table's exact row count."""
        _resolve_delta_ref(override_ref)
        return int(self.get_table(table_name).count())

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        """Write the rows of the table's latest version as Parquet files."""
        _resolve_delta_ref(override_ref)
        return transfer.export_table(self.get_table(table_name), table_name, directory)

    def import_table(
        self, *, export: TableExport, replace: bool = False, override_ref: str | None = None
    ) -> dict[str, int]:
        """Make the table what the export holds, its columns included, as one new version.

        The rows that it replaces stay in the table's history. Delta partitions by whole
        columns only, so an export partitioned by, say, the day of a time is refused.
        """
        _resolve_delta_ref(override_ref)
        name = export.table_name
        state = self.observe_table_state(table_name=name)
        rows = self.count_rows(table_name=name) if state.state == "present" else 0
        if rows and not replace:
            raise PhloConfigError(
                message=f"Table {name} already has {rows} rows",
                suggestions=["Pass --replace to replace them"],
            )
        transfer.write_export(
            self.table_uri(name),
            export,
            _partition_columns_from_spec(export.partition_spec),
            get_settings().get_storage_options(),
        )
        self._announce(name)
        return {"rows_inserted": export.rows, "rows_deleted": rows}

    def outside_backup(self) -> str | None:
        """The warehouse, when it is not in the project's own object store or files.

        Delta has no catalogue: whoever reads another bucket sees the tables of now.
        """
        settings = get_settings()
        path = str(settings.delta_warehouse_path)
        if "://" in path:
            inside = path.startswith(("s3://", "s3a://")) and not outside_address(
                settings.delta_s3_endpoint
            )
        else:
            root = resolve_project_root(None)
            inside = root / ".phlo" in (root / path).parents
        return None if inside else path

    # -- Retention (RetentionTableStore) ------------------------------------

    def count_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> int:
        """Return how many rows have ``column`` before the timezone-aware ``cutoff``."""
        _resolve_delta_ref(override_ref)
        return delta_retention.count_rows_older_than(
            table_name=table_name, column=column, cutoff=cutoff
        )

    def delete_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> dict[str, int]:
        """Delete rows with ``column`` before ``cutoff``; return ``rows_deleted``."""
        _resolve_delta_ref(override_ref)
        logger.debug("delta_resource_retention_delete_requested", table_name=table_name)
        result = delta_retention.delete_rows_older_than(
            table_name=table_name, column=column, cutoff=cutoff
        )
        logger.info(
            "delta_resource_retention_delete_completed",
            table_name=table_name,
            rows_deleted=result["rows_deleted"],
        )
        return result

    def expire_history(
        self,
        *,
        table_name: str,
        older_than_hours: int,
        dry_run: bool = True,
        override_ref: str | None = None,
    ) -> dict[str, Any]:
        """Vacuum files only versions older than the window reference, so deleted rows go."""
        _resolve_delta_ref(override_ref)
        return delta_retention.expire_history(
            table_name=table_name, older_than_hours=older_than_hours, dry_run=dry_run
        )
