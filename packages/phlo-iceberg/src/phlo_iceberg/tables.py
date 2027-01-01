"""Iceberg table management utilities for creating, modifying, and querying tables.

This module provides high-level operations for Iceberg table management including
creating tables, appending/merging data, snapshot management, and cleanup operations.

All table names must be fully qualified as ``namespace.table``.

Example:
    Basic table operations::

        from phlo_iceberg.tables import ensure_table, append_to_table, merge_to_table
        from pyiceberg.schema import Schema
        from pyiceberg.types import NestedField, StringType, LongType

        # Create or get existing table
        schema = Schema(
            NestedField(1, "id", LongType(), required=True),
            NestedField(2, "name", StringType(), required=False),
        )
        table = ensure_table("raw.users", schema=schema)

        # Append data
        result = append_to_table("raw.users", data_path="/data/users.parquet")
        print(f"Inserted {result['rows_inserted']} rows")

        # Merge (upsert) data by unique key
        result = merge_to_table(
            "raw.users",
            data_path="/data/updates.parquet",
            unique_key="id"
        )
        print(f"Updated {result['rows_deleted']} rows, inserted {result['rows_inserted']} rows")

Ported from ``phlo`` core as a capability plugin.

"""

from __future__ import annotations

import contextlib
import random
import time
import warnings
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import phlo.telemetry as phlo_observe
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from phlo.capabilities import SAFE_MIN_RETENTION_HOURS, resolve_capability
from phlo.capabilities import StaleTableRevision as CoreStaleTableRevision
from phlo.exceptions import PhloConfigError
from phlo.helpers import deduplicate_arrow_by_unique_key
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import get_operational_settings
from pydantic import PrivateAttr
from pyiceberg.exceptions import CommitFailedException, TableAlreadyExistsError
from pyiceberg.expressions import (
    AlwaysTrue,
    And,
    BooleanExpression,
    BoundSetPredicate,
    GreaterThanOrEqual,
    In,
    LessThanOrEqual,
    Reference,
)
from pyiceberg.io.pyarrow import schema_to_pyarrow
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table import Table
from pyiceberg.transforms import (
    DayTransform,
    HourTransform,
    IdentityTransform,
    MonthTransform,
    Transform,
    YearTransform,
)

from phlo_iceberg import concurrency as iceberg_concurrency
from phlo_iceberg import telemetry as iceberg_telemetry
from phlo_iceberg.catalog import create_namespace, get_catalog
from phlo_iceberg.schema_alignment import (
    SchemaPolicy,
    _align_arrow_table_to_target_schema,
    prepare_arrow_write,
    validate_declared_schema,
    validate_schema_policy,
    without_commit_retries,
)
from phlo_iceberg.storage import list_storage_files, storage_path_key

# Several tables may commit at once in one process (threaded steps).
iceberg_concurrency.install()

logger = get_logger(__name__)


def _require_direct_write(ref: str) -> None:
    """Keep protected main changes on branches until a governed merge."""
    if ref == "main" and get_operational_settings().protect_main:
        raise PermissionError(
            "Direct writes to main are protected; write to a branch and use a signed merge."
        )


def _current_snapshot_id(table) -> str | None:
    """Return the table's current snapshot id; None on read failure or none."""
    try:
        snapshot = table.current_snapshot()
        return str(snapshot.snapshot_id) if snapshot is not None else None
    except Exception:  # reason: snapshot introspection must not break writes
        return None


def _catalog_system_for_ref() -> str:
    """Return the catalogue system that owns refs written by this process.

    The SDK's ``iceberg_commit`` pins branch entities to the ``nessie``
    namespace; under a snapshot-promotion catalogue (e.g. polaris) every ref —
    the staging namespace or ``main`` — is owned by that provider, so the
    entity must name the resolved catalogue instead. ``nessie`` remains the
    default when no catalogue capability is installed.
    """
    try:
        resolution = resolve_capability("catalog")
        name = str(getattr(resolution, "name", "") or "")
        if name:
            return name
    except Exception:  # reason: entity naming must never break writes
        logger.debug("iceberg_catalog_system_fallback", exc_info=True)
    return "nessie"


@contextmanager
def _iceberg_commit_scope(
    table_name: str, ref: str, operation: str, **kwargs: Any
) -> Generator[Any, None, None]:
    """Open an ``iceberg.commit`` observation scoped to the ambient run.

    ``snapshot_id_before`` is captured by the caller; ``snapshot_id_after`` is
    filled in by ``_finish_iceberg_commit`` once the commit lands.
    """
    with iceberg_telemetry.iceberg_commit(
        table=table_name,
        branch=ref,
        operation=operation,
        **kwargs,
    ) as commit_op:
        phlo_observe.bind_run_entity(commit_op)
        branch_entity = phlo_observe.branch_entity_id(ref, system=_catalog_system_for_ref())
        if branch_entity:
            with contextlib.suppress(Exception):
                commit_op.set_entity("branch", branch_entity)
        yield commit_op


def _snapshot_sizes(table) -> dict[str, int]:
    """The bytes the current snapshot added and the table's size, when it says."""
    try:
        summary = table.current_snapshot().summary
        sizes = {
            "bytes_written": summary.get("added-files-size"),
            "table_bytes": summary.get("total-files-size"),
        }
        return {name: int(size) for name, size in sizes.items() if isinstance(size, str)}
    except (AttributeError, TypeError, ValueError):
        return {}


