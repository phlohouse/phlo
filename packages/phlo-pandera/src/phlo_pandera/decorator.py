"""
@phlo_pandera decorator for declarative quality checks.

This decorator reduces quality check boilerplate from 30-40 lines to 5-10 lines
by automatically generating Dagster asset checks from declarative quality check definitions.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from phlo.capabilities import (
    AssetCheckSpec,
    CheckResult,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.registry import check_asset_key
from phlo.contracts import SLA, Consumer, normalize_consumers, serialize_sla
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_pandera.checks import QualityCheck, QualityCheckResult
from phlo_pandera.checks_extra import SchemaCheck
from phlo_pandera.contract import PANDERA_CONTRACT_CHECK_NAME, QualityCheckContract
from phlo_pandera.decorator_helpers import (
    QueryCheckRunner,
    _build_metadata,
    _collect_failure_sample,
    _contract_metadata,
    _estimate_failed_count,
    _load_data,
    _make_emitters,
    _repro_sql,
    failed_share,
    scope_query,
    tell_apart,
)
from phlo_pandera.helpers import freshness_check_from_sla
from phlo_pandera.partitioning import PartitionScope, apply_partition_scope, get_partition_key
from phlo_pandera.severity import severity_for_pandera_contract, severity_for_quality_check

if TYPE_CHECKING:
    from collections.abc import Callable

    from phlo.capabilities.runtime import RuntimeContext

# Orchestrator loggers (such as Dagster's) reject structured keyword fields.
logger = get_logger(__name__)


def phlo_pandera(
    table: str,
    checks: list[QualityCheck],
    asset_key: str | None = None,
    blocking: bool = True,
    partition_aware: bool = True,
    warn_threshold: float = 0.0,
    partition_column: str = "_phlo_partition_date",
    rolling_window_days: int | None = 7,
    full_table: bool = False,
    description: str | None = None,
    query: str | Callable[[], str] | None = None,
    backend: str | None = None,
    owner: str | None = None,
    consumers: list[Consumer | str] | None = None,
    sla: SLA | None = None,
) -> Callable:
    """Generate Dagster asset checks from declarative quality check definitions.

    The decorated asset function is returned unchanged after its checks are
    registered; ``table`` scopes the queries and every other option tunes
    scoping (partition column, rolling window, full table), severity
    (``warn_threshold``, ``blocking``), or contract metadata (owner,
    consumers, SLA). The query defaults to ``SELECT * FROM {table}``; a function
    is called for it each time the check runs. It runs
    on the query engine named by ``backend`` (any installed ``query_engine``
    capability, or ``duckdb`` in process), or on the project's default query
    engine when ``backend`` is omitted.

    An SLA with ``freshness_column`` adds an executable freshness check.
    Legacy SLAs without a column remain metadata-only.

    """
    if sla is not None and sla.freshness_column is not None:
        freshness = freshness_check_from_sla(sla)
        assert freshness is not None
        matching = [check for check in checks if check.name == freshness.name]
        if matching and matching != [freshness]:
            raise ValueError("Freshness check conflicts with explicit SLA")
        if not matching:
            checks = [*checks, freshness]
    normalized_consumers = normalize_consumers(consumers)
    serialized_sla = serialize_sla(sla)
    contract_tags: dict[str, str] = {}
    if owner:
        contract_tags["contract_owner"] = owner
    if normalized_consumers:
        contract_tags["contract_consumers"] = ",".join(c.name for c in normalized_consumers)
    if serialized_sla:
        contract_tags["contract_sla"] = json.dumps(serialized_sla, sort_keys=True)

    def decorator(func: Callable) -> Callable:
        """Register the declared checks for this asset function and return it unchanged."""
        nonlocal asset_key, description, full_table

        # Without partition awareness there is no partition filter to apply,
        # so validation always runs against the full table.
        if not partition_aware:
            full_table = True

        # A guessed key is moved to the asset that writes ``table``, if one does.
        bind_table = table if asset_key is None else None
        if asset_key is None:
            # Extract table name from fully qualified name
            # e.g., "bronze.weather_observations" -> "weather_observations"
            table_parts = table.split(".")
            asset_key = table_parts[-1]

        # Auto-generate description if not provided
        if description is None:
            check_names = [check.name for check in checks]
            description = f"Quality checks for {table}: {', '.join(check_names[:3])}" + (
                "..." if len(check_names) > 3 else ""
            )

        # Build the SQL query
        default_query = f"SELECT * FROM {table}"
        sql_query = query or default_query

        schema_checks = [check for check in checks if isinstance(check, SchemaCheck)]
        non_schema_checks = [check for check in checks if not isinstance(check, SchemaCheck)]

        assert asset_key is not None
        asset_key_value = asset_key

        _register_schema_checks(
            schema_checks,
            func,
            sql_query,
            asset_key_value,
            full_table,
            backend,
            partition_column,
            rolling_window_days,
            table,
            contract_tags,
            blocking,
            bind_table,
        )

        _register_quality_checks(
            non_schema_checks,
            func,
            sql_query,
            asset_key_value,
            full_table,
            description,
            backend,
            partition_column,
            rolling_window_days,
            table,
            contract_tags,
            blocking,
            warn_threshold,
            bind_table,
        )

        if schema_checks or non_schema_checks:
            return func

        raise ValueError("phlo_pandera requires at least one check")

    return decorator


def _register_quality_checks(
    non_schema_checks: list[QualityCheck],
    func: Callable,
    query: str | Callable[[], str],
    asset_key_value: str,
    full_table: bool,
    description: str,
    backend: str | None,
    partition_column: str,
    rolling_window_days: int | None,
    table: str,
    contract_tags: dict[str, str],
    blocking: bool,
    warn_threshold: float,
    bind_table: str | None,
) -> None:
    if non_schema_checks:

        def quality_check_wrapper(runtime: RuntimeContext) -> CheckResult:
            """Run non-schema checks against the scoped partition, aggregating metadata."""
            sql_query = query if isinstance(query, str) else query()
            bound_key = check_asset_key(asset_key_value, bind_table)
            partition_key = get_partition_key(runtime)
            partition_key_value = str(partition_key) if partition_key else None
            emitter, telemetry = _make_emitters(
                runtime, bound_key, partition_key_value, "phlo", backend
            )
            scope = PartitionScope(
                partition_key=partition_key,
                partition_column=partition_column,
                rolling_window_days=rolling_window_days,
                full_table=full_table,
            )
            final_query = apply_partition_scope(sql_query, scope=scope)
            if partition_key and not full_table:
                logger.debug("validating_partition", partition_key=partition_key)

            try:
                final_query, scope = scope_query(runtime, sql_query, backend, scope)
                df = QueryCheckRunner(runtime, final_query, backend, non_schema_checks, scope=scope)
            except Exception as exc:
                # The run log shows only this message, so it carries the reason.
                logger.error(
                    f"quality check could not read {table}: {exc}",
                    table=table,
                    partition_key=partition_key_value,
                    backend=backend,
                    error=str(exc),
                    exc_info=True,
                )
                telemetry.emit_log(
                    name="quality.query_failed",
                    level="error",
                    payload={"error": str(exc), "table": table},
                )
                emitter.emit_result(
                    check_name=getattr(func, "__name__", "quality_check"),
                    passed=False,
                    severity="error",
                    check_type="phlo",
                    metadata={
                        "reason": "query_failed",
                        "error": str(exc),
                        "query_or_sql": final_query,
                        "table": table,
                    },
                )
                return CheckResult(
                    passed=False,
                    check_name=getattr(func, "__name__", "quality_check"),
                    asset_key=bound_key,
                    severity="error",
                    metadata={
                        "reason": "query_failed",
                        "error": str(exc),
                        "query": final_query,
                    },
                )

            checks_to_run = [
                check for check in non_schema_checks if not df.empty or check.checks_empty_data()
            ]
            if not checks_to_run:
                logger.warning("No rows returned; marking check as skipped.")
                emitter.emit_result(
                    check_name=getattr(func, "__name__", "quality_check"),
                    passed=True,
                    check_type="phlo",
                    metadata={
                        "note": "no_data",
                        "query_or_sql": final_query,
                        "table": table,
                    },
                )
                telemetry.emit_metric(
                    name="quality.rows_validated",
                    value=0,
                    unit="rows",
                    payload={"status": "no_data", "table": table},
                )
                return CheckResult(
                    passed=True,
                    check_name=getattr(func, "__name__", "quality_check"),
                    asset_key=bound_key,
                    metadata={
                        "rows_validated": 0,
                        "note": "No data available for validation",
                    },
                )

            logger.info(
                "executing_quality_checks",
                check_count=len(checks_to_run),
                row_count=len(df),
            )

            check_results: list[QualityCheckResult] = []
            all_passed = True

            for check in checks_to_run:
                try:
                    result = df.execute(check, runtime)
                    check_results.append(result)

                    if not result.passed:
                        all_passed = False
                        logger.warning(
                            f"{check.name} failed: {result.failure_message}",
                            check_name=check.name,
                            failure_message=result.failure_message,
                        )
                    else:
                        logger.info("quality_check_passed", check_name=check.name)
                except Exception as exc:
                    logger.exception(
                        "quality_check_execution_error",
                        check_name=check.name,
                        error=str(exc),
                    )
                    check_results.append(
                        QualityCheckResult(
                            passed=False,
                            metric_name=check.name,
                            metric_value=None,
                            metadata={"error": str(exc)},
                            failure_message=f"Check execution failed: {exc}",
                        )
                    )
                    all_passed = False

            check_results = tell_apart(checks_to_run, check_results)
            metadata = _build_metadata(df, check_results)
            contract = QualityCheckContract(
                source="phlo",
                partition_key=str(partition_key) if partition_key else None,
                failed_count=_estimate_failed_count(check_results),
                total_count=len(df),
                query_or_sql=final_query,
                repro_sql=_repro_sql(final_query),
                sample=_collect_failure_sample(check_results),
            )
            metadata.update(contract.to_metadata())

            passed_count = sum(1 for r in check_results if r.passed)
            failed_count = sum(1 for r in check_results if not r.passed)
            failure_fraction = failed_share(check_results, len(df))

            summary = f"{passed_count}/{len(check_results)} quality checks passed"
            if failed_count > 0:
                failed_checks = [
                    f"{r.metric_name}: {r.failure_message}" for r in check_results if not r.passed
                ]
                metadata["failures"] = "## Failed Checks\n\n" + "\n".join(
                    f"- {f}" for f in failed_checks
                )
            metadata["summary"] = summary

            severity = severity_for_quality_check(
                passed=all_passed,
                failure_fraction=failure_fraction,
                warn_threshold=warn_threshold,
                blocking=blocking,
            )
            if severity == "warn":
                logger.warning(
                    "quality_check_warning_threshold",
                    failure_fraction=failure_fraction,
                    warn_threshold=warn_threshold,
                )

            # Emit one event per individual check so the UI can render
            # per-check outcomes; the aggregate verdict is the CheckResult
            # returned below.
            severity_label = severity if not all_passed else None
            for check, result in zip(checks_to_run, check_results, strict=True):
                failed_count = _estimate_failed_count([result])
                contract = QualityCheckContract(
                    source="phlo",
                    partition_key=partition_key_value,
                    failed_count=failed_count,
                    total_count=len(df),
                    query_or_sql=final_query,
                    repro_sql=_repro_sql(final_query),
                    sample=_collect_failure_sample([result]),
                )
                event_metadata = _contract_metadata(contract)
                event_metadata["table"] = table
                if result.metric_value is not None:
                    event_metadata["metric_value"] = result.metric_value
                if result.failure_message:
                    event_metadata["failure_message"] = result.failure_message
                if result.metadata:
                    event_metadata.update(result.metadata)
                emitter.emit_result(
                    check_name=result.metric_name,
                    passed=result.passed,
                    severity=severity_label if not result.passed else None,
                    check_type=type(check).__name__,
                    metadata=event_metadata,
                )

            telemetry.emit_metric(
                name="quality.rows_validated",
                value=len(df),
                unit="rows",
                payload={"table": table},
            )
            telemetry.emit_metric(
                name="quality.checks_total",
                value=len(check_results),
                unit="checks",
                payload={"table": table},
            )
            telemetry.emit_metric(
                name="quality.checks_failed",
                value=failed_count,
                unit="checks",
                payload={"table": table},
            )
            telemetry.emit_metric(
                name="quality.failure_fraction",
                value=failure_fraction,
                unit="ratio",
                payload={"table": table},
            )

            return CheckResult(
                passed=all_passed,
                check_name=getattr(func, "__name__", "quality_check"),
                asset_key=bound_key,
                severity=severity,
                metadata=metadata,
            )

        quality_spec = AssetCheckSpec(
            name=getattr(func, "__name__", "quality_check"),
            asset_key=asset_key_value,
            fn=quality_check_wrapper,
            blocking=blocking,
            description=description,
            tags=dict(contract_tags),
            table=bind_table,
        )
        _register_check(quality_spec, func)


# The file that declared each check's function, kept with the function itself.
_DECLARED_IN: WeakKeyDictionary[Callable, str] = WeakKeyDictionary()


def _register_check(spec: AssetCheckSpec, func: Callable) -> None:
    """Register a check, unless another file's function already has its name on that table.

    The later one would take the place of the first, which would then never run.
    A module that is imported again replaces its own checks.
    """
    source = getattr(getattr(func, "__code__", None), "co_filename", None)
    if source and spec.fn is not None:
        _DECLARED_IN[spec.fn] = source
    for existing in get_capability_registry().list("check"):
        if (existing.asset_key, existing.name) != (spec.asset_key, spec.name):
            continue
        other = _DECLARED_IN.get(existing.fn) if existing.fn is not None else None
        if source and other and other != source:
            raise PhloConfigError(
                message=f"Two checks of {spec.asset_key} are named {spec.name!r}, "
                f"in {other} and {source}",
                suggestions=["Give one of the two functions another name"],
            )
    register_capability("check", spec)


def _register_schema_checks(
    schema_checks: list[SchemaCheck],
    func: Callable,
    query: str | Callable[[], str],
    asset_key_value: str,
    full_table: bool,
    backend: str | None,
    partition_column: str,
    rolling_window_days: int | None,
    table: str,
    contract_tags: dict[str, str],
    blocking: bool,
    bind_table: str | None,
) -> None:
    if schema_checks:
        # A load's own schema check has the plain name, and both must run.
        check_name = f"{PANDERA_CONTRACT_CHECK_NAME}_{getattr(func, '__name__', 'quality_check')}"

        def pandera_contract_check(runtime: RuntimeContext) -> CheckResult:
            """Run schema-based checks against the scoped partition and emit a CheckResult."""
            sql_query = query if isinstance(query, str) else query()
            bound_key = check_asset_key(asset_key_value, bind_table)
            partition_key = get_partition_key(runtime)
            partition_key_value = str(partition_key) if partition_key else None
            emitter, telemetry = _make_emitters(
                runtime, bound_key, partition_key_value, "pandera", backend
            )
            scope = PartitionScope(
                partition_key=partition_key,
                partition_column=partition_column,
                rolling_window_days=rolling_window_days,
                full_table=full_table,
            )
            final_query = apply_partition_scope(sql_query, scope=scope)
            if partition_key and not full_table:
                logger.debug("validating_partition", partition_key=partition_key)

            try:
                final_query, scope = scope_query(runtime, sql_query, backend, scope)
                df = _load_data(runtime, final_query, backend)
            except Exception as exc:
                # The run log shows only this message, so it carries the reason.
                logger.error(
                    f"quality check could not read {table}: {exc}",
                    table=table,
                    partition_key=partition_key_value,
                    backend=backend,
                    error=str(exc),
                    exc_info=True,
                )
                telemetry.emit_log(
                    name="quality.query_failed",
                    level="error",
                    payload={"error": str(exc), "table": table},
                )
                contract = QualityCheckContract(
                    source="pandera",
                    partition_key=partition_key_value,
                    failed_count=1,
                    total_count=None,
                    query_or_sql=final_query,
                    repro_sql=_repro_sql(final_query),
                    sample=[{"error": str(exc)}],
                )
                event_metadata = _contract_metadata(contract)
                event_metadata.update({"reason": "query_failed", "error": str(exc), "table": table})
                emitter.emit_result(
                    check_name=check_name,
                    passed=False,
                    severity="error",
                    check_type="pandera",
                    metadata=event_metadata,
                )
                return CheckResult(
                    passed=False,
                    check_name=check_name,
                    asset_key=bound_key,
                    severity="error",
                    metadata={
                        **contract.to_metadata(),
                        "reason": "query_failed",
                        "error": str(exc),
                    },
                )

            # An empty frame contains no violations, so the contract
            # passes; the no_data note explains why total_count is zero.
            if df.empty:
                contract = QualityCheckContract(
                    source="pandera",
                    partition_key=partition_key_value,
                    failed_count=0,
                    total_count=0,
                    query_or_sql=final_query,
                    repro_sql=_repro_sql(final_query),
                    sample=[],
                )
                event_metadata = _contract_metadata(contract)
                event_metadata["note"] = "no_data"
                event_metadata["table"] = table
                emitter.emit_result(
                    check_name=check_name,
                    passed=True,
                    check_type="pandera",
                    metadata=event_metadata,
                )
                telemetry.emit_metric(
                    name="quality.rows_validated",
                    value=0,
                    unit="rows",
                    payload={"status": "no_data", "table": table},
                )
                return CheckResult(
                    passed=True,
                    check_name=check_name,
                    asset_key=bound_key,
                    metadata={
                        **contract.to_metadata(),
                        "note": "No data available for validation",
                    },
                )

            failures: list[Any] = []
            failed_count = 0
            schema_names: list[str] = []
            all_passed = True

            for check in schema_checks:
                schema_names.append(getattr(check.schema, "__name__", str(type(check.schema))))
                result = check.execute(df, runtime)
                if not result.passed:
                    all_passed = False
                    failed_checks = int(
                        result.metadata.get("failed_checks", 0) if result.metadata else 0
                    )
                    failed_count += failed_checks
                    if result.metadata and "sample_failures" in result.metadata:
                        failures.extend(result.metadata["sample_failures"])

            contract = QualityCheckContract(
                source="pandera",
                partition_key=partition_key_value,
                failed_count=failed_count,
                total_count=len(df),
                query_or_sql=final_query,
                repro_sql=_repro_sql(final_query),
                sample=failures,
            )
            severity = severity_for_pandera_contract(passed=all_passed, blocking=blocking)
            event_metadata = _contract_metadata(contract)
            event_metadata["schemas"] = schema_names
            event_metadata["table"] = table
            emitter.emit_result(
                check_name=check_name,
                passed=all_passed,
                severity=severity,
                check_type="pandera",
                metadata=event_metadata,
            )
            telemetry.emit_metric(
                name="quality.rows_validated",
                value=len(df),
                unit="rows",
                payload={"table": table},
            )
            telemetry.emit_metric(
                name="quality.failed_count",
                value=failed_count,
                unit="checks",
                payload={"table": table},
            )
            telemetry.emit_metric(
                name="quality.schemas_checked",
                value=len(schema_names),
                unit="schemas",
                payload={"table": table},
            )
            return CheckResult(
                passed=all_passed,
                check_name=check_name,
                asset_key=bound_key,
                severity=severity,
                metadata={**contract.to_metadata(), "schemas": schema_names},
            )

        pandera_spec = AssetCheckSpec(
            name=check_name,
            asset_key=asset_key_value,
            fn=pandera_contract_check,
            blocking=blocking,
            description="Every row fits the table's description",
            tags=dict(contract_tags),
            table=bind_table,
        )
        _register_check(pandera_spec, func)


def get_quality_checks() -> list[AssetCheckSpec]:
    """List all asset check specs registered through @phlo_pandera."""
    registry = get_capability_registry()
    return registry.list("check")


def clear_quality_checks() -> None:
    """Drop all registered quality check specs; mainly useful in tests."""
    registry = get_capability_registry()
    registry.clear("check")
