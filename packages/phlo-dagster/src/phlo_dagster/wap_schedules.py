"""Run ``cron`` and ``watch`` assets unattended when write-audit-publish is on.

A WAP run must be prepared before Dagster starts it: a staging ref, a sealed
launch manifest naming its assets, a journal claim and the routing tags.
Dagster's own automation sensors and ``RunRequest`` start runs that have none
of these, so under WAP each schedule and watch sensor prepares the launch
itself and submits it through the same GraphQL path as ``phlo run``.

- Assets that share a ``cron`` form one schedule; at each tick it launches
  them as one WAP run, so a scheduled refresh publishes as one commit. The
  partitioned ones build the latest partition at the tick and unpartitioned
  ones are rebuilt whole. Only assets with a different partitioning on the
  same cron get a schedule of their own.
- A watched asset launches itself and its ``with_assets`` as one WAP run per
  distinct change key, building the latest partition of any partitioned one.

Each launch has a logical run ID derived from its trigger (the schedule and
tick, or the watch and change key), so a retried tick or a change seen twice
never launches a second run. The schedule or sensor is recorded as the
publication's author.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dagster as dg
from phlo.capabilities.specs import AssetSpec
from phlo.config.project import project_timezone
from phlo.logging import get_logger

logger = get_logger(__name__)

WAP_SCHEDULE_PREFIX = "phlo_wap_cron_"
SCHEDULE_NAME_TAG = "phlo/schedule_name"
SENSOR_NAME_TAG = "phlo/sensor_name"
TRIGGER_TAG = "phlo/trigger"
# How often a launch that Dagster refused is made again (its code location may
# just be reloading). The queued-launch sensor tries every 30 seconds.
LAUNCH_ATTEMPTS = 5


@dataclass(frozen=True)
class WapTrigger:
    """What started an unattended WAP launch, for its identity and author."""

    kind: str  # "cron", "watch" or "request" (asked for through the API)
    name: str  # the schedule or sensor name, or who asked
    occurrence: str  # the tick time, change key or request ID
    attempt: int = 1  # above 1 when Dagster refused the launches before it

    @property
    def logical_run_id(self) -> str:
        from phlo.orchestrators.wap.serial import queued_launch_id

        occurrence = self.occurrence if self.attempt == 1 else f"{self.occurrence}#{self.attempt}"
        return queued_launch_id(self.kind, self.name, occurrence)

    @property
    def tags(self) -> dict[str, str]:
        name_tag = {"cron": SCHEDULE_NAME_TAG, "watch": SENSOR_NAME_TAG}.get(self.kind)
        # A requested launch names who asked in the tags it was queued with.
        return {**({name_tag: self.name} if name_tag else {}), TRIGGER_TAG: self.kind}


def _project_root() -> Path:
    from phlo.config.process import get_process_settings

    return Path(get_process_settings().get("PHLO_PROJECT_PATH", "."))


class DagsterUnavailable(RuntimeError):
    """The webserver does not answer; nothing was prepared and the launch stays queued."""


def _latest_attempt(trigger: WapTrigger, evidence: Any) -> tuple[WapTrigger, dict[str, Any] | None]:
    """The attempt of a trigger that counts now, and its report when it has one.

    A schedule or watch whose launch Dagster refused goes on to the next
    attempt, which has a report and staging branch of its own.
    """
    report = evidence.read_report(trigger.logical_run_id)
    while (
        trigger.kind in {"cron", "watch"}
        and trigger.attempt < LAUNCH_ATTEMPTS
        and report is not None
        and report.get("status") == "launch_rejected"
        and report.get("failure_reason") == "launch_rejected"
    ):
        trigger = replace(trigger, attempt=trigger.attempt + 1)
        report = evidence.read_report(trigger.logical_run_id)
    return trigger, report


def launch_unattended_wap(
    trigger: WapTrigger,
    asset_keys: Sequence[str],
    partition_key: str | None,
    partitioned_keys: Sequence[str] | None = None,
    extra_tags: dict[str, str] | None = None,
    environment: str | None = None,
) -> str:
    """Prepare and submit one WAP launch for a schedule tick, a watched change or a request.

    ``partitioned_keys`` are the assets that build ``partition_key`` (all of
    ``asset_keys`` when omitted and a partition is given); the rest are
    unpartitioned and rebuilt whole in the same run.

    A launch whose assets an earlier run is still writing waits in the
    project's launch queue (``phlo.orchestrators.wap.serial``) and is started
    by the queued-launch sensor once that run settles. Returns what happened,
    for the tick's log. Raises when the launch could not be prepared or
    submitted, so Dagster records a failed tick. A launch that Dagster's
    webserver did not answer, or that it refused, goes back to the queue: a
    tick or a change is not lost because the webserver was restarting.
    """
    from phlo.infrastructure import load_wap_config
    from phlo.orchestrators.wap.serial import WapLaunchQueue
    from phlo.wap_evidence import WapEvidence

    if partitioned_keys is None:
        partitioned_keys = tuple(asset_keys) if partition_key else ()
    config = load_wap_config()
    evidence = WapEvidence(_project_root())
    trigger, existing = _latest_attempt(trigger, evidence)
    logical_run_id = trigger.logical_run_id
    queue = WapLaunchQueue(_project_root())
    if existing is not None:
        queue.dequeue(logical_run_id)
        return f"WAP run {logical_run_id} was already launched ({existing.get('status')})"
    # Runs that write the same table cannot both publish, so this launch waits
    # behind earlier runs of its assets; the queued-launch sensor starts it.
    queued = _enqueue(queue, trigger, asset_keys, partition_key, partitioned_keys)
    if queued.logical_run_id != logical_run_id:
        return (
            f"WAP run {queued.logical_run_id} is already waiting to build the same assets"
            + (f" and partition {partition_key}" if partition_key else "")
            + "; this trigger joins it."
        )
    blockers = queue.blockers(logical_run_id)
    if blockers:
        return _waits_for(logical_run_id, blockers)
    # The trigger that queued this launch and the queued-launch sensor may
    # both find it ready now; only the one holding the claim launches it.
    with queue.claim(logical_run_id) as claimed:
        if not claimed:
            return f"WAP run {logical_run_id} is being launched by another evaluation."
        existing = evidence.read_report(logical_run_id)
        if existing is not None:
            queue.dequeue(logical_run_id)
            return f"WAP run {logical_run_id} was already launched ({existing.get('status')})"
        try:
            dagster_url, access_token = _dagster_endpoint(config, logical_run_id)
            blockers = queue.start(queued)
            if blockers:
                return _waits_for(logical_run_id, blockers)
            message = _submit_unattended_wap(
                queue,
                config,
                dagster_url,
                access_token,
                trigger,
                asset_keys,
                partition_key,
                partitioned_keys,
                extra_tags,
                environment,
            )
        except DagsterUnavailable:
            raise
        except Exception as exc:
            from phlo.orchestrators.wap.serial import (
                REQUESTED_LAUNCH_KIND,
                record_failed_request,
            )

            queue.dequeue(logical_run_id)
            if trigger.kind == REQUESTED_LAUNCH_KIND:
                record_failed_request(logical_run_id, exc)
            again, report = _latest_attempt(trigger, evidence)
            if again != trigger and report is None:
                _enqueue(queue, again, asset_keys, partition_key, partitioned_keys)
            raise
        queue.dequeue(logical_run_id)
        return message


def _waits_for(logical_run_id: str, blockers: Sequence[str]) -> str:
    return f"WAP run {logical_run_id} waits for earlier runs of its assets to settle: " + ", ".join(
        blockers
    )


def _enqueue(
    queue: Any,
    trigger: WapTrigger,
    asset_keys: Sequence[str],
    partition_key: str | None,
    partitioned_keys: Sequence[str],
) -> Any:
    return queue.enqueue(
        trigger.logical_run_id,
        asset_keys,
        {
            "kind": trigger.kind,
            "name": trigger.name,
            "occurrence": trigger.occurrence,
            "attempt": trigger.attempt,
            "partition_key": partition_key,
            "partitioned_keys": sorted(partitioned_keys),
        },
        build=partition_key,
    )


def _dagster_endpoint(config: Any, logical_run_id: str) -> tuple[str, str | None]:
    """Where to submit the launch; raises when Dagster's webserver does not answer there."""
    from phlo_dagster.operations import dagster_answers
    from phlo_dagster.settings import get_process_settings
    from phlo_dagster.wap_endpoint import resolve_wap_access_token, resolve_wap_dagster_url

    dagster_url = resolve_wap_dagster_url(config)
    access_token = resolve_wap_access_token(
        config, dagster_url, get_process_settings().phlo_dagster_access_token
    )
    if not dagster_answers(dagster_url):
        raise DagsterUnavailable(
            f"Dagster's webserver does not answer at {dagster_url}. WAP run {logical_run_id} "
            "stays in line and starts once it does."
        )
    return dagster_url, access_token


