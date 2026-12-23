"""Write-Audit-Publish on DBOS.

A launch is one staged run: everything it builds, for all its partitions, goes
to one staging ref and is published as one commit. The process that runs a
launch does all of it, whoever asked for the launch:

* :func:`stage` waits until earlier runs of the same assets have settled,
  prepares the staging ref and seals the launch (:mod:`phlo.orchestrators.wap.launch`).
  The launch's tags then carry the ref, so a resumed launch goes on with it;
* its steps write to the ref, and refuse to run unless the launch verifies
  (:func:`verify`);
* :func:`publish` judges finished launches and publishes those that may be, so
  a launch that passed is published by the time its process ends.

``phlo worker`` makes the same pass regularly, for launches a person approved
or whose process died, and removes staging refs past their retention.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.orchestrators.results import NOT_BLOCKING
from phlo.orchestrators.wap.launch import WAP_BRANCH_TAG, WAP_RUN_ID_TAG
from phlo.run_evidence.models import EvidenceCompleteness, ResourceRef, RunEvent, RunStage
from phlo.run_evidence.reconciliation import RunLookupOutcome, RunObservation

from phlo_dbos.locks import acquire_within

if TYPE_CHECKING:
    from phlo.orchestrators.wap.serial import QueuedLaunch
    from phlo.orchestrators.wap.wait import WapOutcome

    from phlo_dbos.locks import Locks
    from phlo_dbos.project import Project
    from phlo_dbos.store import Store

logger = get_logger(__name__)

__all__ = ["WAP_BRANCH_TAG", "WAP_RUN_ID_TAG"]

PROMOTION_LOCK = "wap-promotion"
WAIT_IN_LINE_SECONDS = 6 * 3600.0
APPROVAL_REQUIRED = "approval_required"
_REQUEST_NAMESPACE = uuid.UUID("a3ddf5b1-61ce-4f0c-8a51-d5f6c5a7a7b2")
# What promotion calls the states a launch ends in; anything else is not over.
_ENDED = {"success": "success", "failed": "failure", "cancelled": "canceled"}


def enabled() -> bool:
    """Whether this project stages its runs. A run on a private copy is never published."""
    from phlo.config.process import get_process_settings
    from phlo.infrastructure import load_wap_config

    if get_process_settings().phlo_private_run:
        return False
    return bool(load_wap_config().enabled)


def selection(plan: Mapping[str, Any]) -> list[str]:
    """Every asset a launch builds."""
    return sorted(
        {asset for run in plan["runs"] for unit in run["units"] for asset in unit["assets"]}
    )


def logical_run_id(launch: Mapping[str, Any]) -> str:
    """The name of a launch's staged run: its request's when the Observatory queued it."""
    return launch["plan"].get("wap_run_id") or f"dbos-{launch['launch_id']}"


@dataclass(frozen=True)
class StagedRun:
    """A launch as phlo's Write-Audit-Publish code sees a run."""

    run_id: str
    tags: dict[str, str]
    status: str | None
    asset_selection: list[str]
    location: str | None
    job_name: str
    started_at: datetime | None = None
    finished_at: datetime | None = None


def _moment(value: float | None) -> datetime | None:
    return None if value is None else datetime.fromtimestamp(value, UTC)


def staged_run(launch_id: str, plan: Mapping[str, Any], **ended: Any) -> StagedRun:
    """A launch's view for the shared code."""
    from phlo.orchestrators.wap.context import wap_location

    return StagedRun(
        run_id=launch_id,
        tags=dict(plan["tags"]),
        status=ended.get("status"),
        asset_selection=selection(plan),
        location=wap_location(),
        job_name=plan["job"],
        started_at=ended.get("started_at"),
        finished_at=ended.get("finished_at"),
    )


# Before the launch runs


