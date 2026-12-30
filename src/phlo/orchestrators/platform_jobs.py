"""phlo's own periodic jobs, for the orchestrator adapters that schedule them themselves."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.backup import cron
from phlo.capabilities.alerts import AlertEvent
from phlo.config.project import load_schedules_config, project_timezone
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import due_since, freshness, with_named_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

    from phlo.capabilities.specs import AssetSpec

logger = get_logger(__name__)


def freshness_events(
    assets: Iterable[AssetSpec],
    now: datetime,
    last: Callable[[str], datetime | None],
    *,
    awake_since: datetime | None = None,
    stopped: Collection[str] = (),
) -> list[AlertEvent]:
    """Alerts for tables that are late now, or about to be.

    ``last`` maps an asset key to when it last ran (or None). An asset
    with ``freshness_hours`` gets a warning past its first number and an error
    past its second. Any other asset with a ``cron`` is late when a scheduled
    time passed ``schedules.late_after_hours`` ago and it was not loaded since.
    ``awake_since`` is when schedules began to run after a pause: the runs due
    before it get the same time from then on. Assets in ``stopped`` have a
    schedule that a person stopped.

    An event keeps its key for as long as the table stays as late as it is, so
    a caller that remembers the keys of the last look sends each one once.
    """
    events: list[AlertEvent] = []
    config = load_schedules_config()
    zone = project_timezone()
    # Read again: someone may have named a limit since the assets were loaded.
    for spec in with_named_limits(assets):
        if spec.run is None:
            continue
        window = spec.run.freshness_hours
        materialized = last(spec.key)
        when = "never" if materialized is None else materialized.isoformat(timespec="minutes")
        warning = False
        details: dict[str, Any]
        if window:
            warn_hours, fail_hours = window
            state = "stale" if materialized is None else freshness(window, None, materialized, now)
            if state == "fresh":
                continue
            warning = state == "warning"
            message = (
                f"{spec.key} should run at least every "
                f"{warn_hours if warning else fail_hours} hours"
                + (f", and counts as late after {fail_hours}" if warning else "")
                + f"; it last ran {when}."
            )
            details = {"freshness_hours": warn_hours if warning else fail_hours}
        elif spec.run.cron and spec.run.isolated_write is None and spec.key not in stopped:
            late_after = timedelta(hours=config.late_after_hours)
            if awake_since is not None and now - awake_since < late_after:
                continue
            due = due_since(cron.parse(spec.run.cron), now, zone, late_after)
            # Never loaded: the schedule may be newer than its last run.
            if materialized is None or materialized >= due:
                continue
            message = (
                f"{spec.key} runs on {spec.run.cron} ({zone.key}) and was due at "
                f"{due.astimezone(zone):%Y-%m-%d %H:%M}; it last ran "
                f"{materialized.astimezone(zone):%Y-%m-%d %H:%M}."
            )
            details = {"cron": spec.run.cron, "due": due.isoformat()}
        else:
            continue
        if warning:
            title = f"Getting old: {spec.key}"
        else:
            title = f"Freshness check failed: {spec.key}" if window else f"Late: {spec.key}"
        events.append(
            AlertEvent(
                kind="check_failed",
                key=f"freshness{'-warning' if warning else ''}:{spec.key}:{when}",
                title=title,
                message=message,
                severity="warning" if warning else "error",
                subject=spec.key,
                details=details,
            )
        )
    return events


HEARTBEAT_SECONDS = 300.0
_HEARTBEAT_TIMEOUT_SECONDS = 10.0


def heartbeat_enabled() -> bool:
    """Whether ``schedules.heartbeat`` names an address to request."""
    return load_schedules_config().heartbeat is not None


def send_heartbeat() -> None:
    """Request ``schedules.heartbeat``, so whoever watches it knows that schedules run."""
    import httpx

    from phlo.config.env import resolve_project_root
    from phlo.config.secret_references import (
        SecretReferenceError,
        expand_references,
        project_secret_lookup,
        redact,
    )

    raw = load_schedules_config().heartbeat
    if raw is None:
        return
    try:
        url = expand_references(raw, project_secret_lookup(resolve_project_root(None)))
    except SecretReferenceError as exc:
        raise PhloConfigError(
            message=f"schedules.heartbeat: {exc}",
            suggestions=[f"phlo secrets set {name}" for name in exc.missing],
        ) from exc
    try:
        httpx.get(url, timeout=_HEARTBEAT_TIMEOUT_SECONDS, follow_redirects=True).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        # The error's own text holds the whole address, which lets anyone send heartbeats.
        raise RuntimeError(
            f"schedules.heartbeat ({redact(url)}) did not answer: {type(exc).__name__}"
        ) from None


def tidy_cron() -> str | None:
    """When every table is tidied (``schedules.tidy``), or None."""
    tidy = load_schedules_config().tidy
    return tidy.cron if tidy else None


def tidy_tables() -> dict[str, Any]:
    """Tidy every table as ``phlo storage tidy`` does; fail when one could not be."""
    from phlo.storage.lake import lake_report, tidy_report

    tidy = load_schedules_config().tidy
    if tidy is None:
        return {}
    names = [row["table"] for row in lake_report(tidy.keep_days)["tables"]]
    report = tidy_report(names, keep_days=tidy.keep_days, check=False) if names else {"tables": []}
    failed = [row["table"] for row in report["tables"] if row["status"] == "failed"]
    logger.info("orchestrator_tidy_finished", tables=len(report["tables"]), failed=len(failed))
    if failed:
        raise RuntimeError("tidying failed for " + ", ".join(failed))
    return json.loads(json.dumps(report, default=str))


def enforce_retention() -> dict[str, Any]:
    """Apply every configured retention policy; fail when a table could not be processed."""
    from phlo.retention.collect import collect_policies
    from phlo.retention.enforce import run_retention

    report = run_retention(collect_policies())
    result = report.to_dict()
    logger.info("orchestrator_retention_finished", rows=report.rows, tables=len(report.outcomes))
    if report.failed:
        raise RuntimeError(
            "retention could not process every table: " + json.dumps(result, default=str)
        )
    return json.loads(json.dumps(result, default=str))