def _submit_unattended_wap(
    queue: Any,
    config: Any,
    dagster_url: str,
    access_token: str | None,
    trigger: WapTrigger,
    asset_keys: Sequence[str],
    partition_key: str | None,
    partitioned_keys: Sequence[str],
    extra_tags: dict[str, str] | None = None,
    environment: str | None = None,
) -> str:
    from phlo.operations.journal_store import FileOperationJournalStore
    from phlo.orchestrators.wap.context import WapPartitioning
    from phlo.orchestrators.wap.launch import prepare_wap_launch

    from phlo_dagster.wap_launch import submit_wap_launch

    logical_run_id = trigger.logical_run_id
    launch = prepare_wap_launch(
        logical_run_id=logical_run_id,
        asset_selection=asset_keys,
        **({"environment": environment} if environment else {}),
        partitioning=WapPartitioning(partition_key, tuple(partitioned_keys)),
    )
    queue.confirm_start(logical_run_id)
    run_id = asyncio.run(
        submit_wap_launch(
            launch,
            config=config,
            dagster_url=dagster_url,
            access_token=access_token,
            partition_key=partition_key,
            extra_tags={**(extra_tags or {}), **trigger.tags},
            # The same journal the CLI's in-stack launcher keeps.
            journal_store=FileOperationJournalStore(
                _project_root() / ".phlo" / "operations-journal"
            ),
        )
    )
    logger.info(
        "wap_unattended_launch_submitted",
        trigger=trigger.kind,
        trigger_name=trigger.name,
        logical_run_id=logical_run_id,
        run_id=run_id,
        asset_count=len(asset_keys),
        partition_key=partition_key,
    )
    return (
        f"Launched WAP run {logical_run_id} (Dagster run {run_id}) for "
        f"{', '.join(asset_keys)}" + (f", partition {partition_key}" if partition_key else "")
    )


