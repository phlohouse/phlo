"""What one step does: build a unit's assets, or run one check.

phlo's run-time rules come from :mod:`phlo.orchestrators.execution`, as on
every orchestrator. A step returns a JSON summary, which DBOS checkpoints, and
raises :class:`~phlo_dbos.calls.StepFailed` when it fails.
"""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING, Any

import phlo.telemetry as phlo_observe
from phlo.capabilities.refs import is_try_ref, is_wap_ref
from phlo.capabilities.runtime import runtime_ref_from_tags
from phlo.exceptions import PhloConfigError
from phlo.hooks.step_try import step_try_scope
from phlo.logging import get_logger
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

from phlo_dbos import wap
from phlo_dbos.calls import GroupFailed, LaunchStopped, StepFailed, stoppable
from phlo_dbos.runtime import DbosRuntime

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from phlo.capabilities.specs import AssetSpec

    from phlo_dbos.project import Project

logger = get_logger(__name__)

PRODUCER = "dbos"


def _runtime(
    project: Project,
    plan: Mapping[str, Any],
    run: Mapping[str, Any],
    unit: Mapping[str, Any],
    asset: str,
    attempt: int,
    *,
    group: bool = False,
) -> DbosRuntime:
    spec = project.assets[asset]
    return DbosRuntime(
        run=run["run_id"],
        job_name=plan["job"],
        asset_key=None if group else asset,
        partition=unit["partition"],
        launch_tags=dict(plan["tags"]),
        attempt=attempt,
        partitions=spec.partitions,
        asset_capability_overrides=dict(spec.capability_overrides),
        runtime_resources=dict(project.resources),
        group_execution=group,
    )


def _observed(
    runtime: DbosRuntime,
    unit: Mapping[str, Any],
    name: str,
    work: Callable[[], Any],
    *,
    check: str | None = None,
    notes: Mapping[str, Any] | None = None,
) -> Any:
    """Run ``work`` inside phlo's run and step telemetry, keeping the project's output.

    ``notes`` are attributes for the step, which ``work`` may still add to.
    """
    retry = runtime.attempt - 1
    try:
        with (
            phlo_observe.orchestrator_run_scope(
                PRODUCER,
                run_id=runtime.run_id,
                job_name=runtime.job_name,
                asset_key=runtime.asset_key,
                partition_key=runtime.partition_key,
                retry_number=retry,
            ),
            # A step tried again reports its evidence again: not as a replay.
            step_try_scope(retry),
            phlo_observe.orchestrator_step(
                PRODUCER, name=name, step=", ".join(sorted(unit["assets"])), check=check
            ) as step,
            capture_user_output(),
        ):
            try:
                return stoppable(work)
            except Exception as error:
                # Annotating the step must never replace the error itself.
                with suppress(Exception):
                    step.set(**describe_error(error))
                    if isinstance(error, LaunchStopped):
                        step.set(stopped=True)
                raise
            finally:
                with suppress(Exception):
                    step.set(**(notes or {}))
    except StepFailed:
        raise
    except (NonRetryableRunError, PhloConfigError) as refused:
        raise StepFailed(str(refused), retryable=False) from refused
    except Exception as error:
        # What a library wrapped it in (a load id, a pipeline step) says less than the cause.
        told = describe_error(error)
        kind = told.get("error_type", type(error).__name__)
        raise StepFailed(f"{kind}: {told.get('error_message', error)}") from error
    finally:
        phlo_observe.flush()


class CheckFailed(StepFailed):
    """A blocking check did not pass: its step fails, with the entry as its result."""

    def __init__(self, entry: dict[str, Any], message: str) -> None:
        super().__init__(message, retryable=False)
        self.entry = entry


def _specs(project: Project, unit: Mapping[str, Any]) -> list[AssetSpec]:
    missing = [key for key in unit["assets"] if key not in project.assets]
    if missing:
        raise StepFailed(
            f"{', '.join(missing)} is no longer in the project, which changed after this "
            "launch was planned",
            retryable=False,
        )
    return [project.assets[key] for key in unit["assets"]]


def is_staged(tags: Mapping[str, str]) -> bool:
    """Whether what runs with these tags writes to a write-audit-publish staging ref."""
    return wap.enabled() or bool(tags.get("phlo/wap_branch")) or is_wap_ref(tags.get("phlo/ref"))


def _may_write(launch_id: str, plan: Mapping[str, Any], spec: AssetSpec, staged: bool) -> None:
    """Apply phlo's run rules before an asset writes anything.

    A staged launch must be the one its staging ref was prepared for; outside
    write-audit-publish an ``approve=True`` asset would publish directly.
    """
    if verify_private_run(spec, runtime_ref_from_tags(plan["tags"])):
        return
    if verify_isolated_write(spec, plan["tags"]):
        return
    if staged:
        wap.verify(launch_id, plan, spec.key, spec.capability_overrides)
    else:
        refuse_unapproved_publish(spec)