def _finish_iceberg_commit(scope, table) -> None:
    """Record the post-commit snapshot and its size on the builder; best-effort."""
    snapshot_after = _current_snapshot_id(table)
    if snapshot_after is None:
        return
    try:
        scope.set(snapshot_id_after=snapshot_after, **_snapshot_sizes(table))
        scope.set_correlation(snapshot_id=snapshot_after)
    except Exception:
        pass


class _MergeKeyPredicate(In):
    """Reuse typed merge keys when PyIceberg binds the filter for each file.

    This operation-local predicate and its bound literal sets are never mutated.
    """

    _binding: tuple[Schema, bool, BoundSetPredicate] | None = PrivateAttr(default=None)

    def bind(self, schema: Schema, case_sensitive: bool = True) -> BoundSetPredicate:
        """Bind once per schema and case mode, retaining no process-wide cache."""
        binding = self._binding
        if binding is not None and binding[0] == schema and binding[1] == case_sensitive:
            return binding[2]
        bound = super().bind(schema, case_sensitive)
        self._binding = (schema, case_sensitive, bound)
        return bound


def merge_key_columns(unique_key: str | Sequence[str]) -> tuple[str, ...]:
    """The columns that together identify a row for a merge."""
    return (unique_key,) if isinstance(unique_key, str) else tuple(unique_key)


def _require_merge_keys(rows: pa.Table, columns: tuple[str, ...], *, table_name: str) -> None:
    """Refuse rows without a usable key: a merge can't tell which rows they replace."""
    for name in columns:
        column = rows.column(name)
        if isinstance(column.type, pa.BaseExtensionType):
            # Arrow has no comparison for these, so the old rows can't be found.
            raise ValueError(
                f"Merge key '{name}' for {table_name} has type {column.type}, "
                "which can't be compared; load it as text"
            )
        missing = column.null_count
        if pa.types.is_floating(column.type):
            # Counts null and NaN alike: neither equals anything, itself included.
            compute = cast(Any, pc)
            missing = compute.sum(compute.is_null(column, nan_is_null=True)).as_py() or 0
        if missing:
            raise ValueError(
                f"Merge key '{name}' is null in {missing} of {len(rows)} rows for {table_name}; "
                "every row needs a key, so filter these rows out or choose another key"
            )


def _key_values(rows: pa.Table, columns: tuple[str, ...]) -> list[tuple[Any, ...]]:
    """The merge key of every row."""
    return list(zip(*(rows.column(name).to_pylist() for name in columns), strict=True))


def _merge_key_filter(columns: tuple[str, ...], keys: set[tuple[Any, ...]]) -> BooleanExpression:
    """A predicate matching every one of ``keys``, as one set of values per column.

    With several columns it also matches other combinations of the same values;
    ``_rows_beside_keys`` finds those. One exact predicate per key would be
    slow for a large batch, and overflows Arrow's stack for a larger one.
    """
    filters = [
        _MergeKeyPredicate(term=Reference(name), values={key[index] for key in keys})
        for index, name in enumerate(columns)
    ]
    return filters[0] if len(filters) == 1 else And(*filters)


def _rows_beside_keys(
    table: Table,
    row_filter: BooleanExpression,
    columns: tuple[str, ...],
    keys: set[tuple[Any, ...]],
    *,
    snapshot_id: int | None = None,
) -> pa.Table:
    """The table's rows that ``row_filter`` matches although their key is not in ``keys``."""
    matched = table.scan(row_filter=row_filter, snapshot_id=snapshot_id).to_arrow()
    others = [key not in keys for key in _key_values(matched, columns)]
    return matched.filter(pa.array(others, pa.bool_()))


def _may_hold_keys(table: Table, unique_key: str | Sequence[str], rows: pa.Table) -> bool:
    """Whether any data file of ``table`` may hold a key of ``rows``.

    A merge deletes the incoming keys before it appends them. Building that
    delete costs a Python object per key (seconds for a large batch) and
    reads every manifest, which is wasted when no file can match, as on a
    table's first load or a batch of new keys: the files' column bounds say
    so without the per-key predicate. Any doubt (no bounds, nulls) means yes.
    """
    try:
        if table.current_snapshot() is None:
            return False
        within: BooleanExpression = AlwaysTrue()
        for name in merge_key_columns(unique_key):
            column = rows.column(name)
            if column.null_count:
                return True
            bounds = cast(Any, pc).min_max(column)
            low, high = bounds["min"].as_py(), bounds["max"].as_py()
            if low is None or high is None:
                return True
            within = And(
                within,
                GreaterThanOrEqual(term=Reference(name), value=low),
                LessThanOrEqual(term=Reference(name), value=high),
            )
        return any(True for _ in table.scan(row_filter=within).plan_files())
    except Exception:  # reason: an unprovable miss takes the full delete
        return True


def _snapshot_stamp() -> dict[str, Any]:
    """Write arguments naming the run and step doing this write, if any."""
    stamp = phlo_observe.work_stamp()
    if not stamp:
        return {}
    return {"snapshot_properties": {f"phlo.{key}": value for key, value in stamp.items()}}


# How often a write that lost the race to commit is rebuilt before it fails.
# Parallel partitions of one backfill all commit to the same table.
_MAX_WRITE_ATTEMPTS = 10


def _wait_for_the_other_writer(attempt: int) -> None:
    """Wait a random moment, so writers that collided once don't collide again in step."""
    time.sleep(random.uniform(0, min(2.0, 0.1 * 2**attempt)))


