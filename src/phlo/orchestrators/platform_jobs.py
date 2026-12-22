"""phlo's own periodic jobs, for the orchestrator adapters that schedule them themselves."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from phlo.capabilities.alerts import AlertEvent
from phlo.capabilities.specs import AssetSpec
from phlo.logging import get_logger

logger = get_logger(__name__)


def freshness_events(
    assets: Iterable[AssetSpec], now: datetime, last: Callable[[str], datetime | None]
) -> tuple[list[AlertEvent], set[str]]:
    """Alerts for assets older than their freshness fail window, and which are stale.

    ``last`` maps an asset key to when it last materialized (or None).
    """
    events: list[AlertEvent] = []
    stale: set[str] = set()
    for spec in assets:
        window = spec.run.freshness_hours if spec.run else None
        if not window:
            continue
        warn_hours, fail_hours = window
        materialized = last(spec.key)
        age = None if materialized is None else now - materialized
        if age is not None and age <= timedelta(hours=fail_hours):
            continue
        stale.add(spec.key)
        when = "never" if materialized is None else materialized.isoformat(timespec="minutes")
        events.append(
            AlertEvent(
                kind="check_failed",
                key=f"freshness:{spec.key}:{when}",
                title=f"Freshness check failed: {spec.key}",
                message=(
                    f"{spec.key} should materialize at least every {fail_hours} hours "
                    f"(warning after {warn_hours}); it last materialized {when}."
                ),
                severity="error",
                subject=spec.key,
                details={"freshness_hours": fail_hours},
            )
        )
    return events, stale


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
