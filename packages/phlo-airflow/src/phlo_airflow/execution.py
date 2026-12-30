"""What an Airflow task does when it runs a phlo asset, group or check.

Each function here is the ``python_callable`` of one task. It builds the phlo
runtime context from Airflow's task context, applies phlo's run-time rules
(shared with every adapter in :mod:`phlo.orchestrators.execution`), runs the
spec's function inside phlo's run telemetry and turns the results into the
task's outcome. The XCom it returns is a JSON summary that ``phlo run``
and the Observatory read.
"""

from __future__ import annotations

from contextlib import suppress
from threading import Event
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import phlo.telemetry as phlo_observe
from phlo.capabilities.refs import is_try_ref, is_wap_ref
from phlo.capabilities.runtime import runtime_ref_from_tags
from phlo.exceptions import PhloConfigError
from phlo.hooks.step_try import step_try_scope
from phlo.logging import get_logger, setup_logging
from phlo.orchestrators.execution import (
    NonRetryableRunError,
    refuse_unapproved_publish,
    run_asset_function,
    run_group_function,
    verify_isolated_write,
    verify_private_run,
)
from phlo.orchestrators.results import (
    NOT_BLOCKING,
    check_entry,
    check_severity,
    group_step_attributes,
    summarise_failed_run,
    summarise_results,
)
from phlo.orchestrators.turned_off import still_on
from phlo.runs.capture import capture_user_output, describe_error

from phlo_airflow import alerting, descriptor, naming
from phlo_airflow.run_end import note_run_end
from phlo_airflow.runtime import AirflowRuntime

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from phlo.capabilities.specs import (
        AssetCheckSpec,
        AssetSpec,
        RunGroupSpec,
    )

logger = get_logger(__name__)

PRODUCER = "airflow"


class AssetRunFailed(RuntimeError):
    """The asset ran and reported a failure; Airflow may retry it."""


def _fail_without_retry(message: str) -> BaseException:
    """Airflow's no-retry failure, imported where tasks run."""
    from airflow.sdk.exceptions import AirflowFailException

    return AirflowFailException(message)