def _wap_enabled() -> bool:
    from phlo.infrastructure import load_wap_config

    return bool(load_wap_config().enabled)


def _latest_partition(partitions_def: Any, at: datetime) -> str | None:
    """The partition a tick at ``at`` builds: the latest one that exists then."""
    if partitions_def is None:
        return None
    with dg.partition_loading_context(effective_dt=at):
        return partitions_def.get_last_partition_key()


def _launch_missed_days(
    context: dg.ScheduleEvaluationContext,
    name: str,
    cron: str,
    daily: Sequence[AssetSpec],
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    tick: datetime,
) -> None:
    """Launch each missed day; one that cannot be launched does not stop the tick's own run.

    The first one also builds the schedule's ``keys`` that the missed ones read.
    """
    from phlo.orchestrators.asset_schedules import built_before

    from phlo_dagster.catch_up import by_partitioning, missed_days, newest_day

    if not daily:
        return
    newest = newest_day(daily, tick)
    missed = missed_days(context.instance, cron, daily, tick, assets)
    first = built_before({spec.key for late in missed.values() for spec in late}, keys, assets)
    for day, late in missed.items():
        for number, some in enumerate(by_partitioning(late)):
            # Named after the tick's day, so a day that keeps failing is tried once daily.
            occurrence = f"{newest}:missed:{day}" + (f":{number}" if number else "")
            late_keys = [spec.key for spec in some]
            try:
                context.log.info(
                    launch_unattended_wap(
                        WapTrigger("cron", name, occurrence), [*first, *late_keys], day, late_keys
                    )
                )
                first = []
            except Exception as exc:  # reason: today's data matters more than a missed day's
                logger.exception("wap_missed_day_failed", schedule=name, day=day)
                context.log.error(f"The missed day {day} could not be launched: {exc}")
                break  # What reads the day must not go before it.


def build_wap_cron_schedule(
    cron: str,
    asset_keys: Sequence[dg.AssetKey],
    partitions_def: Any,
    partitioned_keys: Sequence[dg.AssetKey] | None = None,
    daily: Sequence[AssetSpec] = (),
    assets: Sequence[AssetSpec] = (),
) -> dg.ScheduleDefinition:
    """One schedule that launches ``asset_keys`` as one WAP run at each tick.

    Days of the ``daily`` assets that earlier ticks missed are launched first, each
    as a run of its own, and the tick's run waits in line behind them.

    ``partitioned_keys`` (all of ``asset_keys`` when omitted and
    ``partitions_def`` is set) build the latest partition of
    ``partitions_def`` at the tick; the rest are rebuilt whole. ``assets`` are
    all of the project's, which say what reads what.
    """
    keys = sorted(key.to_user_string() for key in asset_keys)
    partitioned = (
        ()
        if partitions_def is None
        else tuple(sorted(key.to_user_string() for key in (partitioned_keys or asset_keys)))
    )
    timezone = project_timezone().key
    digest = hashlib.sha256("\n".join([cron, *keys]).encode()).hexdigest()[:10]
    name = f"{WAP_SCHEDULE_PREFIX}{digest}"

    def execution_fn(context: dg.ScheduleEvaluationContext):
        if not _wap_enabled():
            return dg.SkipReason("WAP is disabled; the automation sensor runs these assets.")
        tick = context.scheduled_execution_time
        if tick is None:
            return dg.SkipReason("No scheduled time for this evaluation.")
        trigger = WapTrigger("cron", name, tick.isoformat())
        partition = _latest_partition(partitions_def, tick)
        if partitioned and partition is None:
            return dg.SkipReason(f"No partition of {', '.join(partitioned)} exists at {tick}.")
        _launch_missed_days(context, name, cron, daily, keys, assets or daily, tick)
        message = launch_unattended_wap(trigger, keys, partition, partitioned)
        context.log.info(message)
        return dg.SkipReason(message)

    return dg.ScheduleDefinition(
        name=name,
        cron_schedule=cron,
        execution_timezone=timezone,
        target=dg.AssetSelection.assets(*asset_keys),
        execution_fn=execution_fn,
        default_status=dg.DefaultScheduleStatus.RUNNING,
        description=f"Runs {', '.join(keys)} on {cron} ({timezone}) as one WAP run.",
    )