def _write_arrow_table(
    table: Table,
    arrow_table: pa.Table,
    *,
    table_name: str,
    schema_policy: SchemaPolicy,
    operation: Literal["append", "merge", "overwrite"],
    unique_key: str | Sequence[str] = (),
) -> int:
    """Publish staged schema and data together; reconcile competing additions."""
    # Conflicts fail the commit and phlo rebuilds the complete write itself.
    transaction, aligned, additions = prepare_arrow_write(
        without_commit_retries(table),
        arrow_table,
        table_name=table_name,
        schema_policy=schema_policy,
    )
    key_columns = merge_key_columns(unique_key)
    keys: set[tuple[Any, ...]] = set()
    if operation == "merge":
        # Alignment fixes key types before conversion; additive schema retries
        # cannot change an existing key field's type.
        keys = set(_key_values(aligned, key_columns))
    # The snapshot says which run and step wrote it, so the table's own
    # history answers "what produced this" without a lookup elsewhere.
    stamp = _snapshot_stamp()
    for attempt in range(_MAX_WRITE_ATTEMPTS):
        rows_deleted = 0
        try:
            with transaction as writer:
                if operation == "overwrite":
                    with warnings.catch_warnings():
                        # A new or empty table has nothing to replace.
                        warnings.filterwarnings(
                            "ignore",
                            message=r"^Delete operation did not match any records$",
                            category=UserWarning,
                        )
                        writer.overwrite(aligned, **stamp)
                else:
                    rows = aligned
                    if keys and _may_hold_keys(table, key_columns, aligned):
                        delete_filter = _merge_key_filter(key_columns, keys)
                        if len(key_columns) > 1:
                            kept = _rows_beside_keys(table, delete_filter, key_columns, keys)
                            kept = _align_arrow_table_to_target_schema(
                                kept, aligned.schema, table_name=table_name
                            )
                            rows = pa.concat_tables([kept, aligned])
                        # Each delete can scan and rewrite matching files. One
                        # predicate avoids repeating that work for every key batch.
                        with warnings.catch_warnings():
                            warnings.filterwarnings(
                                "ignore",
                                message=r"^Delete operation did not match any records$",
                                category=UserWarning,
                            )
                            writer.delete(delete_filter, **stamp)
                        rows_deleted = len(keys)
                    writer.append(rows, **stamp)
            return rows_deleted
        except CommitFailedException as exc:
            # Another writer committed first and nothing of this write landed.
            # An append adds rows and a merge replaces the rows of its own
            # keys, so either gives the same result rebuilt on the new
            # revision. An overwrite would discard what the other writer just
            # published, so only an additive schema race repeats that.
            last = _MAX_WRITE_ATTEMPTS if operation != "overwrite" else 3 if additions else 1
            if attempt + 1 >= last:
                raise
            logger.info(
                "iceberg_table_write_conflict_retried",
                table_name=table_name,
                operation=operation,
                attempt=attempt + 1,
            )
            _wait_for_the_other_writer(attempt)
            table.refresh()
            refreshed = schema_to_pyarrow(table.schema())
            for field in additions:
                if field.name in refreshed.names:
                    existing = refreshed.field(field.name)
                    if existing.type != field.type or existing.nullable != field.nullable:
                        raise ValueError(
                            f"Conflicting concurrent definition for {table_name}.{field.name}"
                        ) from exc
            # What is still to add decides whether a next conflict may repeat an
            # overwrite: once the other writer added the columns, it may not.
            transaction, aligned, additions = prepare_arrow_write(
                without_commit_retries(table),
                arrow_table,
                table_name=table_name,
                schema_policy=schema_policy,
            )
    raise AssertionError("Unreachable write retry state")


def _iceberg_schema(schema: Schema | pa.Schema) -> Schema:
    """Return ``schema`` as an Iceberg schema, assigning field ids to an Arrow one.

    Writers that only know their data (a Kafka batch, for one) describe the
    table with the Arrow schema of the rows they hold.
    """
    if not isinstance(schema, pa.Schema):
        return schema
    from pyiceberg.catalog import Catalog
    from pyiceberg.schema import assign_fresh_schema_ids

    return assign_fresh_schema_ids(Catalog._convert_schema_if_needed(schema))


_PARTITION_TRANSFORMS: dict[str, Transform[Any, Any]] = {
    "identity": IdentityTransform(),
    "day": DayTransform(),
    "hour": HourTransform(),
    "month": MonthTransform(),
    "year": YearTransform(),
}


def _partition_spec(schema: Schema, requested: list[tuple[str, str]]) -> PartitionSpec:
    """Build the partition spec for ``(column, transform)`` pairs."""
    fields_by_name = {field.name: field for field in schema.fields}
    taken = set(fields_by_name)
    partition_fields = []
    # Partition field IDs form their own ID space, separate from schema
    # column IDs; start them high to keep the two visually distinct.
    for field_id, (source_name, transform_name) in enumerate(requested, start=1000):
        source_field = fields_by_name.get(source_name)
        if source_field is None:
            raise ValueError(f"Partition source field not found: {source_name}")
        transform = _PARTITION_TRANSFORMS.get(transform_name)
        if transform is None:
            raise ValueError(f"Unknown transform: {transform_name}")
        # Iceberg refuses a partition field named like a column.
        name = f"{source_name}_{transform_name}"
        while name in taken:
            name += "_partition"
        taken.add(name)
        partition_fields.append(
            PartitionField(
                source_id=source_field.field_id, field_id=field_id, transform=transform, name=name
            )
        )
    return PartitionSpec(*partition_fields)


