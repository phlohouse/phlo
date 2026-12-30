"""Load the days a schedule missed (``schedules.catch_up_days``).

Dagster's cron automation builds only the latest partition, so days on which the
daemon was off, or whose run failed, would stay empty. Once for each new day this
sensor looks for them and starts one run for each, one after the other and oldest
first. Tables on the same cron that are not built by the day run once before them if
the days read them, and once more after them if they read the days. Tables on any cron
that were built for such a day without it are built again with it. A paused schedule
loads nothing here either, until it is resumed. Under
write-audit-publish the cron's own schedule launches the days instead
(:mod:`phlo_dagster.wap_schedules`), before its latest one.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import dagster as dg
from phlo.backup import cron as crons
from phlo.config.project import load_schedules_config, project_timezone
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import (
    built_before,
    daily_readers,
    missed_partition_keys,
    with_readers,
)
from phlo.orchestrators.asset_selection import reachable
from phlo.orchestrators.partition_windows import scheduled_partition_key

from phlo_dagster.pauses import paused_assets

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from phlo.capabilities.specs import AssetSpec

logger = get_logger(__name__)

CATCH_UP_SENSOR_NAME = "phlo_catch_up"
_RUN_TAG = "phlo/catch_up"


def newest_day(specs: Sequence[AssetSpec], slot: datetime) -> str | None:
    """The newest day that a run at ``slot`` builds, or None when it builds no days."""
    days = (scheduled_partition_key(spec.partitions, slot) for spec in specs)
    return max((day for day in days if day), default=None)


def missed_days(
    instance: dg.DagsterInstance,
    cron: str,
    specs: Sequence[AssetSpec],
    slot: datetime,
    assets: Sequence[AssetSpec],
) -> dict[str, list[AssetSpec]]:
    """The days before the one of ``slot`` that have no load, oldest first, and of which assets.

    With them come those of ``assets`` that were built for such a day without it.
    """
    from phlo_dagster.asset_keys import asset_key_from_string
    from phlo_dagster.load_history import loaded_partitions

    days = load_schedules_config().catch_up_days
    schedule, zone = crons.parse(cron), project_timezone()

    def loaded(key: str) -> set[str]:
        return loaded_partitions(instance, asset_key_from_string(key))

    missed: dict[str, list[str]] = {}
    for spec in specs if days else ():
        if spec.partitions is None:
            continue
        for day in missed_partition_keys(
            spec.partitions, schedule, slot, zone, loaded(spec.key), days
        ):
            missed.setdefault(day, []).append(spec.key)
    by_key = {spec.key: spec for spec in assets}
    return {
        day: [by_key[key] for key in late]
        for day, late in with_readers(missed, assets, loaded).items()
    }


def by_partitioning(late: Sequence[AssetSpec]) -> list[list[AssetSpec]]:
    """``late`` in the runs that they need: one builds assets of one partitioning."""
    apart: list[list[AssetSpec]] = []
    for spec in late:
        same = next((some for some in apart if some[0].partitions == spec.partitions), None)
        if same is None:
            apart.append([spec])
        else:
            same.append(spec)
    return apart


def _steps(
    missed: Mapping[str, list[AssetSpec]], members: Sequence[AssetSpec], assets: Sequence[AssetSpec]
) -> list[dict[str, Any]]:
    """The runs to start, in order."""
    steps: list[dict[str, Any]] = []
    for day, late in missed.items():
        steps += [
            {"day": day, "keys": sorted(spec.key for spec in some)}
            for some in by_partitioning(late)
        ]
    loaded = {spec.key for late in missed.values() for spec in late}
    if first := built_before(loaded, sorted(spec.key for spec in members), assets):
        steps.insert(0, {"day": None, "keys": first})
    upstream = {spec.key: set(spec.deps) for spec in assets}
    models = sorted(
        spec.key
        for spec in members
        if spec.partitions is None and reachable({spec.key}, upstream) & loaded
    )
    if models:
        steps.append({"day": None, "keys": models})
    return steps


def _advance(
    context: Any,
    cron: str,
    members: Sequence[AssetSpec],
    assets: Sequence[AssetSpec],
    state: dict[str, Any],
    now: datetime,
) -> tuple[dict[str, Any], dg.RunRequest | None]:
    """One look at one cron: its next state, and the run to start now."""
    from phlo_dagster.asset_keys import asset_key_from_string

    if state.get("running"):
        runs = context.instance.get_runs(filters=dg.RunsFilter(tags={_RUN_TAG: state["running"]}))
        if any(not run.is_finished for run in runs):
            return state, None
        state = {**state, "running": None}
    if not state.get("steps"):
        slot = crons.parse(cron).latest_instant(now, project_timezone())
        day = newest_day(members, slot)
        if day is None or state.get("day") == day:
            return state, None
        missed = missed_days(context.instance, cron, members, slot, assets)
        if missed:
            logger.info("dagster_missed_days_found", cron=cron, days=list(missed))
        state = {"day": day, "steps": _steps(missed, members, assets), "running": None}
        if not state["steps"]:
            return state, None
    step, *rest = state["steps"]
    name = f"{cron}|{state['day']}|{step['day'] or 'after'}|{len(rest)}"
    request = dg.RunRequest(
        run_key=name,
        asset_selection=[asset_key_from_string(key) for key in step["keys"]],
        partition_key=step["day"],
        tags={_RUN_TAG: name, "phlo/trigger": "cron"},
    )
    return {**state, "steps": rest, "running": name}, request


def build_catch_up_sensor(
    by_cron: Mapping[str, Sequence[AssetSpec]],
    assets: Sequence[AssetSpec],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dg.SensorDefinition | None:
    """The sensor for the crons with daily assets; None when there are none, or it is turned off."""
    from phlo_dagster.asset_keys import asset_key_from_string

    daily = {
        cron: list(specs)
        for cron, specs in by_cron.items()
        if any(spec.partitions is not None for spec in specs)
    }
    if not daily or not load_schedules_config().catch_up_days:
        return None

    known = {spec.key for specs in daily.values() for spec in specs}

    def evaluate(context: dg.SensorEvaluationContext) -> dg.SensorResult:
        states = json.loads(context.cursor) if context.cursor else {}
        paused = paused_assets(context.instance, context.repository_def)

        def awake(specs: Sequence[AssetSpec]) -> list[AssetSpec]:
            return [spec for spec in specs if asset_key_from_string(spec.key) not in paused]

        following: dict[str, Any] = {}
        requests = []
        for cron, specs in daily.items():
            state = states.get(cron) or {}
            members = awake(specs)
            if not members:
                # The days of a pause are missed days once the schedule runs again.
                following[cron] = state
                continue
            following[cron], request = _advance(context, cron, members, awake(assets), state, now())
            if request is not None:
                requests.append(request)
        return dg.SensorResult(run_requests=requests, cursor=json.dumps(following, sort_keys=True))

    return dg.SensorDefinition(
        name=CATCH_UP_SENSOR_NAME,
        evaluation_fn=evaluate,
        minimum_interval_seconds=30,
        asset_selection=dg.AssetSelection.assets(
            *(
                asset_key_from_string(key)
                for key in sorted(known.union(daily_readers(known, assets)))
            )
        ),
        default_status=dg.DefaultSensorStatus.RUNNING,
        description="Loads the days that a schedule missed, once for each new day.",
    )
