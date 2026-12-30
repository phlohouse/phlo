"""Private helper functions for the @phlo_pandera decorator.

Internal implementation details for event emitter creation, query-engine data
loading (see ``query_engines``), metadata building, failure estimation, contract metadata, and SQL
reproduction. Not part of the public API; use ``decorator.py`` instead.

Example:
    These functions are used internally by the decorator:

    ```python
    from phlo_pandera.decorator_helpers import _make_emitters, _load_data

    # Create emitters for event publishing
    emitter, telemetry = _make_emitters(
        runtime=context,
        asset_key="customers",
        partition_key_value="2024-01-15",
        source="phlo",
        backend="trino",
    )

    # Load data from configured backend
    df = _load_data(runtime=context, query="SELECT * FROM bronze.customers", backend="trino")
    ```

"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.helpers.lineage import PHLO_PARTITION_COLUMN
from phlo.helpers.sql import quote_identifier
from phlo.hooks.emitters import (
    QualityResultEventContext,
    QualityResultEventEmitter,
    TelemetryEventContext,
    TelemetryEventEmitter,
)
from phlo.hooks.events import HookCorrelation
from phlo.logging import get_logger

from phlo_pandera.aggregate_checks import (
    execute_aggregate_check,
    fetch_counts,
    supports_aggregation,
)
from phlo_pandera.checks import (
    FreshnessCheck,
    NullCheck,
    QualityCheck,
    QualityCheckResult,
    RangeCheck,
)
from phlo_pandera.dataset_constraints import DatasetConstraintCheck
from phlo_pandera.evidence import EVIDENCE_PROVIDER
from phlo_pandera.partitioning import PartitionScope, apply_partition_scope, scope_condition
from phlo_pandera.query_engines import load_frame, query_engine_name, resolve_query_engine
from phlo_pandera.reconciliation import CheckedTable, SourceComparison

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import pandas as pd

    from phlo_pandera.contract import QualityCheckContract

logger = get_logger(__name__)


class QueryCheckRunner:
    """Keep result reporting independent of whole-query dataframe loading."""

    def __init__(
        self,
        runtime: RuntimeContext,
        query: str,
        backend: str | None,
        checks: list[QualityCheck],
        scope: PartitionScope | None = None,
    ) -> None:
        """Read schema, then share row, null and range statistics across built-ins."""
        self.query = query.rstrip().rstrip(";")
        self.scope = scope or PartitionScope(None, "_phlo_partition_date", None, True)
        self._frame: pd.DataFrame | None = None
        self.fetch: Callable[[str], pd.DataFrame]
        self.backend, engine = resolve_query_engine(runtime, backend)
        self.is_nan = engine.is_nan
        self.fetch = lambda sql: load_frame(engine, sql)
        schema = self.fetch(f"SELECT * FROM ({self.query}) AS phlo_schema LIMIT 0")
        self.columns = list(schema.columns)
        self.floating_columns = schema.attrs["floating_columns"]
        self._freshness_columns = list(
            dict.fromkeys(
                check.timestamp_column
                for check in checks
                if type(check) is FreshnessCheck
                and check.timestamp_column in schema.attrs["timestamp_columns"]
            )
        )
        self._freshness_frame: pd.DataFrame | None = None
        null_columns = list(
            dict.fromkeys(
                column
                for check in checks
                if type(check) is NullCheck
                for column in check.columns
                if column in self.columns
            )
        )
        self.row_count, self.null_counts, self.range_values = fetch_counts(
            query=self.query,
            null_columns=null_columns,
            range_checks=[
                check
                for check in checks
                if type(check) is RangeCheck and check.column in self.columns
            ],
            floating_columns=self.floating_columns,
            is_nan=self.is_nan,
            fetch=self.fetch,
        )

    def __len__(self) -> int:
        """Return the already measured row count."""
        return self.row_count

    @property
    def empty(self) -> bool:
        """Match dataframe empty-partition handling without allocating its rows."""
        return self.row_count == 0

    def execute(self, check: QualityCheck, runtime: RuntimeContext) -> QualityCheckResult:
        """Push built-ins down, sharing one frame only for unsupported checks."""
        if isinstance(check, DatasetConstraintCheck):
            return check.execute_query(query=self.query, scope=self.scope, fetch=self.fetch)
        if isinstance(check, SourceComparison):
            return check.compare(
                CheckedTable(self.row_count, self._rows), scope=self.scope, fetch=self.fetch
            )
        if (
            type(check) is FreshnessCheck
            and check.timestamp_column in self._freshness_columns
            and self._frame is None
        ):
            if self._freshness_frame is None:
                projection = ", ".join(
                    f"MAX({name}) AS {name}"
                    for name in map(quote_identifier, self._freshness_columns)
                )
                self._freshness_frame = self.fetch(
                    f"SELECT {projection} FROM ({self.query}) AS phlo_freshness"
                )
            result = check.execute(self._freshness_frame, runtime)
            # Older pandas can coerce a valid database timestamp to NaT. An
            # unparsable maximum must not hide an earlier usable timestamp.
            if (
                result.metadata.get("reason") != "no_usable_timestamps"
                or not self._freshness_frame[check.timestamp_column].notna().any()
            ):
                return result
        if supports_aggregation(check):
            return execute_aggregate_check(
                check,
                query=self.query,
                columns=self.columns,
                floating_columns=self.floating_columns,
                row_count=self.row_count,
                null_counts=self.null_counts,
                range_values=self.range_values,
                is_nan=self.is_nan,
                fetch=self.fetch,
            )
        return check.execute(self._rows(), runtime)

    def _rows(self) -> pd.DataFrame:
        """All rows under check, read once."""
        if self._frame is None:
            self._frame = self.fetch(self.query)
        return self._frame


def scope_query(
    runtime: RuntimeContext, query: str, backend: str | None, scope: PartitionScope
) -> tuple[str, PartitionScope]:
    """Return ``query`` for the days in ``scope``, and the scope that was used.

    Loads add ``_phlo_partition_date``; a table that a model builds does not
    have it unless the model keeps it, and is then checked as a whole.
    """
    if (
        scope_condition(scope)
        and scope.partition_column == PHLO_PARTITION_COLUMN
        and re.fullmatch(r"SELECT \* FROM \S+", query)
    ):
        _, engine = resolve_query_engine(runtime, backend)
        columns = load_frame(engine, f"{query} LIMIT 0").columns
        if PHLO_PARTITION_COLUMN not in {str(column).lower() for column in columns}:
            scope = replace(scope, full_table=True)
    return apply_partition_scope(query, scope=scope), scope


def _make_emitters(
    runtime: RuntimeContext,
    asset_key: str,
    partition_key_value: str | None,
    source: str,
    backend: str | None,
) -> tuple[QualityResultEventEmitter, TelemetryEventEmitter]:
    """Create quality-result and telemetry emitters wired with correlation
    context so check results and telemetry metrics track through the hooks
    system.

    Example:
        ```python
        emitter, telemetry = _make_emitters(
            runtime=context,
            asset_key="orders",
            partition_key_value="2024-01-15",
            source="phlo",
            backend="trino",
        )

        # Emit a quality result
        emitter.emit_result(
            check_name="null_check",
            passed=True,
            check_type="null",
            metadata={"null_count": 0},
        )
        ```

    """
    backend = query_engine_name(runtime, backend)
    # The run-evidence store keeps only events correlated to a project and the
    # run's logical id, so both come from the runtime's routing, as for
    # ingestion. Without them every result was dropped.
    routing = routing_from_context(runtime)
    run_id = routing.run_id or runtime.run_id
    project_id = None if routing.project_error else routing.project_id
    correlation = HookCorrelation(
        run_id=run_id,
        project_id=project_id,
        attempt=routing.attempt or 1,
        asset_key=asset_key,
        partition_key=partition_key_value,
        job_name=getattr(runtime, "job_name", None),
    )
    emitter = QualityResultEventEmitter(
        QualityResultEventContext(
            asset_key=asset_key,
            project_id=project_id,
            run_id=run_id,
            partition_key=partition_key_value,
            tags={"source": source, "backend": backend},
            correlation=correlation,
            evidence_provider=EVIDENCE_PROVIDER,
        )
    )
    telemetry = TelemetryEventEmitter(
        TelemetryEventContext(
            tags={
                "asset": asset_key,
                "source": source,
                "backend": backend,
            },
            correlation=correlation,
        )
    )
    return emitter, telemetry


def _load_data(
    runtime: RuntimeContext,
    query: str,
    backend: str | None,
) -> Any:
    """Load query results as a DataFrame from the named (or default) query engine.

    Raises ImportError when no such engine is installed.

    Example:
        ```python
        df = _load_data(runtime=context, query="SELECT * FROM bronze.events", backend=None)
        ```

    """
    engine_name, engine = resolve_query_engine(runtime, backend)
    frame = load_frame(engine, query)
    logger.debug("loaded_quality_rows", engine=engine_name, row_count=len(frame))
    return frame


def _build_metadata(df: Any, check_results: list[QualityCheckResult]) -> dict[str, Any]:
    """Aggregate check results into a metadata dictionary for Dagster metadata
    and observability: row/column counts, pass/fail counts, individual metrics,
    and a Markdown quality summary table.

    Example:
        ```python
        results = [null_result, range_result]
        metadata = _build_metadata(df, results)
        # metadata contains:
        # - rows_validated, columns_validated
        # - checks_executed, checks_passed, checks_failed
        # - Individual results keyed by metric_name
        # - quality_summary: Markdown table
        ```

    """
    metadata: dict[str, Any] = {
        "rows_validated": len(df),
        "columns_validated": len(df.columns),
        "checks_executed": len(check_results),
        "checks_passed": sum(1 for r in check_results if r.passed),
        "checks_failed": sum(1 for r in check_results if not r.passed),
    }

    # Add individual check results
    for result in check_results:
        # Add metric value
        if result.metric_value is not None:
            metadata[f"{result.metric_name}_value"] = result.metric_value

        # Add check metadata
        if result.metadata:
            for key, value in result.metadata.items():
                metadata_key = f"{result.metric_name}_{key}"
                metadata[metadata_key] = value

    # Build quality summary table
    summary_rows = []
    for result in check_results:
        summary_rows.append(
            f"| {result.metric_name} | {'✅ Pass' if result.passed else '❌ Fail'} | "
            f"{result.metric_value} | {result.failure_message or '-'} |"
        )

    if summary_rows:
        summary_table = (
            "## Quality Check Results\n\n"
            "| Check | Status | Value | Message |\n"
            "|-------|--------|-------|----------|\n" + "\n".join(summary_rows)
        )
        metadata["quality_summary"] = summary_table

    return metadata


def tell_apart(
    checks: Sequence[QualityCheck], results: Sequence[QualityCheckResult]
) -> list[QualityCheckResult]:
    """Name results after their own check where several share a metric name.

    Results are kept by name, so of two ranges on one table only one would show.
    """
    shared = Counter(result.metric_name for result in results)
    seen: Counter[str] = Counter()
    named = []
    for check, result in zip(checks, results, strict=True):
        name = result.metric_name if shared[result.metric_name] == 1 else check.name
        seen[name] += 1
        if seen[name] > 1:
            name = f"{name}_{seen[name]}"
        named.append(replace(result, metric_name=name))
    return named


def failed_share(check_results: list[QualityCheckResult], row_count: int) -> float:
    """The share of rows that fail the check that most rows fail.

    A failure that is not about single rows, such as a missing column or a
    total that differs, counts as all of them.
    """
    shares = [
        min(rows / row_count, 1.0) if row_count and (rows := _failed_rows(result)) else 1.0
        for result in check_results
        if not result.passed
    ]
    return max(shares, default=0.0)


def _failed_rows(result: QualityCheckResult) -> int:
    """How many rows failed, or 0 when the check does not say."""
    for key in (
        "failed_rows",
        "failure_count",
        "duplicate_count",
        "out_of_range",
        "non_match_count",
    ):
        value = (result.metadata or {}).get(key)
        if isinstance(value, int):
            return value
    return 0


def _estimate_failed_count(check_results: list[QualityCheckResult]) -> int:
    """Estimate total failed rows from check-result metadata (failed_rows,
    failure_count, duplicate_count, out_of_range, non_match_count), falling
    back to counting failed checks when no row counts are available.

    Example:
        ```python
        failed_count = _estimate_failed_count(check_results)
        # Returns: sum of detected failures across all checks
        ```

    """
    failed = [result for result in check_results if not result.passed]
    return sum(map(_failed_rows, failed)) or len(failed)


def _collect_failure_sample(check_results: list[QualityCheckResult]) -> list[dict[str, Any]]:
    """Collect sample failure rows from failed checks, capped at 20 items and
    each tagged with its producing check name.

    Example:
        ```python
        sample = _collect_failure_sample(check_results)
        # Returns: [{"check": "null_check", "row_index": 5, "column": "email"}, ...]
        ```

    """
    sample: list[dict[str, Any]] = []
    for result in check_results:
        if result.passed:
            continue
        rows = result.metadata.get("sample_rows") if result.metadata else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            sample.append({"check": result.metric_name, **row})
            if len(sample) >= 20:
                return sample
    return sample


def _contract_metadata(contract: QualityCheckContract) -> dict[str, Any]:
    """Flatten a QualityCheckContract's non-None fields into a metadata dict.

    Example:
        ```python
        contract = QualityCheckContract(
            source="phlo",
            failed_count=5,
            partition_key="2024-01-15",
        )
        metadata = _contract_metadata(contract)
        # Returns: {"source": "phlo", "failed_count": 5, "partition_key": "2024-01-15"}
        ```

    """
    metadata: dict[str, Any] = {"source": contract.source, "failed_count": contract.failed_count}
    if contract.partition_key is not None:
        metadata["partition_key"] = contract.partition_key
    if contract.total_count is not None:
        metadata["total_count"] = contract.total_count
    if contract.query_or_sql is not None:
        metadata["query_or_sql"] = contract.query_or_sql
    if contract.repro_sql is not None:
        metadata["repro_sql"] = contract.repro_sql
    if contract.sample is not None:
        metadata["sample"] = contract.sample[:20]
    return metadata


def _repro_sql(query: str) -> str:
    """Wrap a query in a LIMIT 100 subquery so it is safe for ad-hoc
    reproduction and debugging.

    Example:
        ```python
        repro = _repro_sql("SELECT * FROM large_table")
        # Returns:
        # SELECT *
        # FROM (
        # SELECT * FROM large_table
        # ) AS phlo_pandera
        # LIMIT 100
        ```

    """
    return f"SELECT *\nFROM (\n{query}\n) AS phlo_pandera\nLIMIT 100"