def _warn_of_other_partitioning(
    table: Table, requested: list[tuple[str, str]] | None, *, table_name: str
) -> None:
    """Say when a table keeps a partitioning other than the one now asked for."""
    if requested is None:
        return
    schema = table.schema()
    current = [
        (schema.find_column_name(field.source_id) or "", str(field.transform))
        for field in table.spec().fields
    ]
    wanted = [(source, transform) for source, transform in requested]
    if current != wanted:
        logger.warning(
            "iceberg_partition_spec_unchanged",
            table_name=table_name,
            current=current,
            requested=wanted,
            hint="An existing table keeps its partitioning; recreate it to change that",
        )


def ensure_table(
    table_name: str,
    schema: Schema | pa.Schema,
    partition_spec: list[tuple[str, str]] | None = None,
    ref: str = "main",
    *,
    schema_policy: SchemaPolicy = "strict",
) -> Table:
    """Ensure an Iceberg table exists, creating it if necessary.

    Creates the namespace automatically when missing. Raises ValueError on an
    invalid table name or malformed partition spec. If another writer creates
    the table first, its existing handle is returned instead of failing.

    Example:
        Create a partitioned table::

            from pyiceberg.schema import Schema
            from pyiceberg.types import NestedField, LongType, StringType, TimestamptzType

            schema = Schema(
                NestedField(1, "id", LongType(), required=True),
                NestedField(2, "event_time", TimestamptzType(), required=True),
                NestedField(3, "name", StringType(), required=False),
            )

            table = ensure_table(
                "raw.events",
                schema=schema,
                partition_spec=[("event_time", "day")],
                ref="main"
            )
    """
    validate_schema_policy(schema_policy)
    _require_direct_write(ref)
    schema = _iceberg_schema(schema)
    catalog = get_catalog(ref=ref)

    parts = table_name.split(".")
    if len(parts) != 2:
        raise ValueError(f"Table name must be namespace.table, got: {table_name}")

    namespace, _ = parts

    create_namespace(namespace, ref=ref)

    # Load first so the common path skips creation. A failed load falls through
    # to create_table, and a concurrent creator is resolved by catching
    # TableAlreadyExistsError below and reloading the winner's table.
    try:
        existing = catalog.load_table(table_name)
    except Exception:
        existing = None
    if existing is not None:
        validate_declared_schema(
            existing, schema_to_pyarrow(schema), table_name=table_name, schema_policy=schema_policy
        )
        _warn_of_other_partitioning(existing, partition_spec, table_name=table_name)
        return existing

    spec = _partition_spec(schema, partition_spec or [])

    try:
        return catalog.create_table(
            identifier=table_name,
            schema=schema,
            partition_spec=spec,
        )
    except TableAlreadyExistsError:
        logger.debug("iceberg_table_exists_during_create", table_name=table_name, ref=ref)
        existing = catalog.load_table(table_name)
        validate_declared_schema(
            existing, schema_to_pyarrow(schema), table_name=table_name, schema_policy=schema_policy
        )
        _warn_of_other_partitioning(existing, partition_spec, table_name=table_name)
        return existing


