"""Reconciliation quality checks for cross-table data validation.

This module provides quality checks that validate data consistency across
different tables or data layers. These checks are essential for ensuring
data integrity in ETL/ELT pipelines where data flows through multiple stages
(raw -> bronze -> silver -> gold).

Reconciliation checks compare data between a source table (earlier in the
pipeline) and a target table (later in the pipeline) to detect:
- Data loss during transformation
- Unexpected row count changes
- Aggregate computation errors
- Key mismatches
- Checksum/hash mismatches

Available Reconciliation Checks:
    - **ReconciliationCheck**: Compare row counts between source and target tables
    - **AggregateConsistencyCheck**: Verify computed aggregates match expectations
    - **KeyParityCheck**: Ensure matching keys between source and target tables
    - **MultiAggregateConsistencyCheck**: Compare multiple aggregates efficiently
    - **ChecksumReconciliationCheck**: Compare every value, row by row

Common Use Cases:
    1. **ETL Validation**: Ensure no data loss between extraction and load
    2. **Transformation Verification**: Confirm aggregates are computed correctly
    3. **Data Migration**: Validate data moved correctly between systems
    4. **Pipeline Monitoring**: Detect issues early before they propagate downstream

Example:
    ```python
    from phlo_pandera import (
        ReconciliationCheck,
        AggregateConsistencyCheck,
        KeyParityCheck,
        phlo_pandera,
    )

    @phlo_pandera(
        table="silver.sales_summary",
        checks=[
            # Ensure row count matches source
            ReconciliationCheck(
                source_table="bronze.sales_raw",
                check_type="rowcount_parity",
                tolerance=0.01,  # Allow 1% difference
            ),
            # Verify total_sales aggregate
            AggregateConsistencyCheck(
                source_table="bronze.sales_raw",
                aggregate_column="total_sales",
                source_expression="SUM(amount)",
                tolerance=0.0,  # Exact match required
            ),
            # Ensure all customer_ids are present
            KeyParityCheck(
                source_table="bronze.sales_raw",
                key_columns=["customer_id"],
            ),
        ],
    )
    def sales_summary_validation():
        pass
    ```

Partitioning Support:
    All reconciliation checks support partition-aware validation using the
    default ``_phlo_partition_date`` column. When running in a partitioned
    context, checks automatically scope queries to the current partition. The
    source is read for the same days as the checked table, on the same engine.

See Also:
    - ``checks.py``: Core quality checks for single-table validation
    - ``checks_extra.py``: Extended checks (SchemaCheck, CustomSQLCheck, PatternCheck)
    - ``decorator.py``: ``@phlo_pandera`` for integration

"""

from __future__ import annotations

import zlib
from abc import abstractmethod
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, localcontext
from typing import TYPE_CHECKING, Any, ClassVar

import pandas as pd

from phlo_pandera.checks import QualityCheck, QualityCheckResult
from phlo_pandera.partitioning import PartitionScope, scope_condition

if TYPE_CHECKING:
    from phlo.capabilities.runtime import RuntimeContext

Fetch = Callable[[str], pd.DataFrame]


@dataclass(frozen=True)
class CheckedTable:
    """The rows under check; ``frame`` reads them only when a check needs them."""

    row_count: int
    frame: Callable[[], pd.DataFrame]