def stage(
    store: Store,
    launch: Mapping[str, Any],
    *,
    on_wait: Callable[[list[str]], None],
    sleep: Callable[[float], None],
) -> dict[str, str]:
    """Give a launch its staging ref, once; returns the launch's tags, which name it.

    ``sleep`` is called while earlier runs of the assets are not settled; it
    raises to stop waiting.
    """
    from phlo.orchestrators.wap.launch import WapLaunch, _evidence, prepare_wap_launch
    from phlo.orchestrators.wap.serial import waiting_in_line

    launch_id, plan = launch["launch_id"], launch["plan"]
    name = logical_run_id(launch)
    if plan["tags"].get(WAP_RUN_ID_TAG) == name:
        prepared = WapLaunch.recover(name)
    elif _evidence().read_report(name):
        # An earlier process prepared it and died before the launch said so.
        prepared = WapLaunch.recover(name)
    else:
        assets = selection(plan)
        with waiting_in_line(
            name, assets, timeout_seconds=WAIT_IN_LINE_SECONDS, on_wait=on_wait, sleep=sleep
        ):
            prepared = prepare_wap_launch(
                logical_run_id=name, environment=plan.get("environment"), asset_selection=assets
            )
    tags = {**plan["tags"], **prepared.tags}
    store.set_tags(launch_id, tags)
    report = _evidence().read_report(name) or {}
    if not report.get("dagster_run_id") and not prepared.record_launch_result(
        status="launched", dagster_run_id=launch_id
    ):
        raise RuntimeError(
            f"Could not record the launch of {prepared.branch}; the staging ref was kept and "
            "nothing ran."
        )
    return tags


def leave_line(launch_id: str, plan: Mapping[str, Any]) -> None:
    """Give up a launch's place among those waiting for their staging ref."""
    from phlo.orchestrators.wap.serial import project_launch_queue

    project_launch_queue().dequeue(logical_run_id({"launch_id": launch_id, "plan": plan}))


def could_not_stage(launch: Mapping[str, Any], error: BaseException) -> None:
    """Leave a report of a launch that never got its staging ref, and what to clean up."""
    from phlo.orchestrators.wap.serial import record_failed_request

    record_failed_request(logical_run_id(launch), error)


class Line:
    """Which waiting launches must wait longer, for one look at all of them."""

    def __init__(self, unfinished: Sequence[Mapping[str, Any]]) -> None:
        from phlo.orchestrators.wap.serial import project_launch_queue

        self._line = project_launch_queue().line()
        self._unfinished = unfinished

    def _as_queued(self, launch: Mapping[str, Any]) -> QueuedLaunch:
        from phlo.orchestrators.wap.serial import QueuedLaunch

        return QueuedLaunch(
            logical_run_id=logical_run_id(launch),
            assets=tuple(selection(launch["plan"])),
            queued_at=datetime.fromtimestamp(launch["created_at"], UTC),
            launch={},
        )

    def must_wait(self, launch: Mapping[str, Any]) -> bool:
        """Whether an earlier run or launch of the same assets is not settled yet.

        The launch's own process waits for the same; this keeps it from taking
        a place among the running ones meanwhile.
        """
        if WAP_RUN_ID_TAG in launch["plan"]["tags"]:
            return False  # It has its staging ref: its turn came.
        own = self._as_queued(launch)
        if self._line.blockers(own):
            return True
        return any(
            other["created_at"] < launch["created_at"]
            and WAP_RUN_ID_TAG not in other["plan"]["tags"]
            and set(own.assets) & set(selection(other["plan"]))
            for other in self._unfinished
        )


def take_requests(store: Store, project: Project, say: Callable[[str], None]) -> None:
    """Record launches the Observatory queued, once nothing before them is in their way."""
    from phlo.orchestrators.partition_windows import scheduled_partition_key
    from phlo.orchestrators.wap.serial import (
        REQUESTED_LAUNCH_KIND,
        drop_stale_launches,
        project_launch_queue,
        record_failed_request,
    )

    from phlo_dbos.project import plan_tick

    queue = project_launch_queue()
    drop_stale_launches(queue)
    waiting = [
        queued
        for queued in queue.queued()
        if queued.launch.get("kind") == REQUESTED_LAUNCH_KIND and not queued.held
    ]
    if not waiting:
        return
    line = queue.line()
    for queued in waiting:
        name = queued.logical_run_id
        if line.blockers(queued):
            queue.keep_waiting(name)
            continue
        with queue.claim(name) as claimed:
            if not claimed:
                continue
            asked = queued.launch
            partition, now = asked.get("partition_key"), datetime.now(UTC)
            launch_id = uuid.uuid5(_REQUEST_NAMESPACE, name).hex
            try:
                plan = plan_tick(
                    launch_id,
                    project,
                    queued.assets,
                    lambda spec, key=partition, at=now: (
                        key or scheduled_partition_key(spec.partitions, at)
                    ),
                    job="materialize",
                    tags={"phlo/trigger": "observatory", **(asked.get("tags") or {})},
                )
            except Exception as exc:  # noqa: BLE001  # reason: recorded as the request's outcome
                record_failed_request(name, exc)
                say(f"materialize: could not start what the Observatory asked for: {exc}")
            else:
                plan |= {"wap_run_id": name, "environment": asked.get("environment")}
                if store.add_launch(launch_id, plan, origin="observatory"):
                    say(f"materialize: starting {', '.join(queued.assets)}")
            queue.dequeue(name)


