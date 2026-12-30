"""Turn what an asset or check function returned into phlo's record of the run.

Shared by the orchestrator adapters that run spec functions themselves: each
result is reported to phlo's telemetry and summarised as JSON that readers
(``phlo run``, the Observatory) take from the orchestrator's own store.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import phlo.telemetry as phlo_observe
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, CheckResult, MaterializeResult
from phlo.decimals import plain_decimal
from phlo.exceptions import PhloConfigError
from phlo.load_sizes import note_load
from phlo.orchestrators.execution import failure_detail, measured_work

if TYPE_CHECKING:
    from phlo.capabilities.runtime import RuntimeContext

_FAILED_STATUSES = {"failure", "failed", "error"}


def json_safe(value: Any) -> Any:
    """``value`` as plain JSON; anything JSON has no form for becomes its text.

    Only plain containers are looked into. A provider may put another tool's
    objects in its metadata, and some of those are tuples that refuse to be
    iterated.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON has no NaN, and Postgres refuses it.
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if type(value) in (list, tuple, set, frozenset):
        return [json_safe(item) for item in value]
    return str(plain_decimal(value))


# A check that failed with one of these stops nothing, neither its run nor publishing.
NOT_BLOCKING = frozenset({"warn", "warning", "info"})


def check_severity(result: CheckResult, declared: str | None = None, *, blocking: bool) -> str:
    """How bad a check result is: what the result says, else its check, else what it blocks.

    A failure nobody gave a severity is an error, or a warning when its check
    is declared not blocking, so it does not keep a staged run from publishing.
    """
    unsaid = "info" if result.passed else "error" if blocking else "warning"
    return str(result.severity or declared or unsaid).lower()


def check_entry(
    producer: str,
    runtime: RuntimeContext,
    asset_key: str,
    name: str,
    result: CheckResult,
    severity: str,
) -> dict[str, Any]:
    """Report one check result to telemetry and return its summary entry."""
    phlo_observe.orchestrator_asset_check(
        producer,
        run_id=runtime.run_id,
        asset_key=asset_key,
        check_name=name,
        passed=result.passed,
        severity=severity,
    )
    return {
        "asset": asset_key,
        "check": name,
        "passed": result.passed,
        "severity": severity,
        "metadata": json_safe(dict(result.metadata)),
    }


def materialization_entry(
    producer: str, runtime: RuntimeContext, asset_key: str, result: MaterializeResult | None
) -> dict[str, Any]:
    """Report one write to telemetry and return its summary entry."""
    metadata = dict(result.metadata) if result is not None else {}
    rows = phlo_observe.rows_written(metadata)
    note_load(runtime, asset_key, rows)
    with phlo_observe.orchestrator_materialization(
        producer,
        run_id=runtime.run_id,
        asset_key=asset_key,
        partition_key=runtime.partition_key,
        rows=rows,
    ):
        pass
    return {
        "asset": asset_key,
        "partition": runtime.partition_key,
        "status": result.status if result is not None else None,
        "metadata": json_safe(metadata),
    }


def summarise_results(
    producer: str, spec: AssetSpec, runtime: RuntimeContext, results: Iterable[Any]
) -> tuple[dict[str, Any], list[str]]:
    """Report an asset's writes and in-band checks; return their summary and what failed.

    A result with a failed status, or a failed blocking check, is a failure. An
    asset that ran without reporting anything still counts as one write. What
    went wrong with the asset itself comes first: its checks often fail because of it.
    A blocking check that did not run is a failure too, which only counts by itself.
    """
    summary: dict[str, Any] = {"asset": spec.key, "materializations": [], "checks": []}
    failures: list[str] = []
    failed_checks: list[str] = []
    not_run: list[str] = []
    blocks = {check.name: check.blocking for check in spec.checks}
    for result in results:
        if isinstance(result, CheckResult):
            severity = check_severity(result, blocking=blocks.get(result.check_name, True))
            summary["checks"].append(
                check_entry(
                    producer,
                    runtime,
                    result.asset_key or spec.key,
                    result.check_name,
                    result,
                    severity,
                )
            )
            if not result.passed and blocks.get(result.check_name) and severity not in NOT_BLOCKING:
                if result.metadata.get("not_run"):
                    not_run.append(f"blocking check {result.check_name} did not run")
                else:
                    failed_checks.append(f"blocking check {result.check_name} failed")
        elif isinstance(result, MaterializeResult):
            if str(result.status or "").lower() in _FAILED_STATUSES:
                failures.append(
                    failure_detail(result.metadata)
                    or f"asset run reported status '{result.status}'"
                )
                continue
            summary["materializations"].append(
                materialization_entry(producer, runtime, spec.key, result)
            )
    failures += failed_checks
    # A check of an asset that was not built has nothing to say about why.
    failures = failures or not_run
    if not failures and not summary["materializations"]:
        summary["materializations"].append(materialization_entry(producer, runtime, spec.key, None))
    return summary, failures


def summarise_failed_run(
    producer: str, spec: AssetSpec, runtime: RuntimeContext, results: Iterable[Any]
) -> dict[str, Any] | None:
    """Report the checks an asset gave before its function raised, or None without any.

    Writes it reported are left out: the function did not finish, so what it
    says it wrote is not known to be there.
    """
    checks = [result for result in results if isinstance(result, CheckResult)]
    if not checks:
        return None
    blocks = {check.name: check.blocking for check in spec.checks}
    return {
        "asset": spec.key,
        "materializations": [],
        "checks": [
            check_entry(
                producer,
                runtime,
                result.asset_key or spec.key,
                result.check_name,
                result,
                check_severity(result, blocking=blocks.get(result.check_name, True)),
            )
            for result in checks
        ],
    }


def group_step_attributes(
    assets: Iterable[str],
    built: Iterable[str] | None = None,
    failed: Mapping[str, str] | None = None,
    outcomes: Mapping[str, Iterable[Any]] | None = None,
) -> dict[str, Any]:
    """What the step of a provider group records, so ``phlo why`` can answer for one asset.

    ``built`` and ``failed`` (each failed asset's reason) are known once the
    provider answered; without them the step's own outcome holds for all.
    ``outcomes`` are each asset's results, which may say how long it took.
    """
    names = sorted(assets)
    attributes: dict[str, Any] = {"step": ", ".join(names), "assets": names}
    if built is not None:
        reasons = dict(failed or {})
        attributes["asset_errors"] = reasons
        attributes["not_built"] = sorted(set(names) - set(built) - set(reasons))
    work = {
        key: took["work_ms"]
        for key, results in (outcomes or {}).items()
        if (took := measured_work(results))
    }
    if work:
        attributes["asset_work_ms"] = work
    return attributes


def checks_by_asset(
    assets: Iterable[AssetSpec], checks: Iterable[AssetCheckSpec]
) -> dict[str, list[AssetCheckSpec]]:
    """Every check of each asset: its own, then separately registered ones not already there.

    Refuses assets declared more than once, whose checks could not be told apart.
    """
    asset_list = list(assets)
    keys = [spec.key for spec in asset_list]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise PhloConfigError(message=f"Assets are declared more than once: {duplicates}")
    found: dict[str, list[AssetCheckSpec]] = {}
    for spec in asset_list:
        for check in spec.checks:
            found.setdefault(check.asset_key or spec.key, []).append(check)
    for check in checks:
        known = {existing.name for existing in found.get(check.asset_key, [])}
        if check.name not in known:
            found.setdefault(check.asset_key, []).append(check)
    return found