class SourceComparison(QualityCheck):
    """A check that also reads a source table, with the engine and scope of the checked one."""

    source_table: str
    partition_column: str
    metric_name: ClassVar[str]

    def checks_empty_data(self) -> bool:
        """An empty table is what a source whose rows were all lost leaves behind."""
        return True

    def execute(self, df: pd.DataFrame, context: RuntimeContext | None) -> QualityCheckResult:
        """Refuse to run without the query engine that reads the source."""
        raise ValueError(f"{type(self).__name__} compares two tables: use it in @phlo.quality")

    @abstractmethod
    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare ``target``, which was read with ``scope``, with the source."""

    def _source_query(
        self, select: str, scope: PartitionScope, group_by: Sequence[str] = ()
    ) -> str:
        """The SQL that reads the source for the days that the target was read for."""
        in_scope = (
            scope_condition(replace(scope, partition_column=self.partition_column))
            if self.partition_column
            else None
        )
        chosen = getattr(self, "where_clause", None)
        conditions = [text for text in (in_scope, f"({chosen})" if chosen else None) if text]
        return (
            f"SELECT {select} FROM {self.source_table}"
            + (f" WHERE {' AND '.join(conditions)}" if conditions else "")
            + (f" GROUP BY {', '.join(group_by)}" if group_by else "")
        )

    def _missing(self, target: pd.DataFrame, columns: Sequence[str]) -> QualityCheckResult | None:
        missing = [column for column in columns if column not in target.columns]
        if not missing:
            return None
        return QualityCheckResult(
            passed=False,
            metric_name=self.metric_name,
            metric_value=None,
            failure_message=f"Columns not found in the checked table: {', '.join(missing)}",
        )


def _tuples(frame: pd.DataFrame, columns: Sequence[object]) -> list[tuple[Any, ...]]:
    """The rows of ``columns``, with None for every kind of missing value.

    pandas makes NaN of a missing number in one table and may leave None in the
    other, and NaN does not equal itself.
    """
    values = [frame[column] for column in columns]
    return list(
        zip(*(column.astype(object).where(column.notna(), None) for column in values), strict=True)
    )


def _values_match(
    target: Any, source: Any, *, tolerance: float, absolute_tolerance: float | None
) -> bool:
    """Whether two aggregates agree within a tolerance."""
    try:
        target_value = float(target) if target is not None else 0.0
        source_value = float(source) if source is not None else 0.0
    except (TypeError, ValueError):
        return target == source
    difference = abs(target_value - source_value)
    if absolute_tolerance is not None and difference <= absolute_tolerance:
        return True
    # A relative difference from zero is undefined, so there only equality counts.
    return difference == 0 or (source_value != 0 and difference / abs(source_value) <= tolerance)


def _allowed(tolerance: float, absolute_tolerance: float | None) -> str:
    absolute = (
        f", absolute_tolerance: {absolute_tolerance}" if absolute_tolerance is not None else ""
    )
    return f"tolerance: {tolerance:.2%}{absolute}"


@dataclass
class ReconciliationCheck(SourceComparison):
    """Check row count parity between source and target tables.

    This check compares row counts between two tables to ensure data is not
    lost or duplicated during transformation. Supports configurable tolerance
    for acceptable differences.

    Example:
        ```python
        # Exact match required
        ReconciliationCheck(
            source_table="silver.stg_github_events",
            check_type="rowcount_parity",
            tolerance=0.0,
        )

        # Allow 5% difference (accounting for filtering)
        ReconciliationCheck(
            source_table="bronze.raw_events",
            check_type="rowcount_parity",
            tolerance=0.05,
        )

        # Target must have at least as many rows (after enrichment)
        ReconciliationCheck(
            source_table="silver.stg_customers",
            check_type="rowcount_gte",
            tolerance=0.0,
        )

        # With custom filtering
        ReconciliationCheck(
            source_table="bronze.all_events",
            check_type="rowcount_parity",
            where_clause="event_type = 'purchase'",
        )
        ```
    """

    source_table: str
    """Fully qualified source table name (e.g., 'silver.stg_github_events')."""

    partition_column: str = "_phlo_partition_date"
    """Column used for partition filtering."""

    check_type: str = "rowcount_parity"
    """Type of reconciliation: 'rowcount_parity' or 'rowcount_gte'."""

    tolerance: float = 0.0
    """Allowed percentage difference (0.0 = exact match, 0.05 = 5% tolerance)."""

    absolute_tolerance: int | float | None = None
    """Allowed absolute difference in row counts (None = disable)."""

    where_clause: str | None = None
    """Optional WHERE clause to filter source data."""

    metric_name = "reconciliation_check"

    def __post_init__(self) -> None:
        """Refuse a kind of comparison that does not exist."""
        if self.check_type not in {"rowcount_parity", "rowcount_gte"}:
            raise ValueError(
                f"check_type must be 'rowcount_parity' or 'rowcount_gte', not {self.check_type!r}"
            )

    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare the number of rows."""
        source_query = self._source_query("COUNT(*)", scope)
        source_count = int(fetch(source_query).iloc[0, 0])
        target_count = target.row_count
        diff_abs = abs(target_count - source_count)
        diff_pct = diff_abs / source_count if source_count else float(diff_abs > 0)
        passed = (
            diff_pct <= self.tolerance
            or (self.absolute_tolerance is not None and diff_abs <= self.absolute_tolerance)
            or (self.check_type == "rowcount_gte" and target_count >= source_count)
        )
        return QualityCheckResult(
            passed=passed,
            metric_name=self.metric_name,
            metric_value={
                "target_count": target_count,
                "source_count": source_count,
                "difference_pct": float(diff_pct),
                "difference_abs": diff_abs,
            },
            metadata={
                "source_table": self.source_table,
                "check_type": self.check_type,
                "partition_column": self.partition_column,
                "partition_key": scope.partition_key,
                "tolerance": self.tolerance,
                "absolute_tolerance": self.absolute_tolerance,
                "query": source_query,
            },
            failure_message=None
            if passed
            else (
                f"Row count reconciliation failed: target has {target_count} rows, "
                f"source has {source_count} rows (diff: {diff_pct:.2%}, "
                f"{_allowed(self.tolerance, self.absolute_tolerance)})"
            ),
        )

    @property
    def name(self) -> str:
        """Get the check name."""
        return f"reconciliation_{self.source_table.replace('.', '_')}"


