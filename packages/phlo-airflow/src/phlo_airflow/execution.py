"""What an Airflow task does when it runs a phlo asset, group or check.

Each function here is the ``python_callable`` of one task. It builds the phlo
runtime context from Airflow's task context, applies phlo's run-time rules
(shared with every adapter in :mod:`phlo.orchestrators.execution`), runs the
spec's function inside phlo's run telemetry and turns the results into the
task's outcome. The XCom it returns is a JSON summary that ``phlo materialize``
and the Observatory read.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from types import SimpleNamespace
from typing import Any

import phlo.telemetry as phlo_observe
from phlo.hooks.step_try import step_try_scope
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    RunGroupSpec,
)
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger, setup_logging
from phlo.orchestrators.execution import (
    NonRetryableRunError,
    refuse_unapproved_publish,
    run_asset_function,
    run_group_function,
    verify_isolated_write,
)
from phlo.runs.capture import capture_user_output, user_error_location

from phlo_airflow import alerting, descriptor, naming
from phlo_airflow.runtime import AirflowRuntime

logger = get_logger(__name__)

PRODUCER = "airflow"
_FAILED_STATUSES = {"failure", "failed", "error"}


class AssetRunFailed(RuntimeError):
    """The asset ran and reported a failure; Airflow may retry it."""


def _fail_without_retry(message: str) -> BaseException:
    """Airflow's no-retry failure, imported where tasks run."""
    from airflow.sdk.exceptions import AirflowFailException

    return AirflowFailException(message)


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return json.loads(json.dumps(value, default=str))
    return value


def _rows_out(metadata: Mapping[str, Any]) -> int | None:
    for key in ("dagster/row_count", "row_count", "rows", "rows_out"):
        value = metadata.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return int(value)
    return None


def _blocking_checks(spec: AssetSpec) -> set[str]:
    return {check.name for check in spec.checks if check.blocking}


def _staged(runtime: AirflowRuntime) -> bool:
    """Whether this run writes to a Write-Audit-Publish staging ref."""
    from phlo.infrastructure import load_wap_config

    return bool(
        load_wap_config().enabled
        or runtime.tags.get("phlo/wap_branch")
        or runtime.tags.get("phlo/ref", "").startswith("pipeline-run-")
    )


def _wap_run(runtime: AirflowRuntime) -> Any:
    """The WAP launch's view of this task: its batch (physical run), tags and location."""
    from phlo.orchestrators.wap.launch import _evidence

    from phlo_airflow import wap

    # A batch's runs build the assets its launch sealed (an immutable report
    # field): the batch is the run that launch checks.
    logical_run_id = runtime.tags.get(wap.WAP_RUN_ID_TAG, "")
    report = (_evidence().read_report(logical_run_id) or {}) if logical_run_id else {}
    return SimpleNamespace(
        run_id=runtime.tags.get(wap.BATCH_TAG, ""),
        tags=dict(runtime.tags),
        location=wap.configured_location(),
        asset_selection=report.get("asset_selection"),
    )


def _gate_run(spec: AssetSpec, runtime: AirflowRuntime) -> None:
    """Apply phlo's run rules before the asset writes anything.

    A WAP run must belong to a verified launch (``phlo materialize`` prepares
    it); outside WAP, an ``approve=True`` asset is refused because its write
    would publish directly.
    """
    isolated = verify_isolated_write(spec, runtime.tags)
    if not isolated and _staged(runtime):
        from phlo.orchestrators.wap.launch import verify_wap_execution

        binding = verify_wap_execution(
            _wap_run(runtime), capability_overrides=dict(spec.capability_overrides)
        )
        sealed = binding.get("asset_selection")
        if sealed is not None and spec.key not in sealed:
            raise PhloConfigError(
                message=f"WAP run refused: {spec.key} is not one of the assets its launch sealed"
            )
    elif not isolated:
        refuse_unapproved_publish(spec)