def append_to_table(
    table_name: str,
    data_path: str | Path,
    ref: str = "main",
    *,
    schema_policy: SchemaPolicy = "strict",
) -> dict[str, int]:
    """Append Parquet data to an Iceberg table.

    Reads from a Parquet file or directory and aligns the data schema to the
    target table, backfilling missing nullable columns with nulls. Raises
    ValueError when required columns are missing. Returns ``rows_inserted``
    statistics; ``rows_deleted`` is always 0.

    Example:
        Append single Parquet file::

            result = append_to_table(
                table_name="raw.events",
                data_path="/data/events_2024-01-01.parquet"
            )
            print(f"Appended {result['rows_inserted']} rows")

        Append directory of Parquet files::

            result = append_to_table(
                table_name="raw.events",
                data_path="/data/daily_batches/",
                ref="main"
            )
    """
    _require_direct_write(ref)
    source_path = str(data_path)
    source_row_count = 0
    rows_inserted = 0

    logger.debug(
        "iceberg_table_append_started",
        table_name=table_name,
        ref=ref,
        source=source_path,
        source_row_count=source_row_count,
    )

    try:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)

        data_path = Path(data_path) if isinstance(data_path, str) else data_path

        if data_path.is_dir():
            arrow_table = pq.ParquetDataset(str(data_path)).read()
        else:
            arrow_table = pq.read_table(str(data_path))

        source_row_count = len(arrow_table)

        with _iceberg_commit_scope(
            table_name,
            ref,
            "append",
            snapshot_id_before=_current_snapshot_id(table),
            rows_added=len(arrow_table),
        ) as commit_op:
            _write_arrow_table(
                table,
                arrow_table,
                table_name=table_name,
                schema_policy=schema_policy,
                operation="append",
            )
            _finish_iceberg_commit(commit_op, table)
        rows_inserted = len(arrow_table)
        result = {"rows_inserted": rows_inserted, "rows_deleted": 0}
    except Exception as exc:
        logger.error(
            "iceberg_table_append_failed",
            table_name=table_name,
            ref=ref,
            source=source_path,
            source_row_count=source_row_count,
            rows_inserted=rows_inserted,
            rows_deleted=0,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise

    logger.debug(
        "iceberg_table_append_succeeded",
        table_name=table_name,
        ref=ref,
        source=source_path,
        source_row_count=source_row_count,
        rows_inserted=result["rows_inserted"],
        rows_deleted=result["rows_deleted"],
    )

    return result


def merge_to_table(
    table_name: str,
    data_path: str | Path,
    unique_key: str | Sequence[str],
    ref: str = "main",
    *,
    schema_policy: SchemaPolicy = "strict",
    deduplication: bool = True,
    deduplication_method: str | None = None,
    deduplication_order_by: str | None = None,
) -> dict[str, int]:
    """Merge (upsert) Parquet data into an Iceberg table with deduplication.

    Validate and align the batch, then stage all matching-key deletes and the
    append in one transaction. Readers see one atomic catalogue publication,
    which may contain multiple snapshots. Precommit failures retain the old
    rows; commit conflicts propagate so callers can retry the complete merge.
    Duplicate keys within the staged batch are first deduplicated
    deterministically (controlled by the ``deduplication*`` arguments);
    duplicates that cannot be resolved fail loudly instead of leaking into
    the destination. Raises ValueError when a unique-key column is absent
    from the source data, or holds a null or NaN.

    Delete failures propagate (they no longer pass silently), preventing
    the duplicate-row divergence reported in #777.

    Args:
        table_name: Fully qualified table name in ``namespace.table`` format.
        data_path: Path to Parquet file or directory containing data files.
        unique_key: Column that identifies matching rows for deletion, or the
            columns that do so together.
        ref: Nessie branch/tag reference (default: ``main``).
        deduplication: Whether to deduplicate rows sharing a unique key within
            the staged batch before appending (default: True).
        deduplication_method: ``"last"`` (default) or ``"first"``. ``"last"``
            keeps the row with the greatest ``deduplication_order_by`` value per
            key; Parquet row order is never used as a tiebreaker.
        deduplication_order_by: Explicit ordering (version/timestamp) column
            required by ``method="last"`` when duplicates are present.

    Example:
        Upsert user data by ID::

            result = merge_to_table(
                table_name="raw.users",
                data_path="/data/user_updates.parquet",
                unique_key="user_id"
            )
            print(f"Deleted ~{result['rows_deleted']} existing rows")
            print(f"Inserted {result['rows_inserted']} new rows")

    Note:
        ``rows_deleted`` is an approximation: Iceberg's delete does not
        return the actual number of rows removed, only the number of unique
        keys processed.
    """
    _require_direct_write(ref)
    source_path = str(data_path)
    source_row_count = 0
    rows_deleted = 0
    rows_inserted = 0

    logger.debug(
        "iceberg_table_merge_started",
        table_name=table_name,
        ref=ref,
        source=source_path,
        source_row_count=source_row_count,
        unique_key=unique_key,
    )

    try:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)

        data_path = Path(data_path) if isinstance(data_path, str) else data_path

        if data_path.is_dir():
            arrow_table = pq.ParquetDataset(str(data_path)).read()
        else:
            arrow_table = pq.read_table(str(data_path))

        source_row_count = len(arrow_table)

        key_columns = merge_key_columns(unique_key)
        for column in key_columns:
            if column not in arrow_table.schema.names:
                raise ValueError(
                    f"Unique key '{column}' not found in data. "
                    f"Available columns: {arrow_table.schema.names}"
                )
        _require_merge_keys(arrow_table, key_columns, table_name=table_name)

        # Validate the entire incoming batch, including rows deduplication might discard.
        prepare_arrow_write(table, arrow_table, table_name=table_name, schema_policy=schema_policy)
        effective_method = deduplication_method or "last"

        if deduplication:
            arrow_table, duplicates_removed = deduplicate_arrow_by_unique_key(
                arrow_table,
                unique_key,
                method=effective_method,
                order_by=deduplication_order_by,
            )
            if duplicates_removed:
                logger.info(
                    "iceberg_merge_batch_deduplicated",
                    table_name=table_name,
                    unique_key=unique_key,
                    method=effective_method,
                    order_by=deduplication_order_by,
                    duplicates_removed=duplicates_removed,
                )
        else:
            distinct_count = len(set(_key_values(arrow_table, key_columns)))
            if distinct_count < len(arrow_table):
                logger.warning(
                    "source_duplicates_detected_after_deduplication",
                    duplicates_count=len(arrow_table) - distinct_count,
                    unique_key=unique_key,
                    table_name=table_name,
                )

        with _iceberg_commit_scope(
            table_name,
            ref,
            "merge",
            snapshot_id_before=_current_snapshot_id(table),
            rows_added=len(arrow_table),
        ) as commit_op:
            rows_deleted = _write_arrow_table(
                table,
                arrow_table,
                table_name=table_name,
                schema_policy=schema_policy,
                operation="merge",
                unique_key=unique_key,
            )
            _finish_iceberg_commit(commit_op, table)
            with contextlib.suppress(Exception):
                commit_op.set(rows_removed=rows_deleted)
        rows_inserted = len(arrow_table)

    except Exception as exc:
        logger.error(
            "iceberg_table_merge_failed",
            table_name=table_name,
            ref=ref,
            source=source_path,
            source_row_count=source_row_count,
            unique_key=unique_key,
            rows_deleted=rows_deleted,
            rows_inserted=rows_inserted,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise

    result = {"rows_deleted": rows_deleted, "rows_inserted": rows_inserted}
    logger.debug(
        "iceberg_table_merge_succeeded",
        table_name=table_name,
        ref=ref,
        source=source_path,
        source_row_count=source_row_count,
        unique_key=unique_key,
        rows_deleted=result["rows_deleted"],
        rows_inserted=result["rows_inserted"],
    )

    return result


def _typed_rows(rows: list[dict[str, Any]], target: pa.Schema) -> pa.Table:
    """Build a table of ``rows``, with whole numbers in the width that ``target`` has."""
    columns = {}
    # A row may lack a field that another one has.
    for name in dict.fromkeys(name for row in rows for name in row):
        values = [row.get(name) for row in rows]
        column = pa.array(values)
        if name in target.names and pa.types.is_integer(column.type):
            wanted = target.field(name).type
            if pa.types.is_integer(wanted):
                column = pa.array(values, wanted)  # Refuses a value outside the range.
        columns[name] = column
    return pa.table(columns)


def merge_rows_into_branch(
    table: Table,
    rows: list[dict[str, Any]],
    *,
    branch: str,
    unique_key: Sequence[str],
    table_name: str,
) -> None:
    """Replace the rows with the same key on one snapshot branch of ``table``, and add the others.

    ``rows`` holds each key once. Without a ``unique_key`` every row is added.
    Main keeps its rows: only the branch moves, in one commit.
    """
    try:
        typed = _typed_rows(rows, schema_to_pyarrow(table.schema()))
    except (pa.ArrowInvalid, pa.ArrowTypeError) as exc:
        raise ValueError(f"Rows for {table_name} do not fit its columns: {exc}") from exc
    columns = tuple(unique_key)
    transaction, aligned, _ = prepare_arrow_write(
        without_commit_retries(table), typed, table_name=table_name, schema_policy="strict"
    )
    stamp = _snapshot_stamp()
    with transaction as writer:
        if columns:
            _require_merge_keys(aligned, columns, table_name=table_name)
            keys = set(_key_values(aligned, columns))
            replaced = _merge_key_filter(columns, keys)
            if len(columns) > 1:
                kept = _rows_beside_keys(
                    table, replaced, columns, keys, snapshot_id=table.refs()[branch].snapshot_id
                )
                kept = _align_arrow_table_to_target_schema(
                    kept, aligned.schema, table_name=table_name
                )
                aligned = pa.concat_tables([kept, aligned])
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message=r"^Delete operation did not match any records$",
                    category=UserWarning,
                )
                writer.delete(replaced, branch=branch, **stamp)
        writer.append(aligned, branch=branch, **stamp)


