"""Decide what is due: cron schedules, watched sources, alerts, retention and publishing.

Each decision writes its launch to the run database first and its cursor
second. A launch's id is derived from what caused it (the cron slot, the
source's change), so a worker that dies between the two records the same
launch again, which the database ignores: every slot and change runs once.

A schedule or watch whose previous launch has not ended starts nothing new.
Its cursor stays, so once that launch ends the newest slot (or the source's
newest change) runs, and slots missed meanwhile are not piled up. The days that
those slots would have loaded are: a run first loads the days missed within
``schedules.catch_up_days``, oldest first.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.backup import cron
from phlo.capabilities.alerts import AlertEvent
from phlo.config.project import load_schedules_config, project_timezone
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import (
    WATCH_LIMIT_SECONDS,
    built_before,
    missed_partition_keys,
    with_readers,
)
from phlo.orchestrators.asset_selection import resolve_selection
from phlo.orchestrators.partition_windows import scheduled_partition_key
from phlo.orchestrators.platform_jobs import (
    HEARTBEAT_SECONDS,
    enforce_retention,
    freshness_events,
    heartbeat_enabled,
    send_heartbeat,
    tidy_cron,
    tidy_tables,
)

from phlo_dbos import reporting, wap
from phlo_dbos.calls import Poll
from phlo_dbos.project import Project, plan_tick

if TYPE_CHECKING:
    from collections.abc import Callable
    from zoneinfo import ZoneInfo

    from phlo.capabilities.specs import AssetSpec

    from phlo_dbos.locks import Locks
    from phlo_dbos.store import Store

logger = get_logger(__name__)

_NAMESPACE = uuid.UUID("0d5d9d46-0f2e-4bb6-8a0e-3a5f0c1f7a52")
ALERTS_SECONDS = 60.0
# Daily, off the hour so it does not queue behind midnight ingestion runs.
RETENTION_CRON = "17 3 * * *"
# Launches publish themselves; this catches approvals and launches whose process died.
PUBLISH_SECONDS = 15.0
WAP_CLEANUP_CRON = "7 * * * *"
# When a worker had looked at every schedule and watch once, in seconds since 1970.
LOOKED_CURSOR = "looked_at_everything"
# A source that did not answer is looked at again after longer and longer, up to this.
_LONGEST_WATCH_PAUSE_SECONDS = 3600


def schedule_job(expression: str) -> str:
    """The job name of the runs a cron schedule starts."""
    return f"schedule {expression}"


def watch_job(key: str) -> str:
    """The job name of the runs a watched source starts."""
    return f"watch {key}"


def stopped_cursor(job: str) -> str:
    """The cursor that is true while someone stopped a schedule or watch."""
    return f"stopped:{job}"


def _launch_id(*parts: object) -> str:
    return uuid.uuid5(_NAMESPACE, "\0".join(str(part) for part in parts)).hex


def _scheduled(spec: AssetSpec) -> bool:
    return spec.run is not None and spec.run.isolated_write is None


@dataclass
class Schedules:
    """What the worker starts by itself for one version of the project."""

    project: Project
    store: Store
    locks: Locks
    say: Callable[[str], None]
    _crons: dict[str, tuple[cron.CronSchedule, list[str]]] = field(default_factory=dict)
    _watches: dict[str, list[str]] = field(default_factory=dict)
    _polls: dict[str, Poll] = field(default_factory=dict)
    # How many looks in a row a watched source did not answer.
    _unanswered: dict[str, int] = field(default_factory=dict)
    _next_poll: dict[str, float] = field(default_factory=dict)
    _jobs: dict[str, threading.Thread] = field(default_factory=dict)
    _next_alerts: float = 0.0
    _retention: bool = False
    _wap: bool = False
    _next_publish: float = 0.0
    _heartbeat: bool = False
    _next_heartbeat: float = 0.0
    _tidy: str | None = None
    # When this worker began, so runs that were due before get their time from here.
    _awake_since: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Whose clock the crons go by.
    _zone: ZoneInfo = field(default_factory=project_timezone)

    def __post_init__(self) -> None:
        from phlo.retention import collect_policies

        assets = list(self.project.assets.values())
        runnable = {spec.key for unit in self.project.units for spec in unit}
        for spec in assets:
            if not _scheduled(spec):
                continue
            assert spec.run is not None
            if spec.run.cron:
                try:
                    schedule = cron.parse(spec.run.cron)
                    schedule.next_instant(self._awake_since, self._zone)  # It has to have one.
                except cron.CronError as exc:
                    raise PhloConfigError(message=f"{spec.key}: {exc}") from exc
                self._crons.setdefault(schedule.expression, (schedule, []))[1].append(spec.key)
            if spec.run.watch:
                selected = [spec.key, *spec.run.watch.with_assets]
                refused = [key for key in selected if key not in runnable]
                if refused:
                    raise PhloConfigError(
                        message=f"{spec.key} watches with {', '.join(refused)}, which is not an "
                        "asset phlo can run in this project."
                    )
                self._watches[spec.key] = resolve_selection(",".join(selected), assets)
        self._retention = bool(collect_policies())
        self._wap = wap.enabled()
        self._heartbeat = heartbeat_enabled()
        self._tidy = tidy_cron()
        self._forget_old_schedules()

    def _forget_old_schedules(self) -> None:
        """Forget how far schedules came that the project no longer has.

        One that comes back later starts with its next slot, as a new one does.
        """
        for prefix in ("schedule:", "caught_up:schedule:"):
            for name in self.store.cursor_names(prefix):
                if name.removeprefix(prefix) not in self._crons:
                    self.store.drop_cursor(name)

    def describe(self) -> list[str]:
        """What will run, one line each, for the worker's log."""
        from phlo.alerts import alerts_enabled

        now = datetime.now(UTC)
        lines = [
            f"schedule {text} ({self._zone.key}), next "
            f"{schedule.next_instant(now, self._zone).astimezone(self._zone):%Y-%m-%d %H:%M}: "
            + ", ".join(keys)
            for text, (schedule, keys) in sorted(self._crons.items())
        ]
        lines += [f"watch {key}: {', '.join(keys)}" for key, keys in sorted(self._watches.items())]
        if alerts_enabled():
            lines.append("alerts: every minute")
        if self._retention:
            lines.append(f"retention: {RETENTION_CRON} ({self._zone.key})")
        if self._tidy:
            lines.append(f"tidying tables: {self._tidy} ({self._zone.key})")
        if self._heartbeat:
            lines.append(f"heartbeat: every {HEARTBEAT_SECONDS / 60:g} minutes")
        if self._wap:
            lines.append(f"putting checked data live: every {PUBLISH_SECONDS:g} seconds")
        return lines

    def jobs(self) -> list[dict[str, Any]]:
        """Each schedule and watch as the job its runs carry, for readers of the run database."""
        return [
            {"name": schedule_job(text), "cron": text, "timezone": self._zone.key, "assets": keys}
            for text, (_schedule, keys) in sorted(self._crons.items())
        ] + [
            {"name": watch_job(key), "cron": None, "timezone": None, "assets": keys}
            for key, keys in sorted(self._watches.items())
        ]

    def tick(self, now: datetime | None = None) -> None:
        """Start whatever is due at ``now`` (UTC)."""
        moment = now or datetime.now(UTC)
        for text, (schedule, keys) in self._crons.items():
            self._tick_cron(text, schedule, keys, moment)
        for key, keys in self._watches.items():
            self._tick_watch(key, keys, moment)
        if time.monotonic() >= self._next_alerts:
            self._next_alerts = time.monotonic() + ALERTS_SECONDS
            self._tick_alerts()
        if self._retention:
            slot = self._due_slot("retention", cron.parse(RETENTION_CRON), moment)
            if slot is not None and self._start_job("retention", enforce_retention):
                self.store.set_cursor("retention", slot)
        if self._tidy:
            slot = self._due_slot("tidy", cron.parse(self._tidy), moment)
            if slot is not None and self._start_job("tidying", tidy_tables):
                self.store.set_cursor("tidy", slot)
        if self._heartbeat and time.monotonic() >= self._next_heartbeat:
            self._next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
            self._start_job("heartbeat", send_heartbeat)
        if self._wap:
            self._tick_wap(moment)

    def _tick_alerts(self) -> None:
        """Look each time whether alerts are on, so that turning them on needs no restart."""
        from phlo.alerts import alerts_enabled

        try:
            on = alerts_enabled()
        except (OSError, ValueError) as exc:
            # Someone may be editing the settings right now.
            logger.warning("dbos_alerts_setting_unreadable", error=str(exc))
            return
        if on:
            self._start_job("alerts", self._send_alerts)
        elif self.store.cursor("alert_sources") is not None:
            # So that turning them on later brings news and not history.
            self.store.drop_cursor("alert_sources")
            self.store.drop_cursor("alert_stale")

    def _tick_wap(self, now: datetime) -> None:
        self._start_job(
            "staging requests", lambda: wap.take_requests(self.store, self.project, self.say)
        )
        if time.monotonic() >= self._next_publish:
            self._next_publish = time.monotonic() + PUBLISH_SECONDS
            self._start_job("publishing", self._publish_staged)
        slot = self._due_slot("wap_cleanup", cron.parse(WAP_CLEANUP_CRON), now)
        if slot is not None and self._start_job(
            "staging cleanup", lambda: wap.clean(self.store, self.locks)
        ):
            self.store.set_cursor("wap_cleanup", slot)

    def _publish_staged(self) -> None:
        cursor = self.store.cursor("wap_promotion")
        reached = wap.publish(self.store, self.locks, self.project, cursor=cursor, wait=60.0)
        if reached and reached != cursor:
            self.store.set_cursor("wap_promotion", reached)

    def looked(self) -> bool:
        """Whether each watched source answered, or took too long, since this worker began.

        One whose watch somebody stopped is not asked.
        """
        return all(
            key in self._next_poll or self.store.cursor(stopped_cursor(watch_job(key)))
            for key in self._watches
        )

    def idle(self) -> bool:
        """Whether none of phlo's own jobs is at work."""
        return not any(job.is_alive() for job in self._jobs.values())

    def close(self) -> None:
        """Stop polling."""
        for poll in self._polls.values():
            poll.abandon()
        self._polls.clear()

    # Cron

    def _due_slot(self, cursor: str, schedule: cron.CronSchedule, now: datetime) -> str | None:
        """The newest slot at or before ``now`` that has not run yet, in UTC."""
        slot = schedule.latest_instant(now, self._zone).replace(tzinfo=None).isoformat()
        last = self.store.cursor(cursor)
        if last is None:
            # First seen now: slots from before the schedule existed do not run.
            self.store.set_cursor(cursor, slot)
            return None
        return slot if slot > last else None

    def _tick_cron(
        self, text: str, schedule: cron.CronSchedule, keys: list[str], now: datetime
    ) -> None:
        source = f"schedule:{text}"
        slot = self._due_slot(source, schedule, now)
        if slot is not None and self.store.cursor(stopped_cursor(schedule_job(text))):
            # Slots of a stopped schedule are gone: it starts again from its next one.
            self.store.set_cursor(source, slot)
            return
        if slot is None or self.store.unfinished(source):
            return
        at = datetime.fromisoformat(slot).replace(tzinfo=UTC)
        newest = self._newest_day(keys, at)
        caught_up = f"caught_up:{source}"
        # Once for each new day: a day that keeps failing is tried again daily,
        # not at every run of a schedule that runs every hour.
        look_back = newest is not None and self.store.cursor(caught_up) != newest
        missed = self._missed(schedule, keys, at) if look_back else {}
        tags = {
            "phlo/trigger": "schedule",
            "phlo/schedule_name": text,
            "phlo/scheduled_for": at.isoformat(),
        }
        if self._wap:
            # A staged launch is published whole, so a missed day that fails
            # must not hold back the others. Launches of one table wait in line.
            first = built_before(
                {key for late in missed.values() for key in late},
                keys,
                list(self.project.assets.values()),
            )
            for day, late in missed.items():
                self._launch(
                    _launch_id(self.store.schema, source, slot, day),
                    [*first, *late],
                    at,
                    origin="schedule",
                    source=source,
                    job=schedule_job(text),
                    tags=tags,
                    partition=day,
                )
                first = []  # Published with the first of the days.
            missed = {}
        self._launch(
            _launch_id(self.store.schema, source, slot),
            keys,
            at,
            origin="schedule",
            source=source,
            job=schedule_job(text),
            tags=tags,
            missed=missed,
        )
        if look_back:
            self.store.set_cursor(caught_up, newest)
        self.store.set_cursor(source, slot)

    def _newest_day(self, keys: list[str], slot: datetime) -> str | None:
        """The newest day that a run at ``slot`` builds, or None when it builds no days."""
        days = (scheduled_partition_key(self.project.assets[key].partitions, slot) for key in keys)
        return max((day for day in days if day), default=None)

    def _missed(
        self, schedule: cron.CronSchedule, keys: list[str], slot: datetime
    ) -> dict[str, list[str]]:
        """The earlier days this schedule should have loaded, oldest first, and for which assets.

        With them come the tables that were built for such a day without it.
        """
        days = load_schedules_config().catch_up_days
        if not days:
            return {}
        loaded: dict[str, set[str]] = {}
        for load in self.store.loads():
            if load["partition_key"]:
                loaded.setdefault(load["asset"], set()).add(load["partition_key"])
        missed: dict[str, list[str]] = {}
        for key in keys:
            partitions = self.project.assets[key].partitions
            for day in missed_partition_keys(
                partitions, schedule, slot, self._zone, loaded.get(key, ()), days
            ):
                missed.setdefault(day, []).append(key)
        return with_readers(
            missed, list(self.project.assets.values()), lambda key: loaded.get(key, ())
        )

    def _launch(
        self,
        launch_id: str,
        keys: list[str],
        moment: datetime,
        *,
        origin: str,
        source: str,
        job: str,
        tags: dict[str, str],
        partition: str | None = None,
        missed: dict[str, list[str]] | None = None,
    ) -> None:
        def partition_for(spec: AssetSpec) -> str | None:
            if spec.partitions is None:
                return None
            return partition or scheduled_partition_key(spec.partitions, moment)

        ordered = resolve_selection(",".join(keys), list(self.project.assets.values()))
        plan = plan_tick(
            launch_id, self.project, ordered, partition_for, job=job, tags=tags, missed=missed
        )
        if self.store.add_launch(launch_id, plan, origin=origin, source=source):
            self.say(
                f"{job}: starting {', '.join(ordered)}" + (f" [{partition}]" if partition else "")
            )
            for day, late in (missed or {}).items():
                self.say(f"{job}: first {day}, which was missed: {', '.join(late)}")

    # Watches

    def _tick_watch(self, key: str, keys: list[str], now: datetime) -> None:
        """Poll a source off the main loop, so a slow one delays nothing else."""
        run = self.project.assets[key].run
        assert run is not None and run.watch is not None
        poll = self._polls.get(key)
        if poll is not None:
            if poll.done():
                del self._polls[key]
                self._unanswered.pop(key, None)
                self._next_poll[key] = time.monotonic() + run.watch.interval_seconds
                self._polled(key, keys, poll, now)
            elif time.monotonic() - poll.began >= WATCH_LIMIT_SECONDS:
                del self._polls[key]
                poll.abandon()
                self._no_answer(key, run.watch.interval_seconds)
            return
        if time.monotonic() < self._next_poll.get(key, 0.0):
            return
        if self.store.unfinished(f"watch:{key}") or self.store.cursor(
            stopped_cursor(watch_job(key))
        ):
            return
        self._polls[key] = Poll(run.watch.fn, name=f"phlo-watch-{key}")

    def _no_answer(self, key: str, interval: int) -> None:
        """Say that a source did not answer, and leave it alone for a while."""
        times = self._unanswered[key] = self._unanswered.get(key, 0) + 1
        pause = min(WATCH_LIMIT_SECONDS * 2 ** (times - 1), _LONGEST_WATCH_PAUSE_SECONDS)
        pause = max(interval, pause)
        self._next_poll[key] = time.monotonic() + pause
        message = (
            f"The source of {key} did not answer within {WATCH_LIMIT_SECONDS / 60:g} minutes, "
            f"so nothing knows whether it changed. The next look is in {pause / 60:g} minutes."
        )
        logger.warning("dbos_watch_poll_unanswered", asset_key=key, times=times)
        self.say(f"watch {key}: {message}")
        if times > 1:
            return
        alert = AlertEvent(
            kind="run_failed",
            key=f"watch:{key}:{datetime.now(UTC):%Y-%m-%dT%H:%M}",
            title=f"Source did not answer: {key}",
            message=message,
            severity="error",
            subject=key,
        )
        self._start_job(f"alert about {key}", lambda: reporting.send([alert]))

    def _polled(self, key: str, keys: list[str], poll: Poll, now: datetime) -> None:
        source = f"watch:{key}"
        if poll.error is not None:
            logger.warning("dbos_watch_poll_failed", asset_key=key, error=str(poll.error))
            self.say(f"watch {key}: could not check its source: {poll.error}")
            return
        change = poll.change
        seen = self.store.cursor(source) or {}
        if change is None or change == seen.get("change"):
            return
        count = int(seen.get("count", 0)) + 1
        # Counted, since a source may return to a state it had before.
        self._launch(
            _launch_id(self.store.schema, source, count, change),
            keys,
            now,
            origin="watch",
            source=source,
            job=watch_job(key),
            tags={"phlo/trigger": "watch", "phlo/sensor_name": watch_job(key)},
        )
        self.store.set_cursor(source, {"change": change, "count": count})

    # phlo's own jobs

    def _start_job(self, name: str, work: Callable[[], Any]) -> bool:
        """Run a job off the main loop, unless its last run is still going."""
        running = self._jobs.get(name)
        if running is not None and running.is_alive():
            return False

        def target() -> None:
            try:
                work()
            except Exception as exc:
                logger.exception("dbos_platform_job_failed", job=name)
                self.say(f"{name}: failed: {exc}")
                if name != "alerts":
                    reporting.send(
                        [
                            AlertEvent(
                                kind="run_failed",
                                key=f"job:{name}:{datetime.now(UTC):%Y-%m-%d}",
                                title=f"phlo's {name} job failed",
                                message=str(exc)[:1500],
                                severity="error",
                                subject=name,
                            )
                        ]
                    )

        self._jobs[name] = threading.Thread(target=target, name=f"phlo-{name}", daemon=True)
        self._jobs[name].start()
        return True

    def _send_alerts(self) -> None:
        """Send what alert sources report and stale assets; cursors move once they are taken."""
        from phlo.alerts import collect_source_events, deliver, deliver_waiting

        deliver_waiting()
        events, state = collect_source_events(self.store.cursor("alert_sources") or {})
        written = self.store.last_loaded()

        def last(key: str) -> datetime | None:
            moment = written.get(key)
            return None if moment is None else datetime.fromtimestamp(moment, UTC)

        late = freshness_events(
            self.project.assets.values(),
            datetime.now(UTC),
            last,
            awake_since=self._awake_since,
            stopped={
                key
                for text, (_schedule, keys) in self._crons.items()
                if self.store.cursor(stopped_cursor(schedule_job(text)))
                for key in keys
            },
        )
        # One alert per stale spell, not one a minute.
        already = set(self.store.cursor("alert_stale") or [])
        events = [*events, *(event for event in late if event.key not in already)]
        if events:
            deliver(events)
        self.store.set_cursor("alert_sources", state)
        self.store.set_cursor("alert_stale", [event.key for event in late])