@dataclass
class AggregateConsistencyCheck(SourceComparison):
    """Check that computed aggregates match source data.

    This check verifies that aggregated values in a target table match the
    expected computation from source data. Useful for validating sum, count,
    average, and other aggregate transformations.

    Example:
        ```python
        # Simple count validation
        AggregateConsistencyCheck(
            source_table="bronze.raw_events",
            aggregate_column="event_count",
            source_expression="COUNT(*)",
        )

        # Sum validation with grouping
        AggregateConsistencyCheck(
            source_table="bronze.order_items",
            aggregate_column="total_revenue",
            source_expression="SUM(price * quantity)",
            group_by=["order_date"],
            tolerance=0.01,  # Allow 1% rounding difference
        )

        # Average validation
        AggregateConsistencyCheck(
            source_table="bronze.sensor_readings",
            aggregate_column="avg_temperature",
            source_expression="AVG(temperature)",
            absolute_tolerance=0.1,  # Allow 0.1 degree difference
        )
        ```
    """

    source_table: str
    """Fully qualified source table name."""

    aggregate_column: str
    """Column in target table containing the aggregate value."""

    source_expression: str
    """SQL expression to compute from source (e.g., 'COUNT(*)', 'SUM(amount)')."""

    partition_column: str = "_phlo_partition_date"
    """Column used for partition filtering."""

    group_by: list[str] = field(default_factory=list)
    """Columns to group by when comparing aggregates."""

    tolerance: float = 0.0
    """Allowed percentage difference (0.0 = exact match)."""

    absolute_tolerance: int | float | None = None
    """Allowed absolute difference in aggregate values (None = disable)."""

    where_clause: str | None = None
    """Optional WHERE clause to filter source data."""

    metric_name = "aggregate_consistency_check"

    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare one aggregate."""
        aggregate = AggregateSpec(
            name=self.aggregate_column,
            expression=self.source_expression,
            target_column=self.aggregate_column,
        )
        return _compare_aggregates(self, [aggregate], target, scope=scope, fetch=fetch)

    @property
    def name(self) -> str:
        """Get the check name."""
        return f"aggregate_consistency_{self.aggregate_column}"


@dataclass(frozen=True)
class AggregateSpec:
    """Aggregate definition for multi-aggregate reconciliation.

    Defines a single aggregate computation to be validated in a
    MultiAggregateConsistencyCheck.

    Example:
        ```python
        AggregateSpec(
            name="total_revenue",
            expression="SUM(price * quantity)",
            target_column="revenue",
        )
        ```
    """

    name: str
    """Alias used for the source aggregate expression."""

    expression: str
    """SQL expression to compute from source (e.g., 'COUNT(*)', 'SUM(amount)')."""

    target_column: str
    """Column in target table containing the aggregate value."""


@dataclass
class KeyParityCheck(SourceComparison):
    """Check that source and target tables have matching keys.

    This check compares distinct keys between source and target tables to catch
    missing or extra rows even when row counts match. Useful for detecting
    data alignment issues in joins and aggregations.

    Example:
        ```python
        # Single key validation
        KeyParityCheck(
            source_table="bronze.orders",
            key_columns=["order_id"],
        )

        # Composite key validation
        KeyParityCheck(
            source_table="bronze.order_items",
            key_columns=["order_id", "line_number"],
            tolerance=0.001,  # Allow tiny mismatch rate
        )
        ```
    """

    source_table: str
    """Fully qualified source table name."""

    key_columns: list[str]
    """Primary key or composite key columns used for alignment."""

    partition_column: str = "_phlo_partition_date"
    """Column used for partition filtering."""

    tolerance: float = 0.0
    """Allowed fraction of missing keys (0.0 = exact match)."""

    where_clause: str | None = None
    """Optional WHERE clause to filter source data."""

    metric_name = "key_parity_check"

    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare which keys exist."""
        df = target.frame()
        if missing := self._missing(df, self.key_columns):
            return missing
        source_query = self._source_query(f"DISTINCT {', '.join(self.key_columns)}", scope)
        source = fetch(source_query)
        source_keys = set(_tuples(source, list(source.columns)))
        target_keys = set(_tuples(df, self.key_columns))
        missing_in_target = source_keys - target_keys
        missing_in_source = target_keys - source_keys

        total_keys = len(source_keys | target_keys)
        mismatch_count = len(missing_in_target) + len(missing_in_source)
        mismatch_pct = mismatch_count / total_keys if total_keys else 0.0
        passed = mismatch_pct <= self.tolerance

        return QualityCheckResult(
            passed=passed,
            metric_name=self.metric_name,
            metric_value={
                "missing_in_target": len(missing_in_target),
                "missing_in_source": len(missing_in_source),
                "total_keys": total_keys,
                "mismatch_pct": float(mismatch_pct),
            },
            metadata={
                "source_table": self.source_table,
                "key_columns": self.key_columns,
                "partition_column": self.partition_column,
                "partition_key": scope.partition_key,
                "tolerance": self.tolerance,
                "query": source_query,
                "sample_missing_in_target": [str(key) for key in list(missing_in_target)[:10]],
                "sample_missing_in_source": [str(key) for key in list(missing_in_source)[:10]],
            },
            failure_message=None
            if passed
            else (
                f"Key parity check failed: {len(missing_in_target)} missing in target, "
                f"{len(missing_in_source)} missing in source "
                f"(mismatch: {mismatch_pct:.2%}, tolerance: {self.tolerance:.2%})"
            ),
        )

    @property
    def name(self) -> str:
        """Get the check name."""
        return f"key_parity_{self.source_table.replace('.', '_')}"