def materialize(
    launch_id: str,
    project: Project,
    plan: Mapping[str, Any],
    run: Mapping[str, Any],
    unit: Mapping[str, Any],
    attempt: int,
) -> list[dict[str, Any]]:
    """Build a unit's assets and return a summary of each one that was built.

    A group may leave out assets, which are then skipped. When some of a
    group's assets fail, :class:`~phlo_dbos.calls.GroupFailed` says which.
    """
    specs = _specs(project, unit)
    runtime = _runtime(project, plan, run, unit, specs[0].key, attempt, group=unit["group"])
    notes = group_step_attributes(unit["assets"]) if unit["group"] else {}
    before_failure: list[dict[str, Any]] = []

    def run_one(spec: AssetSpec) -> list[Any]:
        collected: list[Any] = []
        try:
            return run_asset_function(spec, runtime, collected=collected) or []
        except Exception:
            summary = summarise_failed_run(PRODUCER, spec, runtime, collected)
            if summary is not None:
                before_failure.append(summary)
            raise

    def work() -> list[dict[str, Any]]:
        staged = is_staged(runtime.tags)
        may_run = specs if is_try_ref(runtime_ref_from_tags(runtime.tags)) else still_on(specs)
        for spec in may_run:
            _may_write(launch_id, plan, spec, staged)
        if unit["group"]:
            group = project.group_of(unit["assets"])
            selected = frozenset(spec.key for spec in may_run)
            built = run_group_function(group, runtime, selected)
            unexpected = set(built.outcomes) - selected
            if unexpected:
                raise StepFailed(
                    f"Run group {group.name} returned outcomes for unselected assets: "
                    f"{sorted(unexpected)}"
                )
            outcomes = dict(built.outcomes)
            group_error = [built.error] if built.error else []
        else:
            outcomes = {specs[0].key: run_one(specs[0])}
            group_error = []
        summaries: list[dict[str, Any]] = []
        failures: list[str] = []
        reasons: dict[str, str] = {}
        reported: list[dict[str, Any]] = []
        for key, results in outcomes.items():
            summary, failed = summarise_results(PRODUCER, project.assets[key], runtime, results)
            if failed:
                reasons[key] = "\n".join(failed)
                reported.append(summary)
                failures += [f"{key}: {failure}" for failure in failed]
            else:
                summaries.append(summary)
        if unit["group"] and (reasons or not group_error):
            built_keys = [summary["asset"] for summary in summaries]
            notes.update(group_step_attributes(unit["assets"], built_keys, reasons, outcomes))
        # Which asset failed first; the group's own error may be a whole tool's output.
        failures += group_error
        if failures:
            message = "\n".join(failures)
            error = (
                GroupFailed.of(message, summaries, reasons)
                if reasons and unit["group"]
                else StepFailed(message)
            )
            error.reported = reported
            raise error
        return summaries

    try:
        return _observed(runtime, unit, "materialize", work, notes=notes)
    except StepFailed as failed:
        failed.reported = failed.reported or before_failure
        raise


def run_check(
    launch_id: str,
    project: Project,
    plan: Mapping[str, Any],
    run: Mapping[str, Any],
    unit: Mapping[str, Any],
    check: Mapping[str, str],
    attempt: int,
) -> dict[str, Any]:
    """Run one declared check; its entry says whether it passed and whether it blocks."""
    asset, name = check["asset"], check["name"]
    _specs(project, unit)
    spec = next((c for c in project.checks.get(asset, []) if c.name == name), None)
    if spec is None or spec.fn is None:
        raise StepFailed(
            f"Check {name} on {asset} is no longer in the project, which changed after this "
            "launch was planned",
            retryable=False,
        )
    runtime = _runtime(project, plan, run, unit, asset, attempt)
    check_function = spec.fn

    def work() -> dict[str, Any]:
        candidate: dict[str, Any] = {}
        if is_staged(runtime.tags):
            from phlo.orchestrators.wap.launch import bind_wap_audit

            # What the check read is what may be published; it fails if that changed meanwhile.
            with bind_wap_audit(wap.staged_run(launch_id, plan)) as candidate:
                result = check_function(runtime)
        else:
            result = check_function(runtime)
        severity = check_severity(result, spec.severity, blocking=spec.blocking)
        entry = check_entry(PRODUCER, runtime, asset, result.check_name or name, result, severity)
        entry["blocking"] = spec.blocking
        if candidate.get("phlo/wap_candidate"):
            entry["candidate"] = candidate["phlo/wap_candidate"]
        entry["blocked"] = not result.passed and spec.blocking and severity not in NOT_BLOCKING
        if entry["blocked"]:
            raise CheckFailed(entry, f"Check {name} on {asset} did not pass")
        return entry

    try:
        return _observed(runtime, unit, f"check:{name}", work, check=name)
    except CheckFailed as blocked:
        return blocked.entry