# While it runs


def verify(
    launch_id: str, plan: Mapping[str, Any], asset: str, overrides: Mapping[str, str]
) -> None:
    """Refuse to write unless this launch was staged and its seal names the asset."""
    from phlo.exceptions import PhloConfigError
    from phlo.orchestrators.wap.launch import verify_wap_execution

    binding = verify_wap_execution(
        staged_run(launch_id, plan), capability_overrides=dict(overrides)
    )
    sealed = binding.get("asset_selection")
    if sealed is not None and asset not in sealed:
        raise PhloConfigError(
            message=f"WAP run refused: {asset} is not one of the assets its launch sealed"
        )


# After it ended


def publish(
    store: Store, locks: Locks, project: Project, *, cursor: str | None, wait: float
) -> str | None:
    """Judge launches that ended after ``cursor`` and publish those that may be.

    Returns the next cursor. One process does this at a time; ``cursor`` comes
    back unchanged when another one still does after ``wait`` seconds.
    """
    from phlo.orchestrators.wap import promotion
    from phlo.wap_approval import requires_approval

    if not acquire_within(locks, PROMOTION_LOCK, wait):
        return cursor
    try:
        specs = project.assets.values()
        return promotion.promote_wap_runs(
            DbosWapRunStore(store),
            cursor=cursor,
            approval_policy=promotion.approval_policy(
                frozenset(spec.key for spec in specs if requires_approval(spec.tags))
            ),
            asset_tags={spec.key: dict(spec.tags or {}) for spec in specs},
        )
    finally:
        locks.release(PROMOTION_LOCK)


def wait_until_settled(
    store: Store, locks: Locks, project: Project, launch: Mapping[str, Any], seconds: float
) -> WapOutcome:
    """Follow a launch until it is published or held, making promotion passes meanwhile."""
    import time

    from phlo.orchestrators.wap.wait import wait_for_wap_outcome

    def pause(poll: float) -> None:
        time.sleep(poll)
        publish(store, locks, project, cursor=datetime.now(UTC).isoformat(), wait=0.0)

    return wait_for_wap_outcome(
        logical_run_id=logical_run_id(launch),
        run_id=launch["launch_id"],
        timeout_seconds=seconds,
        sleep=pause,
    )


def clean(store: Store, locks: Locks) -> None:
    """Remove staging refs past their retention."""
    from phlo.orchestrators.wap import promotion

    if not acquire_within(locks, PROMOTION_LOCK, 60.0):
        return
    try:
        runs = DbosWapRunStore(store)
        promotion.cleanup_wap_branches(runs)
        promotion.cleanup_wap_candidates(runs)
    finally:
        locks.release(PROMOTION_LOCK)


def outcome(launch: Mapping[str, Any]) -> WapOutcome | None:
    """What became of a launch's staged run; None while it is neither published nor held."""
    from phlo.orchestrators.wap.launch import _evidence
    from phlo.orchestrators.wap.wait import outcome_from_report

    name = logical_run_id(launch)
    report = _evidence().read_report(name) or {}
    return outcome_from_report(report, logical_run_id=name, run_id=launch["launch_id"])