def _failure_detail(metadata: Mapping[str, Any] | None) -> str | None:
    """Find the provider's error text in a failed result's metadata (one level deep)."""
    if not metadata:
        return None
    for value in (metadata, *(v for v in metadata.values() if isinstance(v, Mapping))):
        for key in ("error", "error_message", "message"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    return None


def _report(
    spec: AssetSpec, runtime: AirflowRuntime, results: Iterable[Any], *, asset_key: str
) -> dict[str, Any]:
    """Record materializations and in-band checks; fail on a failed status or blocking check."""
    summary: dict[str, Any] = {"asset": asset_key, "materializations": [], "checks": []}
    failures: list[str] = []
    blocking = _blocking_checks(spec)
    for result in results:
        if isinstance(result, CheckResult):
            severity = (result.severity or ("info" if result.passed else "error")).lower()
            phlo_observe.orchestrator_asset_check(
                PRODUCER,
                run_id=runtime.run_id,
                asset_key=result.asset_key or asset_key,
                check_name=result.check_name,
                passed=result.passed,
                severity=severity,
            )
            summary["checks"].append(
                {
                    "asset": result.asset_key or asset_key,
                    "check": result.check_name,
                    "passed": result.passed,
                    "severity": severity,
                    "metadata": _json_safe(dict(result.metadata)),
                }
            )
            if not result.passed and result.check_name in blocking and severity != "warn":
                failures.append(f"blocking check {result.check_name} failed")
        elif isinstance(result, MaterializeResult):
            status = str(result.status or "").lower()
            if status in _FAILED_STATUSES:
                detail = _failure_detail(result.metadata)
                failures.append(
                    f"asset run reported status '{result.status}'"
                    + (f": {detail}" if detail else "")
                )
                continue
            with phlo_observe.orchestrator_materialization(
                PRODUCER,
                run_id=runtime.run_id,
                asset_key=asset_key,
                partition_key=runtime.partition_key,
                rows=_rows_out(result.metadata),
            ):
                pass
            summary["materializations"].append(
                {
                    "asset": asset_key,
                    "partition": runtime.partition_key,
                    "status": result.status,
                    "metadata": _json_safe(dict(result.metadata)),
                }
            )
    _record_checks(runtime, asset_key, summary["checks"])
    if failures:
        raise AssetRunFailed(f"{asset_key}: " + "; ".join(failures))
    if not summary["materializations"]:
        with phlo_observe.orchestrator_materialization(
            PRODUCER,
            run_id=runtime.run_id,
            asset_key=asset_key,
            partition_key=runtime.partition_key,
        ):
            pass
        summary["materializations"].append(
            {"asset": asset_key, "partition": runtime.partition_key, "metadata": {}}
        )
    return summary


def _record_checks(runtime: AirflowRuntime, asset_key: str, checks: list[dict[str, Any]]) -> None:
    """Keep the asset's in-band check results as an XCom of this task.

    Pushed before a blocking failure fails the task, so readers (the
    Observatory API) see failed checks too: Airflow records no asset event then.
    """
    task_instance = runtime.context.get("ti")
    if task_instance is None or not checks:
        return
    task_instance.xcom_push(
        key=naming.check_results_xcom_key(asset_key),
        value=[
            {
                "check": entry["check"],
                "passed": entry["passed"],
                "severity": entry["severity"],
            }
            for entry in checks
        ],
    )


def _record_writes(runtime: AirflowRuntime, summary: Mapping[str, Any]) -> None:
    """Put each write's metadata, partition and ref on the asset event Airflow records.

    Readers (the Observatory API) get them from Airflow's asset events, the way
    Dagster's materialization events carry them.
    """
    outlet_events = runtime.context.get("outlet_events")
    if outlet_events is None:
        return
    from airflow.sdk import Asset

    from phlo.capabilities.runtime import runtime_ref_from_tags

    ref = runtime_ref_from_tags(runtime.tags)
    for write in summary.get("materializations") or []:
        key = write.get("asset")
        if not isinstance(key, str) or not key:
            continue
        event = outlet_events[Asset(name=key, uri=naming.asset_uri(key))]
        event.extra.update(
            descriptor.write_extra(
                metadata=write.get("metadata") or {},
                partition=write.get("partition"),
                ref=ref,
            )
        )


def _step(runtime: AirflowRuntime, task_id: str, run: Callable[[], Any]) -> Any:
    """Run ``run`` inside phlo's run and step telemetry, keeping the project's output."""
    try:
        return _observed_step(runtime, task_id, run)
    finally:
        # Airflow ends a task's process without running atexit handlers, so
        # the step's last events (its outcome above all) are delivered here.
        phlo_observe.flush()


def _observed_step(runtime: AirflowRuntime, task_id: str, run: Callable[[], Any]) -> Any:
    ti = runtime.context.get("ti")
    retry_number = max(0, int(getattr(ti, "try_number", 1) or 1) - 1)
    with (
        phlo_observe.orchestrator_run_scope(
            PRODUCER,
            run_id=runtime.run_id,
            job_name=runtime.dag_id,
            asset_key=runtime.asset_key,
            partition_key=runtime.partition_key,
            retry_number=retry_number,
        ),
        # A retried task reports its evidence again: not as a replay.
        step_try_scope(retry_number),
    ):
        with phlo_observe.orchestrator_step(PRODUCER, name=task_id, airflow_task=task_id) as step:
            with capture_user_output():
                try:
                    return run()
                except Exception as exc:
                    # Annotating the step must never replace the error itself.
                    with suppress(Exception):
                        step.set(**user_error_location(exc))
                    raise


def _runtime(spec: AssetSpec, resources: Mapping[str, Any], context: Any) -> AirflowRuntime:
    return AirflowRuntime(
        context=context,
        asset_key=spec.key,
        partitions=spec.partitions,
        asset_capability_overrides=dict(spec.capability_overrides),
        runtime_resources=dict(resources),
    )


def run_asset(spec: AssetSpec, resources: Mapping[str, Any], **context: Any) -> dict[str, Any]:
    """Materialize one asset as an Airflow task."""
    setup_logging(force=True)
    runtime = _runtime(spec, resources, context)
    try:
        _gate_run(spec, runtime)
    except PhloConfigError as refused:
        raise _fail_without_retry(str(refused)) from refused

    def execute() -> dict[str, Any]:
        try:
            results = run_asset_function(spec, runtime) or []
        except NonRetryableRunError as refused:
            logger.warning(
                "airflow_asset_error_not_retried",
                asset_key=spec.key,
                error_type=type(refused.cause).__name__,
                run_id=runtime.run_id,
            )
            raise _fail_without_retry(str(refused)) from refused.__cause__
        summary = _report(spec, runtime, results, asset_key=spec.key)
        _record_writes(runtime, summary)
        alerting.record_materialized(spec.key)
        return summary

    return _step(runtime, "materialize", execute)


def _requested_members(members: list[AssetSpec], runtime: AirflowRuntime) -> list[AssetSpec]:
    """The group's assets this DAG run builds: those its conf names, else all of them.

    ``phlo materialize`` and WAP batches name them, so a selection of some of a
    group's assets (one dbt model of a project) builds only those.
    """
    requested = runtime.requested_assets
    if requested is None:
        return members
    unknown = requested - {spec.key for spec in members}
    if unknown:
        raise PhloConfigError(message=f"This DAG does not build {', '.join(sorted(unknown))}")
    return [spec for spec in members if spec.key in requested]


def run_group(
    group: RunGroupSpec,
    members: list[AssetSpec],
    resources: Mapping[str, Any],
    **context: Any,
) -> dict[str, Any]:
    """Run a provider group (one source landing several assets) as one Airflow task."""
    setup_logging(force=True)
    first = members[0]
    runtime = _runtime(first, resources, context)
    runtime = AirflowRuntime(
        context=runtime.context,
        asset_key=None,
        partitions=first.partitions,
        asset_capability_overrides=dict(first.capability_overrides),
        runtime_resources=dict(resources),
        group_execution=True,
    )
    try:
        members = _requested_members(members, runtime)
        for spec in members:
            _gate_run(spec, runtime)
    except (PhloConfigError, ValueError) as refused:
        raise _fail_without_retry(str(refused)) from refused
    selected = frozenset(spec.key for spec in members)

    def execute() -> dict[str, Any]:
        result = run_group_function(group, runtime, selected)
        unexpected = set(result.outcomes) - selected
        if unexpected:
            raise AssetRunFailed(
                f"Run group {group.name} returned outcomes for unselected assets: "
                f"{sorted(unexpected)}"
            )
        summaries = []
        failures = []
        by_key = {spec.key: spec for spec in members}
        for key, outcomes in result.outcomes.items():
            try:
                summaries.append(_report(by_key[key], runtime, outcomes, asset_key=key))
            except AssetRunFailed as failed:
                failures.append(str(failed))
        if result.error:
            failures.append(result.error)
        if failures:
            raise AssetRunFailed("; ".join(failures))
        for summary in summaries:
            _record_writes(runtime, summary)
        for spec in members:
            alerting.record_materialized(spec.key)
        return {"group": group.name, "assets": summaries}

    return _step(runtime, "materialize", execute)


def run_check(
    check: AssetCheckSpec,
    spec: AssetSpec | None,
    resources: Mapping[str, Any],
    **context: Any,
) -> dict[str, Any]:
    """Run one declared asset check after its asset; a failed blocking check fails the task."""
    setup_logging(force=True)
    check_fn = check.fn
    if check_fn is None:
        raise _fail_without_retry(f"check {check.name!r} on {check.asset_key} has no function")
    runtime = AirflowRuntime(
        context=context,
        asset_key=check.asset_key,
        partitions=spec.partitions if spec is not None else None,
        asset_capability_overrides=dict(spec.capability_overrides) if spec else {},
        runtime_resources=dict(resources),
    )
    requested = runtime.requested_assets
    if requested is not None and check.asset_key not in requested:
        from airflow.sdk.exceptions import AirflowSkipException

        raise AirflowSkipException(f"{check.asset_key} was not built in this run")

    def execute() -> dict[str, Any]:
        candidate: dict[str, Any] = {}
        if _staged(runtime):
            from phlo.orchestrators.wap.launch import bind_wap_audit

            # Reads the candidate the check saw; fails if it changed meanwhile.
            with bind_wap_audit(_wap_run(runtime)) as candidate:
                result = check_fn(runtime)
        else:
            result = check_fn(runtime)
        severity = (
            result.severity or check.severity or ("info" if result.passed else "error")
        ).lower()
        phlo_observe.orchestrator_asset_check(
            PRODUCER,
            run_id=runtime.run_id,
            asset_key=check.asset_key,
            check_name=result.check_name or check.name,
            passed=result.passed,
            severity=severity,
        )
        entry: dict[str, Any] = {
            "asset": check.asset_key,
            "check": result.check_name or check.name,
            "passed": result.passed,
            "severity": severity,
            "metadata": _json_safe(dict(result.metadata)),
        }
        if candidate.get("phlo/wap_candidate"):
            entry["candidate"] = candidate["phlo/wap_candidate"]
        summary = {**entry, "checks": [entry]}
        if not result.passed:
            message = f"Check {check.name} on {check.asset_key} did not pass"
            if check.blocking and severity not in {"warn", "warning", "info"}:
                raise _fail_without_retry(message)
            logger.warning(
                "airflow_asset_check_failed", asset_key=check.asset_key, check=check.name
            )
            alerting.check_failed(check.asset_key, check.name, runtime.run_id, message)
        return summary

    return _step(runtime, f"check:{check.name}", execute)