@dataclass
class MultiAggregateConsistencyCheck(SourceComparison):
    """Check that multiple aggregates match source data.

    This check compares multiple aggregates in a single query to reduce
    repeated scans of the source table. More efficient than running multiple
    AggregateConsistencyCheck instances separately.

    Example:
        ```python
        MultiAggregateConsistencyCheck(
            source_table="bronze.order_items",
            aggregates=[
                AggregateSpec(name="item_count", expression="COUNT(*)", target_column="items"),
                AggregateSpec(name="total_price", expression="SUM(price)", target_column="revenue"),
            ],
            group_by=["order_id"],
        )
        ```
    """

    source_table: str
    """Fully qualified source table name."""

    aggregates: list[AggregateSpec]
    """Aggregates to compare against target data."""

    partition_column: str = "_phlo_partition_date"
    """Column used for partition filtering."""

    group_by: list[str] = field(default_factory=list)
    """Columns to group by when comparing aggregates."""

    tolerance: float = 0.0
    """Allowed percentage difference (0.0 = exact match)."""

    absolute_tolerance: int | float | None = None
    """Allowed absolute difference in aggregate values (None = disable)."""

    where_clause: str | None = None
    """Optional WHERE clause to filter source data."""

    metric_name = "multi_aggregate_consistency_check"

    def __post_init__(self) -> None:
        """Refuse aggregates that cannot be told apart, or none."""
        names = [aggregate.name for aggregate in self.aggregates]
        if not names or len(set(names)) != len(names):
            raise ValueError("MultiAggregateConsistencyCheck needs aggregates with distinct names")

    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare several aggregates, reading the source once."""
        return _compare_aggregates(self, self.aggregates, target, scope=scope, fetch=fetch)

    @property
    def name(self) -> str:
        """Get the check name."""
        return "multi_aggregate_consistency_check"


def _compare_aggregates(
    check: AggregateConsistencyCheck | MultiAggregateConsistencyCheck,
    aggregates: Sequence[AggregateSpec],
    target: CheckedTable,
    *,
    scope: PartitionScope,
    fetch: Fetch,
) -> QualityCheckResult:
    """Compare columns of the target with what the source says they should be.

    Without ``group_by`` the sum of each column is compared.
    """
    df = target.frame()
    columns = [aggregate.target_column for aggregate in aggregates]
    if missing := check._missing(df, [*columns, *check.group_by]):
        return missing
    select = ", ".join([*check.group_by, *(aggregate.expression for aggregate in aggregates)])
    source_query = check._source_query(select, scope, check.group_by)
    source_rows = fetch(source_query)
    # By position: what an engine calls an expression without a name differs.
    source_rows.columns = pd.RangeIndex(source_rows.shape[1])
    size = len(check.group_by)
    source = {row[:size]: row[size:] for row in _tuples(source_rows, range(source_rows.shape[1]))}

    if check.group_by:
        keys, values = _tuples(df, check.group_by), _tuples(df, columns)
    else:
        keys, values = [()], [tuple(df[column].sum() for column in columns)]

    mismatches: list[dict[str, Any]] = []
    known = set(keys)
    for reason, lost in (
        ("missing_in_source", [key for key in dict.fromkeys(keys) if key not in source]),
        ("missing_in_target", [key for key in source if key not in known]),
    ):
        mismatches.extend(
            {"group_key": str(key), "aggregate": aggregate.name, "reason": reason}
            for key in lost
            for aggregate in aggregates
        )
    for key, row in zip(keys, values, strict=True):
        if key not in source:
            continue
        for aggregate, target_value, source_value in zip(aggregates, row, source[key], strict=True):
            if not _values_match(
                target_value,
                source_value,
                tolerance=check.tolerance,
                absolute_tolerance=check.absolute_tolerance,
            ):
                mismatches.append(
                    {
                        "group_key": str(key),
                        "aggregate": aggregate.name,
                        "target": target_value,
                        "source": source_value,
                    }
                )

    total = max(len(source), len(keys)) * len(aggregates)
    return QualityCheckResult(
        passed=not mismatches,
        metric_name=check.metric_name,
        metric_value={"mismatches": len(mismatches), "total_checked": total},
        metadata={
            "source_table": check.source_table,
            "aggregates": [dict(aggregate.__dict__) for aggregate in aggregates],
            "group_by": check.group_by,
            "partition_key": scope.partition_key,
            "tolerance": check.tolerance,
            "absolute_tolerance": check.absolute_tolerance,
            "query": source_query,
            "sample_mismatches": mismatches[:10],
        },
        failure_message=(
            f"Aggregates differ from {check.source_table}: {len(mismatches)} mismatches "
            f"out of {total} checked ({_allowed(check.tolerance, check.absolute_tolerance)})"
        )
        if mismatches
        else None,
    )


@dataclass
class ChecksumReconciliationCheck(SourceComparison):
    """Check that rows with the same key have the same values in both tables.

    It can detect data corruption, unexpected transformations, or
    synchronization issues at the row level. phlo reads the values and compares
    them itself, so it works the same on every query engine.

    Example:
        ```python
        # Full row comparison
        ChecksumReconciliationCheck(
            source_table="bronze.orders",
            key_columns=["order_id"],
        )

        # Specific columns only
        ChecksumReconciliationCheck(
            source_table="bronze.products",
            key_columns=["product_id"],
            columns=["name", "price", "category"],
        )

        # Sampling for large tables
        ChecksumReconciliationCheck(
            source_table="bronze.events",
            key_columns=["event_id"],
            sample=0.1,  # Check 10% of rows
            limit=10000,  # Max 10k keys
        )
        ```
    """

    source_table: str
    """Fully qualified source table name."""

    key_columns: list[str]
    """Primary key or composite key columns used for alignment."""

    columns: list[str] | None = None
    """Columns to compare. If None, all of the checked table but the key and the
    columns that a load adds, such as ``_phlo_run_id``, which differ by nature."""

    partition_column: str = "_phlo_partition_date"
    """Column used for partition filtering."""

    tolerance: float = 0.0
    """Allowed fraction of mismatches (0.0 = exact match)."""

    absolute_tolerance: int | float | None = None
    """Allowed absolute count of mismatches (None = disable)."""

    float_precision: int = 6
    """Decimal places that numbers are compared to."""

    sample: float | None = None
    """Optional deterministic sampling fraction (0 < sample <= 1)."""

    limit: int | None = None
    """Optional limit on the number of keys compared (applies to source)."""

    metric_name = "checksum_reconciliation_check"

    def __post_init__(self) -> None:
        """Refuse a share of the rows that is no share."""
        if self.sample is not None and not 0 < self.sample <= 1:
            raise ValueError("sample must be within (0, 1]")

    def compare(
        self, target: CheckedTable, *, scope: PartitionScope, fetch: Fetch
    ) -> QualityCheckResult:
        """Compare every value."""
        df = target.frame()
        compared = self.columns
        if compared is None:
            compared = [
                str(column)
                for column in df.columns
                if column not in self.key_columns and not str(column).startswith(_LOAD_COLUMNS)
            ]
        if missing := self._missing(df, [*self.key_columns, *compared]):
            return missing

        source_query = self._source_query(", ".join([*self.key_columns, *compared]), scope)
        if self.limit is not None:
            source_query += f" LIMIT {self.limit}"
        source_frame = fetch(source_query)
        source, source_duplicates = self._rows(source_frame, list(source_frame.columns))
        rows, target_duplicates = self._rows(df, [*self.key_columns, *compared])
        if self.limit is not None:
            # Rows beyond the limit were not read, which does not make them extra.
            rows = {key: value for key, value in rows.items() if key in source}

        missing_in_target = source.keys() - rows.keys()
        missing_in_source = rows.keys() - source.keys()
        different = {key for key in source.keys() & rows.keys() if source[key] != rows[key]}
        duplicates = source_duplicates + target_duplicates
        mismatch_count = (
            len(missing_in_target) + len(missing_in_source) + len(different) + duplicates
        )
        total_keys = len(source.keys() | rows.keys())
        total = total_keys + duplicates
        mismatch_pct = mismatch_count / total if total else 0.0
        passed = mismatch_pct <= self.tolerance or (
            self.absolute_tolerance is not None and mismatch_count <= self.absolute_tolerance
        )

        return QualityCheckResult(
            passed=passed,
            metric_name=self.metric_name,
            metric_value={
                "missing_in_target": len(missing_in_target),
                "missing_in_source": len(missing_in_source),
                "different_rows": len(different),
                "duplicate_keys": duplicates,
                "total_keys": total_keys,
                "mismatch_pct": float(mismatch_pct),
            },
            metadata={
                "source_table": self.source_table,
                "key_columns": self.key_columns,
                "compared_columns": compared,
                "partition_column": self.partition_column,
                "partition_key": scope.partition_key,
                "tolerance": self.tolerance,
                "absolute_tolerance": self.absolute_tolerance,
                "float_precision": self.float_precision,
                "sample": self.sample,
                "limit": self.limit,
                "source_duplicates": source_duplicates,
                "target_duplicates": target_duplicates,
                "query": source_query,
                "sample_different_rows": [str(key) for key in list(different)[:10]],
            },
            failure_message=None
            if passed
            else (
                f"Rows differ from {self.source_table}: {len(different)} with other values, "
                f"{len(missing_in_target)} missing in target, "
                f"{len(missing_in_source)} missing in source, {duplicates} duplicate keys "
                f"(mismatch: {mismatch_pct:.2%}, "
                f"{_allowed(self.tolerance, self.absolute_tolerance)})"
            ),
        )

    def _rows(
        self, frame: pd.DataFrame, columns: Sequence[object]
    ) -> tuple[dict[tuple[Any, ...], tuple[Any, ...]], int]:
        """Each key with its values, and how many rows repeat a key."""
        rows: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        repeated = 0
        size = len(self.key_columns)
        for row in self._sampled(_tuples(frame, columns)):
            if row[:size] in rows:
                repeated += 1
            else:
                rows[row[:size]] = row[size:]
        return rows, repeated

    def _sampled(self, rows: list[tuple[Any, ...]]) -> Iterator[tuple[Any, ...]]:
        """The rows as text, or the share of them that ``sample`` asks for.

        The key decides, so a row is taken from both tables or from neither.
        """
        size = len(self.key_columns)
        for row in rows:
            text = tuple(self._text(value) for value in row)
            if self.sample is None or (
                zlib.crc32(repr(text[:size]).encode()) % 10_000 < self.sample * 10_000
            ):
                yield text

    def _text(self, value: Any) -> str | None:
        """A value as text that is the same for equal values of other types, as 1 and 1.0."""
        if value is None:
            return None
        if isinstance(value, date):
            # A day and midnight of that day are the same value in other column types.
            return value.isoformat().removesuffix("T00:00:00")
        if isinstance(value, float | Decimal):
            number = Decimal(repr(float(value))) if isinstance(value, float) else value
            if not number.is_finite():
                return str(number)
            with localcontext(prec=_DIGITS):
                # Adding zero makes -0 the same as 0.
                rounded = (round(number, self.float_precision) + 0).normalize()
                return format(rounded, "f")
        return str(value)

    @property
    def name(self) -> str:
        """Get the check name."""
        return f"checksum_reconciliation_{self.source_table.replace('.', '_')}"


# What a load adds to each row: the run that wrote it, when, and its own ids.
_LOAD_COLUMNS = ("_phlo_", "_dlt_")

# Enough for every number that a table can hold: the largest double has 309 digits.
_DIGITS = 400