def wap_watch_evaluation(
    sensor_name: str,
    change_key_fn: Callable[[], str | None],
    asset_keys: Sequence[str],
    partitions_def: Any = None,
    partitioned_keys: Sequence[str] = (),
) -> Callable[[dg.SensorEvaluationContext], Any]:
    """A watch sensor's evaluation under WAP: one WAP run per distinct change key.

    ``partitioned_keys`` build the latest partition of ``partitions_def`` when
    the change is seen; the other assets are rebuilt whole.
    """

    def evaluate(context: dg.SensorEvaluationContext):
        change_key = change_key_fn()
        if change_key is None:
            return dg.SkipReason("No changes since the last run.")
        partition = (
            _latest_partition(partitions_def, datetime.now(UTC)) if partitioned_keys else None
        )
        if partitioned_keys and partition is None:
            return dg.SkipReason(f"No partition of {', '.join(partitioned_keys)} exists yet.")
        message = launch_unattended_wap(
            WapTrigger("watch", sensor_name, change_key),
            asset_keys,
            partition,
            partitioned_keys,
        )
        context.log.info(message)
        return dg.SkipReason(message)

    return evaluate


QUEUED_LAUNCH_SENSOR = "phlo_wap_queued_launches"


def _start_queued_launches(context: dg.SensorEvaluationContext) -> Any:
    from phlo.orchestrators.wap.serial import WapLaunchQueue, drop_stale_launches

    if not _wap_enabled():
        return dg.SkipReason("WAP is disabled.")
    queue = WapLaunchQueue(_project_root())
    drop_stale_launches(queue)
    messages = []
    line = queue.line()
    for queued in line.queued:
        launch = queued.launch
        if "kind" not in launch:
            # A launch a person is waiting on (phlo run, a backfill
            # partition): their command launches it, not this sensor.
            continue
        if line.blockers(queued):
            # Waiting behind live runs is not abandonment (a long backfill).
            queue.keep_waiting(queued.logical_run_id)
            continue
        trigger = WapTrigger(
            str(launch["kind"]),
            str(launch["name"]),
            str(launch["occurrence"]),
            int(launch.get("attempt") or 1),
        )
        if trigger.logical_run_id != queued.logical_run_id:
            logger.warning("wap_queued_launch_invalid", logical_run_id=queued.logical_run_id)
            queue.dequeue(queued.logical_run_id)
            continue
        try:
            message = launch_unattended_wap(
                trigger,
                list(queued.assets),
                launch.get("partition_key"),
                list(launch.get("partitioned_keys") or ()),
                {str(k): str(v) for k, v in (launch.get("tags") or {}).items()},
                launch.get("environment"),
            )
        except Exception as exc:  # one failed launch must not stop the others
            message = f"Queued WAP run {queued.logical_run_id} failed to launch: {exc}"
            logger.exception("wap_queued_launch_failed", logical_run_id=queued.logical_run_id)
        context.log.info(message)
        messages.append(message)
    return dg.SkipReason("; ".join(messages) or "No queued WAP launch is ready.")


def build_wap_queued_launch_sensor() -> dg.SensorDefinition:
    """The sensor that starts queued unattended WAP launches once they may run."""
    return dg.SensorDefinition(
        name=QUEUED_LAUNCH_SENSOR,
        evaluation_fn=_start_queued_launches,
        minimum_interval_seconds=30,
        default_status=dg.DefaultSensorStatus.RUNNING,
        description="Starts scheduled, watched and requested WAP runs once no earlier "
        "run of the same assets is unsettled.",
    )
