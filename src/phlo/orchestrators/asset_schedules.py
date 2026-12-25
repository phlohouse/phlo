"""What a project's schedules mean, the same for every orchestrator.

``schedules`` in phlo.yaml holds the policy; the adapters ask here which assets
the project's own schedule runs, which days a schedule missed, and when a
scheduled asset is late.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta, tzinfo

from phlo.backup import cron
from phlo.capabilities.specs import NO_SCHEDULE, AssetSpec, PartitionSpec
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key


def bind_schedules(assets: Sequence[AssetSpec], default: str | None) -> list[AssetSpec]:
    """Give ``default`` to every asset that nothing else starts.

    An asset keeps its own ``cron``. One that watches its source, or that runs
    with one that does, is started by the source's changes. ``cron="never"``
    keeps an asset out, and reads as no schedule from here on.
    """
    watched = {
        key for spec in assets if spec.run and spec.run.watch for key in spec.run.watch.with_assets
    }

    def bound(spec: AssetSpec) -> AssetSpec:
        run = spec.run
        if run is None:
            return spec
        if run.cron == NO_SCHEDULE:
            return replace(spec, run=replace(run, cron=None))
        if (
            default is None
            or run.cron
            or run.watch
            or run.isolated_write is not None
            or spec.key in watched
        ):
            return spec
        return replace(spec, run=replace(run, cron=default))

    return [bound(spec) for spec in assets]


def bind_freshness_limits(
    assets: Sequence[AssetSpec], limits: Iterable[tuple[str, int]]
) -> list[AssetSpec]:
    """Give each ``(asset key, hours)`` limit to its asset. The stricter one holds.

    An asset keeps its own ``freshness_hours`` where those are shorter. A limit
    has one number, so the asset is late from there on, without a warning before.
    """
    hours: dict[str, int] = {}
    for key, limit in limits:
        hours[key] = min(limit, hours.get(key, limit))

    def bound(spec: AssetSpec) -> AssetSpec:
        limit = hours.get(spec.key)
        if limit is None or spec.run is None:
            return spec
        warn, fail = spec.run.freshness_hours or (limit, limit)
        window = (min(warn, limit), min(fail, limit))
        return replace(spec, run=replace(spec.run, freshness_hours=window))

    return [bound(spec) for spec in assets]


def missed_partition_keys(
    partitions: PartitionSpec | None,
    schedule: cron.CronSchedule,
    slot: datetime,
    zone: tzinfo,
    loaded: Collection[str],
    days: int,
) -> list[str]:
    """The days before the one ``slot`` builds that the schedule should have loaded, oldest first.

    A day counts when the schedule had a run for it, no run loaded it, and an
    earlier day was loaded: so a machine that was off, or a run that failed, is
    made good, and a new project does not load days from before it began.
    ``days`` is how far back to look.
    """
    current = scheduled_partition_key(partitions, slot)
    if current is None or not loaded:
        return []
    first = min(loaded)
    newest = datetime.fromisoformat(current).date()
    missed = []
    for back in range(days, 0, -1):
        key = (newest - timedelta(days=back)).isoformat()
        if key <= first or key in loaded:
            continue
        interval = partition_interval(partitions, key)
        following = partition_interval(partitions, (newest - timedelta(days=back - 1)).isoformat())
        assert interval is not None and following is not None
        # The runs that build a day are those between its end and the next day's end.
        last_run = schedule.latest_instant(following.end - timedelta(minutes=1), zone)
        if last_run >= interval.end:
            missed.append(key)
    return missed


def due_since(
    schedule: cron.CronSchedule, now: datetime, zone: tzinfo, late_after: timedelta
) -> datetime:
    """The newest run that has had ``late_after`` to load its assets by ``now``."""
    return schedule.latest_instant(now - late_after, zone)