def overwrite_table(
    table_name: str,
    data_path: str | Path,
    ref: str = "main",
    *,
    schema_policy: SchemaPolicy = "strict",
) -> dict[str, int]:
    """Overwrite an Iceberg table with Parquet data.

    Replaces all existing data in a new snapshot; previous data remains
    accessible via snapshot history until snapshots are expired. Raises
    ValueError when required columns are missing from the source data.

    Example:
        Full table replacement::

            result = overwrite_table(
                table_name="raw.daily_summary",
                data_path="/data/regenerated_summary.parquet"
            )
            print(f"Table now contains {result['rows_inserted']} rows")

    See Also:
        :func:`merge_to_table`: For partial updates without full replacement.
    """
    _require_direct_write(ref)
    source_path = str(data_path)
    source_row_count = 0
    rows_inserted = 0

    logger.debug(
        "iceberg_table_overwrite_started",
        table_name=table_name,
        ref=ref,
        source=source_path,
    )

    try:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)

        data_path = Path(data_path) if isinstance(data_path, str) else data_path

        if data_path.is_dir():
            arrow_table = pq.ParquetDataset(str(data_path)).read()
        else:
            arrow_table = pq.read_table(str(data_path))

        source_row_count = len(arrow_table)

        with _iceberg_commit_scope(
            table_name,
            ref,
            "overwrite",
            snapshot_id_before=_current_snapshot_id(table),
            rows_added=len(arrow_table),
        ) as commit_op:
            _write_arrow_table(
                table,
                arrow_table,
                table_name=table_name,
                schema_policy=schema_policy,
                operation="overwrite",
            )
            _finish_iceberg_commit(commit_op, table)
        rows_inserted = len(arrow_table)
        result = {"rows_inserted": rows_inserted, "rows_deleted": 0}
    except Exception as exc:
        logger.error(
            "iceberg_table_overwrite_failed",
            table_name=table_name,
            ref=ref,
            source=source_path,
            source_row_count=source_row_count,
            rows_inserted=rows_inserted,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise

    logger.debug(
        "iceberg_table_overwrite_succeeded",
        table_name=table_name,
        ref=ref,
        source=source_path,
        source_row_count=source_row_count,
        rows_inserted=result["rows_inserted"],
        rows_deleted=result["rows_deleted"],
    )

    return result


def delete_rows_from_table(
    table_name: str,
    predicate: str,
    ref: str = "main",
) -> dict[str, int]:
    """Delete rows matching a predicate expression from an Iceberg table.

    ``predicate`` must be a valid Iceberg SQL expression string. PyIceberg does
    not report deleted row counts, so ``rows_deleted`` is always -1.

    Example:
        Delete old records::

            result = delete_rows_from_table(
                table_name="raw.events",
                predicate="event_time < '2024-01-01T00:00:00Z'"
            )

        Delete by status::

            delete_rows_from_table(
                table_name="raw.users",
                predicate="account_status = 'deleted'"
            )
    """
    _require_direct_write(ref)
    logger.debug(
        "iceberg_table_delete_started",
        table_name=table_name,
        ref=ref,
        predicate=predicate,
    )

    try:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)
        table.delete(delete_filter=predicate)
    except Exception as exc:
        logger.error(
            "iceberg_table_delete_failed",
            table_name=table_name,
            ref=ref,
            predicate=predicate,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise

    result = {"rows_deleted": -1}
    logger.info(
        "iceberg_table_delete_succeeded",
        table_name=table_name,
        ref=ref,
        predicate=predicate,
    )

    return result


def list_table_snapshots(
    table_name: str,
    limit: int = 10,
    ref: str = "main",
) -> list[dict]:
    """List recent snapshots of an Iceberg table, most recent first.

    Each entry carries ``snapshot_id``, ``timestamp_ms``, ``operation``, and
    ``summary``.
    """
    catalog = get_catalog(ref=ref)
    table = catalog.load_table(table_name)

    from phlo_iceberg.table_history import table_snapshots

    results: list[dict] = []
    for snap in table_snapshots(table, table_name=table_name, ref=ref, limit=limit):
        results.append(
            {
                "snapshot_id": snap.snapshot_id,
                "timestamp_ms": snap.timestamp_ms,
                "operation": snap.summary.operation.value if snap.summary else None,
                "summary": dict(snap.summary.additional_properties) if snap.summary else {},
            }
        )

    return results


class StaleTableRevision(CoreStaleTableRevision):
    """The table changed since the caller confirmed its revision."""


def rollback_table_to_snapshot(
    table_name: str,
    snapshot_id: int,
    ref: str = "main",
    *,
    expected_metadata_location: str | None = None,
) -> dict:
    """Roll back an Iceberg table to a previous snapshot.

    Returns a dict with the ``rolled_back_to`` snapshot ID.
    """
    from phlo_iceberg.table_history import version_catalog

    _require_direct_write(ref)
    logger.debug(
        "iceberg_table_rollback_started",
        table_name=table_name,
        ref=ref,
        snapshot_id=snapshot_id,
    )

    try:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)
        if (
            expected_metadata_location is not None
            and table.metadata_location != expected_metadata_location
        ):
            raise StaleTableRevision("Table revision changed; refresh snapshot history.")
        versions = version_catalog(table)
        if versions is None or table.snapshot_by_id(snapshot_id) is not None:
            table.manage_snapshots().rollback_to_snapshot(snapshot_id).commit()
        else:
            _restore_old_version(versions, table, table_name, snapshot_id, ref)
    except Exception as exc:
        logger.error(
            "iceberg_table_rollback_failed",
            table_name=table_name,
            ref=ref,
            snapshot_id=snapshot_id,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise

    logger.info(
        "iceberg_table_rollback_succeeded",
        table_name=table_name,
        ref=ref,
        snapshot_id=snapshot_id,
    )

    return {"rolled_back_to": snapshot_id}


def _restore_old_version(
    versions: Any, table: Table, table_name: str, snapshot_id: int, ref: str
) -> None:
    """Have the catalogue list an earlier version again, once its files prove to be there."""
    from phlo_iceberg.old_versions import whole_version

    then = next(
        (v for v in versions.table_versions(table_name, ref=ref) if v.snapshot_id == snapshot_id),
        None,
    )
    if then is None:
        raise ValueError(f"Table {table_name!r} never had snapshot {snapshot_id} on {ref!r}")
    with whole_version(table.io, then.metadata_location, snapshot_id=snapshot_id) as missing:
        if missing:
            raise PhloConfigError(
                message=f"Some files of that version of {table_name} were deleted since, "
                "so the table cannot go back to it."
            )
        versions.restore_table_version(
            table_name,
            ref=ref,
            snapshot_id=snapshot_id,
            expected_metadata_location=str(table.metadata_location),
        )


def get_table_schema(table_name: str, ref: str = "main") -> Schema:
    """Get the current schema of an Iceberg table.

    Example:
        Inspect table structure::

            schema = get_table_schema("raw.events")
            for field in schema.fields:
                print(f"{field.name}: {field.field_type}")
    """
    catalog = get_catalog(ref=ref)
    table = catalog.load_table(table_name)
    return table.schema()


def delete_table(table_name: str, ref: str = "main") -> None:
    """Take an Iceberg table out of the catalogue. Its files stay in storage.

    A catalogue that remembers dropped tables, as Nessie does, can list it again:
    see :mod:`phlo_iceberg.dropped`.

    Example:
        Remove a table::

            delete_table("raw.temp_data", ref="main")
    """
    _require_direct_write(ref)
    catalog = get_catalog(ref=ref)
    catalog.drop_table(table_name)


def expire_snapshots(
    table_name: str,
    older_than_days: int | None = None,
    retain_last: int = 5,
    ref: str = "main",
    *,
    older_than_hours: int | None = None,
) -> dict[str, int]:
    """Expire old snapshots from an Iceberg table.

    ``older_than_days`` and ``older_than_hours`` are mutually exclusive and
    default to 7 days when neither is set; ``retain_last`` always keeps at least
    that many snapshots. Returns a dict with the ``deleted_snapshots`` count.
    Raise ValueError when both cutoffs are set, retention is non-positive,
    retain_last < 0, or the table name is invalid.
    """
    if older_than_days is not None and older_than_hours is not None:
        raise ValueError("Specify older_than_days or older_than_hours, not both")
    if older_than_hours is not None:
        if older_than_hours <= 0:
            raise ValueError(f"older_than_hours must be positive, got {older_than_hours}")
        _warn_below_safe_floor("expire_snapshots", table_name, older_than_hours)
    else:
        effective_days = older_than_days if older_than_days is not None else 7
        if effective_days <= 0:
            raise ValueError(f"older_than_days must be positive, got {effective_days}")
        _warn_below_safe_floor("expire_snapshots", table_name, effective_days * 24)
    if retain_last < 1:
        raise ValueError(f"retain_last must be at least 1, got {retain_last}")
    if "." not in table_name:
        raise ValueError(f"table_name must be namespace.table format, got {table_name}")
    # Validation above runs before this refusal so callers with bad retention
    # arguments get a precise error instead of the generic "disabled" one.
    raise ValueError(
        "Direct snapshot expiry is disabled; use IcebergResource.expire_snapshots "
        "for plan-first retention maintenance"
    )


def _warn_below_safe_floor(operation: str, table_name: str, hours: int) -> None:
    """Log a warning for an explicit window under the recommended 7-day floor."""
    if hours < SAFE_MIN_RETENTION_HOURS:
        logger.warning(
            "iceberg_retention_below_safe_floor",
            operation=operation,
            table_name=table_name,
            retention_hours=hours,
            recommended_minimum_hours=SAFE_MIN_RETENTION_HOURS,
        )


def _orphan_retention(
    older_than_days: int | None, older_than_hours: int | None, table_name: str = ""
) -> timedelta:
    """Return the orphan retention window, warning under the 7-day safe floor.

    Raises: ValueError when both cutoffs are set or retention is non-positive.
    """
    if older_than_days is not None and older_than_hours is not None:
        raise ValueError("Specify older_than_days or older_than_hours, not both")
    if older_than_hours is not None:
        name, value, hours = "older_than_hours", older_than_hours, older_than_hours
    else:
        value = older_than_days if older_than_days is not None else 7
        name, hours = "older_than_days", value * 24
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    _warn_below_safe_floor("remove_orphan_files", table_name, hours)
    return timedelta(hours=hours)


def _referenced_files(table: Table) -> set[str]:
    """Return every manifest and data file path referenced by any snapshot."""
    referenced_files: set[str] = set()
    for snapshot in table.snapshots():
        for manifest in snapshot.manifests(table.io):
            referenced_files.add(manifest.manifest_path)
            for entry in manifest.fetch_manifest_entry(table.io):
                referenced_files.add(entry.data_file.file_path)
    return referenced_files


def _is_older_than(file_info: Any, cutoff: datetime) -> bool:
    """Return whether a listed file predates the cutoff; files without an mtime count as old."""
    mtime = getattr(file_info, "mtime", None)
    return not mtime or mtime < cutoff


def _unreferenced_data_files(table: Table, older_than: datetime) -> list[str]:
    """List unreferenced data files older than the cutoff; return [] when listing fails."""
    referenced_files = _referenced_files(table)
    table_location = table.location()
    try:
        normalized_references = {storage_path_key(path) for path in referenced_files}
        return [
            file_info.path
            for file_info in list_storage_files(table.io, f"{table_location}/data")
            if storage_path_key(str(file_info.path)) not in normalized_references
            and _is_older_than(file_info, older_than)
        ]
    except Exception as e:
        logger.warning("orphan_file_listing_failed", table_location=table_location, error=str(e))
        return []


def remove_orphan_files(
    table_name: str,
    older_than_days: int | None = None,
    dry_run: bool = True,
    ref: str = "main",
    *,
    older_than_hours: int | None = None,
) -> dict[str, int | list[str] | bool]:
    """Remove orphan files not referenced by any snapshot.

    Direct destructive deletion is disabled here. Use the provider-neutral
    ``IcebergResource.cleanup_orphan_files`` contract for dry-run discovery;
    destructive execution is refused on the blessed provider boundary.
    ``older_than_days`` and ``older_than_hours`` are mutually exclusive and
    default to 7 days when neither is set. Returns orphan counts and file lists.
    Raise ValueError when both cutoffs are set, retention is non-positive, or
    the table name is invalid.
    """
    retention = _orphan_retention(older_than_days, older_than_hours, table_name)
    if "." not in table_name:
        raise ValueError(f"table_name must be namespace.table format, got {table_name}")
    if not dry_run:
        raise ValueError(
            "Direct orphan deletion is disabled; use IcebergResource.cleanup_orphan_files"
        )

    table = get_catalog(ref=ref).load_table(table_name)
    orphan_files = _unreferenced_data_files(table, datetime.now(UTC) - retention)

    logger.info(
        "orphan_files_found_dry_run",
        table_name=table_name,
        orphan_file_count=len(orphan_files),
    )
    return {
        "orphan_count": len(orphan_files),
        "orphan_files": orphan_files[:100],  # Limit list size
        "dry_run": dry_run,
    }


def get_table_stats(table_name: str, ref: str = "main", *, table: Table | None = None) -> dict:
    """Get statistics about an Iceberg table.

    Returns a dict with ``snapshot_count``, ``file_count``, and
    ``total_size_bytes``, among other fields.
    """
    if table is None:
        catalog = get_catalog(ref=ref)
        table = catalog.load_table(table_name)

    snapshots = list(table.snapshots())
    snapshot_count = len(snapshots)

    file_count = 0
    total_size_bytes = 0
    total_records = 0

    current_snapshot = table.current_snapshot()
    if current_snapshot:
        for manifest in current_snapshot.manifests(table.io):
            for entry in manifest.fetch_manifest_entry(table.io):
                file_count += 1
                total_size_bytes += entry.data_file.file_size_in_bytes
                total_records += entry.data_file.record_count

    return {
        "table_name": table_name,
        "snapshot_count": snapshot_count,
        "current_snapshot_id": (
            int(current_snapshot.snapshot_id) if current_snapshot is not None else None
        ),
        "file_count": file_count,
        "total_size_bytes": total_size_bytes,
        "total_size_mb": round(total_size_bytes / (1024 * 1024), 2),
        "total_records": total_records,
        "location": table.location(),
    }
