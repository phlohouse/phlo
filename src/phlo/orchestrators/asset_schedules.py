"""What a project's schedules mean, the same for every orchestrator.

``schedules`` in phlo.yaml holds the policy; the adapters ask here which assets
the project's own schedule runs, which days a schedule missed, and when a
scheduled asset is late.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Literal

from phlo.backup import cron
from phlo.capabilities.specs import NO_SCHEDULE, AssetSpec, PartitionSpec
from phlo.config.env import resolve_project_root
from phlo.config.project import load_schedules_config, project_timezone
from phlo.descriptions import described, project_descriptions
from phlo.orchestrators.asset_selection import reachable, resolve_selection
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key
from phlo.orchestrators.turned_off import TURNED_OFF_TAG

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

# How long one look at a watched source may take. A source that does not answer
# must not keep phlo from ever looking at it again.
WATCH_LIMIT_SECONDS = 300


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


def with_named_limits(assets: Iterable[AssetSpec]) -> list[AssetSpec]:
    """Give each asset the limit that ``descriptions/`` names for its table.

    It wins over the limits in the code, whether shorter or longer. Ask when a table
    is judged and do not keep the answer: then a limit counts at once, and the one in
    the code is back once this one is taken away. One that is turned off has none.
    """
    root = resolve_project_root()

    def bound(spec: AssetSpec) -> AssetSpec:
        if spec.run is None:
            return spec
        said = described(root, spec.metadata.get("phlo/relation"), spec.key)
        if said is not None and said.turned_off:
            return replace(spec, run=replace(spec.run, cron=None, freshness_hours=None))
        if said is None or said.freshness_hours is None:
            return spec
        window = (said.freshness_hours, said.freshness_hours)
        return replace(spec, run=replace(spec.run, freshness_hours=window))

    return [bound(spec) for spec in assets] if project_descriptions(root) else list(assets)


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


def daily_readers(keys: Iterable[str], assets: Sequence[AssetSpec]) -> list[str]:
    """The other assets loaded by the day that read ``keys``, on whichever schedule they are.

    One that is turned off keeps the days it has.
    """
    start = set(keys)
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    return [
        spec.key
        for spec in assets
        if spec.key not in start
        and spec.partitions is not None
        and spec.run is not None
        and spec.run.isolated_write is None
        and TURNED_OFF_TAG not in spec.tags
        and reachable({spec.key}, upstream) & start
    ]


def with_readers(
    missed: Mapping[str, Collection[str]],
    assets: Sequence[AssetSpec],
    loaded: Callable[[str], Collection[str]],
) -> dict[str, list[str]]:
    """``missed`` with the tables that were built for a day without what the day lacks.

    A table can be built for a day whose input failed, by a schedule or a run of its
    own. It counts as loaded, so it would keep the gap once the input is there.
    ``missed`` maps days to assets, and ``loaded`` gives the days of one asset that
    are loaded. Days come oldest first, and assets after what they read.
    """
    days_of: dict[str, Collection[str]] = {}
    found: dict[str, list[str]] = {}
    for day, late in sorted(missed.items()):
        again = []
        for key in daily_readers(late, assets):
            if key not in days_of:
                days_of[key] = loaded(key)
            if day in days_of[key]:
                again.append(key)
        found[day] = resolve_selection(",".join([*late, *again]), assets)
    return found


def built_before(
    late: Collection[str], keys: Iterable[str], assets: Sequence[AssetSpec]
) -> list[str]:
    """Which of a schedule's ``keys`` to build before the days that ``late`` assets missed.

    Those days are loaded before the schedule's own run, so tables without
    partitions that they read would still be as old as the days themselves.
    One that itself reads a table loaded by the day waits for all of them.
    """
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    read = reachable(set(late), upstream)
    return [
        key
        for key in keys
        if key in read
        and not any(by_key[up].partitions is not None for up in reachable({key}, upstream))
    ]


def due_since(
    schedule: cron.CronSchedule, now: datetime, zone: tzinfo, late_after: timedelta
) -> datetime:
    """The newest run that has had ``late_after`` to load its assets by ``now``."""
    return schedule.latest_instant(now - late_after, zone)


Freshness = Literal["fresh", "warning", "stale", "no_limit"]


def freshness(
    hours: tuple[int, int] | None, cron_text: str | None, loaded: datetime, now: datetime
) -> Freshness:
    """How a table loaded last at ``loaded`` stands at ``now``, by its own limit.

    ``hours`` is the asset's ``freshness_hours``: a warning past the first number,
    and stale past the second. Without it, a table with a schedule is stale when
    a scheduled time passed ``schedules.late_after_hours`` ago and it was not
    loaded since. A table with neither has no limit to go by.
    """
    if hours:
        warn, fail = hours
        age = now - loaded
        if age > timedelta(hours=fail):
            return "stale"
        return "warning" if age > timedelta(hours=warn) else "fresh"
    if cron_text:
        late_after = timedelta(hours=load_schedules_config().late_after_hours)
        due = due_since(cron.parse(cron_text), now, project_timezone(), late_after)
        return "fresh" if loaded >= due else "stale"
    return "no_limit"