def _staged(runtime: AirflowRuntime) -> bool:
    """Whether this run writes to a write-audit-publish staging ref."""
    from phlo.infrastructure import load_wap_config

    return bool(
        load_wap_config().enabled
        or runtime.tags.get("phlo/wap_branch")
        or is_wap_ref(runtime.tags.get("phlo/ref"))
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

    A WAP run must belong to a verified launch (``phlo run`` prepares
    it); outside WAP, an ``approve=True`` asset is refused because its write
    would publish directly.
    """
    if verify_private_run(spec, runtime_ref_from_tags(runtime.tags)):
        return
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


def _may_still_run(members: list[AssetSpec], runtime: AirflowRuntime) -> list[AssetSpec]:
    """The assets that nobody has turned off. A private copy may have them all."""
    return members if is_try_ref(runtime_ref_from_tags(runtime.tags)) else still_on(members)


def _report(
    spec: AssetSpec, runtime: AirflowRuntime, results: Iterable[Any]
) -> tuple[dict[str, Any], list[str]]:
    """Record materializations and in-band checks; return them and what failed."""
    summary, failures = summarise_results(PRODUCER, spec, runtime, results)
    _record_checks(runtime, spec.key, summary["checks"])
    return summary, failures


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


def _collect_results(spec: AssetSpec, runtime: AirflowRuntime) -> list[Any]:
    """Run the asset; when it raises, keep the checks it reported first."""
    collected: list[Any] = []
    try:
        return run_asset_function(spec, runtime, collected=collected) or []
    except Exception:
        summary = summarise_failed_run(PRODUCER, spec, runtime, collected)
        if summary is not None:
            _record_checks(runtime, spec.key, summary["checks"])
        raise


def _record_failed_writes(runtime: AirflowRuntime, writes: list[dict[str, Any]]) -> None:
    """Keep what a failing task did write, for which Airflow records no asset event.

    The rows are in the table, so ``phlo migrate history`` has to know them.
    A staged batch is not: its rows wait on a ref that is never published.
    """
    task_instance = runtime.context.get("ti")
    if task_instance is None or not writes or _staged(runtime):
        return
    task_instance.xcom_push(
        key=naming.FAILED_WRITES_XCOM_KEY,
        value=[{"asset": write["asset"], "partition": write["partition"]} for write in writes],
    )
    for asset in sorted({write["asset"] for write in writes}):
        alerting.record_failed_write(asset)


def _record_writes(runtime: AirflowRuntime, summary: Mapping[str, Any]) -> None:
    """Put each write's metadata, partition and ref on the asset event Airflow records.

    Readers (the Observatory API) get them from Airflow's asset events, the way
    Dagster's materialization events carry them.
    """
    outlet_events = runtime.context.get("outlet_events")
    if outlet_events is None:
        return
    from airflow.sdk import Asset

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


# Set once Airflow told this process, which runs one task, to stop.
stop_asked = Event()


def _run_was_ended(runtime: AirflowRuntime) -> bool:
    """Whether someone ended the run, rather than Airflow this one process."""
    ti: Any = runtime.context.get("ti")
    # The stop can come while the task waits for an answer from Airflow. That answer
    # is then read as the one to the next question, so the first answer is not used.
    with suppress(Exception):
        ti.get_dagrun_state(runtime.dag_id, runtime.dag_run_id)
    try:
        return ti.get_dagrun_state(runtime.dag_id, runtime.dag_run_id) not in {"running", "queued"}
    except Exception:  # noqa: BLE001  # reason: unknown counts as not ended, which sends an alert
        return False


def _step(
    runtime: AirflowRuntime,
    task_id: str,
    run: Callable[[], Any],
    *,
    check: str | None = None,
    notes: Mapping[str, Any] | None = None,
) -> Any:
    """Run ``run`` inside phlo's run and step telemetry, keeping the project's output.

    ``notes`` are attributes for the step, which ``run`` may still add to.
    """
    try:
        return _observed_step(runtime, task_id, run, check, notes or {})
    except KeyboardInterrupt as stopped:
        if _run_was_ended(runtime):
            alerting.mark_cancelled(stopped)
            note_run_end(runtime.context, outcome="cancelled")
        raise
    finally:
        # Airflow ends a task's process without running atexit handlers, so
        # the step's last events (its outcome above all) are delivered here.
        phlo_observe.flush()


def _observed_step(
    runtime: AirflowRuntime,
    task_id: str,
    run: Callable[[], Any],
    check: str | None,
    notes: Mapping[str, Any],
) -> Any:
    stop_asked.clear()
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
        phlo_observe.orchestrator_step(
            PRODUCER, name=task_id, airflow_task=task_id, check=check, step=notes.get("step")
        ) as step,
        capture_user_output(),
    ):
        try:
            return run()
        except Exception as exc:
            if stop_asked.is_set():
                raise KeyboardInterrupt("Airflow stopped this task.") from exc
            # Annotating the step must never replace the error itself.
            with suppress(Exception):
                step.set(**describe_error(exc))
            raise
        finally:
            with suppress(Exception):
                step.set(**notes)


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
        _may_still_run([spec], runtime)
        _gate_run(spec, runtime)
    except PhloConfigError as refused:
        raise _fail_without_retry(str(refused)) from refused

    def execute() -> dict[str, Any]:
        try:
            results = _collect_results(spec, runtime)
        except NonRetryableRunError as refused:
            logger.warning(
                "airflow_asset_error_not_retried",
                asset_key=spec.key,
                error_type=type(refused.cause).__name__,
                run_id=runtime.run_id,
            )
            raise _fail_without_retry(str(refused)) from refused.__cause__
        summary, failures = _report(spec, runtime, results)
        if failures:
            _record_failed_writes(runtime, summary["materializations"])
            raise AssetRunFailed(f"{spec.key}: " + "; ".join(failures))
        _record_writes(runtime, summary)
        alerting.record_materialized(spec.key)
        return summary

    return _step(runtime, "materialize", execute)


def _requested_members(members: list[AssetSpec], runtime: AirflowRuntime) -> list[AssetSpec]:
    """The group's assets this DAG run builds: those its conf names, else all of them.

    ``phlo run`` and WAP batches name them, so a selection of some of a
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
        members = _may_still_run(_requested_members(members, runtime), runtime)
        for spec in members:
            _gate_run(spec, runtime)
    except (PhloConfigError, ValueError) as refused:
        raise _fail_without_retry(str(refused)) from refused
    selected = frozenset(spec.key for spec in members)
    notes = group_step_attributes(selected)

    def execute() -> dict[str, Any]:
        result = run_group_function(group, runtime, selected)
        unexpected = set(result.outcomes) - selected
        if unexpected:
            raise AssetRunFailed(
                f"Run group {group.name} returned outcomes for unselected assets: "
                f"{sorted(unexpected)}"
            )
        summaries = []
        writes: list[dict[str, Any]] = []
        failures = []
        reasons: dict[str, str] = {}
        by_key = {spec.key: spec for spec in members}
        for key, outcomes in result.outcomes.items():
            summary, problems = _report(by_key[key], runtime, outcomes)
            writes.extend(summary["materializations"])
            if problems:
                reasons[key] = "; ".join(problems)
                failures.append(f"{key}: {reasons[key]}")
            else:
                summaries.append(summary)
        if reasons or not result.error:
            built = [summary["asset"] for summary in summaries]
            notes.update(group_step_attributes(selected, built, reasons, result.outcomes))
        if result.error:
            failures.append(result.error)
        if failures:
            _record_failed_writes(runtime, writes)
            raise AssetRunFailed("; ".join(failures))
        for summary in summaries:
            _record_writes(runtime, summary)
        for spec in members:
            alerting.record_materialized(spec.key)
        return {"group": group.name, "assets": summaries}

    return _step(runtime, "materialize", execute, notes=notes)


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
        severity = check_severity(result, check.severity, blocking=check.blocking)
        entry = check_entry(
            PRODUCER, runtime, check.asset_key, result.check_name or check.name, result, severity
        )
        if candidate.get("phlo/wap_candidate"):
            entry["candidate"] = candidate["phlo/wap_candidate"]
        summary = {**entry, "checks": [entry]}
        if not result.passed:
            message = f"Check {check.name} on {check.asset_key} did not pass"
            if check.blocking and severity not in NOT_BLOCKING:
                raise _fail_without_retry(message)
            logger.warning(
                "airflow_asset_check_failed", asset_key=check.asset_key, check=check.name
            )
            alerting.check_failed(check.asset_key, check.name, runtime.run_id, message)
        return summary

    return _step(runtime, f"check:{check.name}", execute, check=check.name)