class DbosWapRunStore:
    """The run store promotion and cleanup read: launches in the run database."""

    # Names this orchestrator in failure reasons (``dbos_run_failed``).
    orchestrator = "dbos"

    def __init__(self, store: Store) -> None:
        self._store = store

    @staticmethod
    def _view(launch: Mapping[str, Any]) -> StagedRun:
        return staged_run(
            launch["launch_id"],
            launch["plan"],
            status=_ENDED.get(launch["state"]),
            started_at=_moment(launch["created_at"]),
            finished_at=_moment(launch["finished_at"]),
        )

    def _views(self, found: Iterable[Mapping[str, Any]]) -> Iterator[StagedRun]:
        for launch in found:
            if WAP_RUN_ID_TAG in launch["plan"]["tags"]:
                yield self._view(launch)

    def terminal_runs(self, *, updated_after: datetime) -> list[StagedRun]:
        return list(self._views(self._store.ended_after(updated_after.timestamp())))

    def terminal_runs_by_id(self, run_ids: list[str]) -> list[StagedRun]:
        found = (self._store.launch(run_id) for run_id in run_ids)
        views = self._views(launch for launch in found if launch is not None)
        return [view for view in views if view.status is not None]

    def runs_with_logical_id(self, logical_run_id: str) -> list[StagedRun]:
        own = logical_run_id.removeprefix("dbos-")
        found = self._store.launch(own) or self._store.launch(
            uuid.uuid5(_REQUEST_NAMESPACE, logical_run_id).hex
        )
        # Also while it waits for its tags: its process will settle the report.
        return [self._view(found)] if found is not None else []

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        """How each check of the launch went (blocking unless it only warns)."""
        if self._store.launch(run_id) is None:
            return None
        records: list[dict[str, Any]] = []
        for row in self._store.assets_of(run_id):
            for index, check in enumerate((row["result"] or {}).get("checks") or []):
                severity = str(check.get("severity") or "error").lower()
                warns = not check["passed"] and severity in NOT_BLOCKING
                record = {
                    "event_id": f"dbos-quality:{row['run_id']}:{row['asset']}:{index}",
                    "passed": bool(check["passed"]),
                    "severity": "warn" if warns else "error",
                    "blocking": bool(check.get("blocking", True)) and not warns,
                }
                if isinstance(check.get("candidate"), dict):
                    record["candidate"] = check["candidate"]
                records.append(record)
        return records

    def mark_promoted(self, run_id: str) -> None:
        # The launch's report says so; its data is now where readers look.
        self._store.note_launch_loads(run_id)
        logger.info("dbos_wap_launch_promoted", launch_id=run_id)

    def assets_of(self, run_id: str) -> list[dict[str, Any]]:
        """What the launch did to each asset."""
        return self._store.assets_of(run_id)

    def evidence_source(self, *, project_id: str) -> DbosRunEvidenceSource:
        return DbosRunEvidenceSource(self, project_id=project_id)


_STAGE_STATUS = {"success": "success", "failed": "failed", "skipped": "skipped"}


class DbosRunEvidenceSource:
    """Observes a launch for run reconciliation: how it ended, and each asset in it."""

    name = "dbos"

    def __init__(self, store: DbosWapRunStore, *, project_id: str) -> None:
        self._store = store
        self._project_id = project_id

    def observe_run(self, project_id: str, run_id: str) -> RunObservation:
        if project_id != self._project_id:
            raise ValueError("The DBOS run source is configured for another project")
        views = self._store.terminal_runs_by_id([run_id])
        if not views:
            return RunObservation(
                project_id=project_id,
                run_id=run_id,
                source=self.name,
                evidence_state=EvidenceCompleteness.MISSING,
                lookup_outcome=RunLookupOutcome.ABSENT,
            )
        [run] = views
        name = run.tags.get(WAP_RUN_ID_TAG, run_id)
        attempt = int(run.tags.get("phlo/attempt") or 1)
        status = "success" if run.status == "success" else "failed"
        resource = ResourceRef(
            resource_type="run",
            resource_id=name,
            tenant=project_id,
            attributes={"attempt": str(attempt)},
        )
        observed_at = run.finished_at or datetime.now(UTC)
        rows = self._store.assets_of(run_id)
        stages = tuple(
            RunStage(
                project_id=project_id,
                run_id=name,
                stage_id=_digest(name, attempt, row["run_id"], row["asset"]),
                stage_type="dbos_asset",
                provider=self.name,
                tool=self.name,
                asset=row["asset"],
                attempt=attempt,
                status=_STAGE_STATUS.get(row["state"], "unknown"),
                finished_at=_moment(row["finished_at"]) or observed_at,
                metrics={"run_id": row["run_id"], "partition": row["partition_key"] or ""},
                resource_ref=resource,
            )
            for row in rows
        )
        terminal = RunEvent(
            project_id=project_id,
            run_id=name,
            event_id=_digest(run_id, "run.terminal"),
            event_type="run.terminal",
            producer=self.name,
            payload={"status": status, "runs": sorted({row["run_id"] for row in rows})},
            observed_at=observed_at,
            attempt=attempt,
            resource_ref=resource,
        )
        return RunObservation(
            project_id=project_id,
            run_id=name,
            attempt=attempt,
            pipeline_name=run.job_name,
            provider=self.name,
            provider_run_id=run_id,
            status=status,
            started_at=run.started_at,
            finished_at=run.finished_at,
            source=self.name,
            events=(terminal,),
            stages=stages,
        )


def _digest(*parts: Any) -> str:
    return hashlib.sha256("\0".join(str(part) for part in parts).encode()).hexdigest()[:32]
