"""DBOS's ``orchestrator_read_model``: the Observatory's view of a project on DBOS.

Everything comes from the run database, which the API process reaches with
``PHLO_DBOS_DATABASE_URL``, or as the project's own file when both are on one
machine: neither the project's code nor its worker answers requests.

* assets and jobs: the description the worker writes when it loads the project
  (:mod:`phlo_dbos.description`). One job, ``materialize``, runs any assets;
  every cron schedule and watch is a job of its own, running unless stopped;
* runs, writes and checks: phlo's records of what each launch did;
* logs: the project's run journal, which ``phlo logs`` reads too;
* launch and retry: a launch recorded in the database, which the worker starts
  as it starts its own;
* cancel: a request the process running the launch (the worker's or a
  terminal's) sees within a second;
* schedule start and stop: a mark the worker looks at before each slot.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections import Counter
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.capabilities.orchestrator_reads import (
    ALL_FEATURES,
    FEATURE_WAP_QUEUE,
    AssetKey,
    OrchestratorActionRefused,
    OrchestratorAsset,
    OrchestratorCheck,
    OrchestratorCheckExecution,
    OrchestratorJob,
    OrchestratorMaterialization,
    OrchestratorRun,
    OrchestratorRunEvent,
    OrchestratorRunPage,
    OrchestratorSchedule,
    OrchestratorStepLog,
    OrchestratorUnavailable,
    RunStatus,
)
from phlo.orchestrators import job_names
from phlo.orchestrators.asset_selection import SelectionError
from phlo.orchestrators.backfills import BACKFILL_ENDS_TOGETHER_TAG, BACKFILL_TAG, backfill_tags
from phlo.orchestrators.partition_windows import scheduled_partition_key
from phlo.orchestrators.read_model_support import (
    asset_key,
    daily_partition_keys,
    default_ref,
    key_string,
)
from phlo.orchestrators.wap.launch import WAP_RUN_ID_TAG
from sqlalchemy.exc import SQLAlchemyError

from phlo_dbos.description import planning_project, published
from phlo_dbos.project import plan_launch, plan_tick
from phlo_dbos.schedules import stopped_cursor

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from phlo_dbos.store import Store

LOCATION = "dbos"
MATERIALIZE = "materialize"
RETRY_OF_TAG = "phlo/retry_of"
_LOG_BYTES = 256 * 1024
_JOB_KINDS = ("schedule ", "watch ")

_STATES: dict[str, RunStatus] = {
    "waiting": "QUEUED",
    "running": "STARTED",
    "success": "SUCCESS",
    "failed": "FAILURE",
    "cancelled": "CANCELED",
    # A run after a failed one of the same launch, which never started.
    "skipped": "CANCELED",
}
_UNFINISHED = {"waiting", "running"}


def job_id(job: str) -> str:
    """A job's name as an id that fits in a web address (``schedule */5 ...`` has a slash)."""
    for kind in _JOB_KINDS:
        if job.startswith(kind):
            return job.replace(" ", "_").replace("/", "~")
    return job


def _job_name(identifier: str) -> str:
    """The job an id stands for."""
    if identifier.startswith("schedule_"):
        return identifier.replace("_", " ").replace("~", "/")
    if identifier.startswith("watch_"):
        return "watch " + identifier.removeprefix("watch_")
    return identifier


def _time(moment: float | None) -> datetime | None:
    return None if moment is None else datetime.fromtimestamp(moment, UTC)


def _at(moment: float) -> datetime:
    return datetime.fromtimestamp(moment, UTC)


def _writable(folder: Path) -> bool:
    """Whether this process can create or change files in ``folder``."""
    existing = next(path for path in (folder, *folder.parents) if path.exists())
    return os.access(existing, os.W_OK)


def _ordered_keys(rows: Sequence[Mapping[str, Any]]) -> tuple[AssetKey, ...]:
    return tuple(sorted(asset_key(row["asset"]) for row in rows))


class DbosReadModel:
    """The ``orchestrator_read_model`` of a project that runs on DBOS."""

    def __init__(self, open_store: Callable[[], Store] | None = None) -> None:
        self._open_store = open_store
        self._store: Store | None = None

    @property
    def features(self) -> frozenset[str]:
        """Everything but starting queued launches, which the worker finds by itself."""
        return ALL_FEATURES - {FEATURE_WAP_QUEUE}

    def _database(self) -> Store:
        if self._store is None:
            if self._open_store is None:
                from phlo_dbos import engine
                from phlo_dbos.settings import get_settings

                settings = get_settings()
                if not settings.phlo_dbos_database_url and not _writable(settings.state_dir):
                    # An API in a container has the project read-only, and could not share
                    # the file's locks with the machine outside it anyway.
                    raise OrchestratorUnavailable(
                        "This project keeps its runs in a file on the machine that runs them, "
                        "which the Observatory cannot reach. Use `phlo status` and `phlo logs` "
                        "there, or keep runs in Postgres: set PHLO_DBOS_DATABASE_URL, or enable "
                        "the dbos-worker service."
                    )
                self._store = engine.open_store(settings)
            else:
                self._store = self._open_store()
        return self._store

    async def _read[T](self, work: Callable[[Store], T]) -> T:
        """Run ``work`` on the run database, off the event loop."""
        from phlo.exceptions import PhloInfrastructureError

        def call() -> T:
            try:
                return work(self._database())
            except (SQLAlchemyError, PhloInfrastructureError) as exc:
                raise OrchestratorUnavailable("The run database did not answer.") from exc

        return await asyncio.to_thread(call)

    @staticmethod
    def _described(store: Store) -> dict[str, Any]:
        found = published(store)
        if found is None:
            raise OrchestratorUnavailable(
                "The project's worker has not loaded it yet. Start it with `phlo services "
                "start`, or `phlo worker` for a project that runs on this machine."
            )
        return found

    # Readers

    async def locations(self) -> set[str]:
        """The one location a DBOS project has."""
        await self._read(lambda store: store.cursor("project"))
        return {LOCATION}

    async def project_read_at(self) -> datetime | None:
        """When the worker read the files of the project that it runs now."""
        return _time((await self._read(self._described)).get("read_at"))

    async def list_assets(self) -> list[OrchestratorAsset]:
        """The assets the worker found when it loaded the project."""
        return _assets(await self._read(self._described))

    async def list_jobs(self) -> list[OrchestratorJob]:
        """``materialize``, then every schedule and watch."""
        found = await self._read(self._described)
        runnable = [entry["key"] for entry in found["assets"] if entry["runs"]]
        known = {asset.key: asset for asset in _assets(found)}
        jobs = [
            OrchestratorJob(
                job_id=MATERIALIZE,
                assets=tuple(sorted(map(asset_key, runnable))),
                name=job_names.SELECTED_TABLES,
                description=job_names.SELECTED_TABLES_ABOUT,
            )
        ]
        for job in found["jobs"]:
            name, about = _job_words(job, known)
            jobs.append(
                OrchestratorJob(
                    job_id=job_id(job["name"]),
                    assets=tuple(sorted(map(asset_key, job["assets"]))),
                    name=name,
                    description=about,
                )
            )
        return jobs

    async def list_schedules(self) -> list[OrchestratorSchedule]:
        """Every schedule and watch; one that is not stopped starts runs."""

        def work(store: Store) -> list[OrchestratorSchedule]:
            return [
                OrchestratorSchedule(
                    schedule_id=job_id(job["name"]),
                    job_id=job_id(job["name"]),
                    running=not store.cursor(stopped_cursor(job["name"])),
                    cron=job["cron"],
                    timezone=job["timezone"],
                )
                for job in self._described(store)["jobs"]
            ]

        return await self._read(work)

    async def set_schedule_running(self, schedule_id: str, running: bool) -> OrchestratorSchedule:
        """Start or stop a schedule or watch; slots that pass while it is stopped do not run."""
        name = _job_name(schedule_id)

        def work(store: Store) -> OrchestratorSchedule:
            for job in self._described(store)["jobs"]:
                if job["name"] == name:
                    store.set_cursor(stopped_cursor(name), not running)
                    return OrchestratorSchedule(
                        schedule_id=schedule_id,
                        job_id=schedule_id,
                        running=running,
                        cron=job["cron"],
                        timezone=job["timezone"],
                    )
            raise OrchestratorActionRefused(f"The project has no schedule {name!r}.")

        return await self._read(work)

    async def list_runs(
        self,
        *,
        limit: int,
        cursor: str | None = None,
        job_id: str | None = None,
        statuses: Sequence[RunStatus] | None = None,
    ) -> OrchestratorRunPage:
        """Runs newest first; the cursor is how many to pass over."""
        try:
            offset = int(cursor) if cursor else 0
        except ValueError as exc:
            raise OrchestratorActionRefused("Invalid run cursor.") from exc
        filters: dict[str, Any] = {}
        if statuses:
            wanted = set(statuses)
            states = [state for state, status in _STATES.items() if status in wanted]
            if "CANCELING" in wanted:
                if wanted - {"CANCELING"}:
                    states = sorted({*states, *_UNFINISHED})
                else:
                    states, filters["cancelling"] = sorted(_UNFINISHED), True
            if not states:
                return OrchestratorRunPage(runs=[])
            filters["states"] = states
        job = _job_name(job_id) if job_id is not None else None

        def work(store: Store) -> tuple[int, list[OrchestratorRun]]:
            rows = store.list_runs(limit=limit, offset=offset, job=job, **filters)
            return len(rows), _runs(store, rows)

        read, runs = await self._read(work)
        if statuses:
            runs = [run for run in runs if run.status in statuses]
        return OrchestratorRunPage(
            runs=runs, next_cursor=str(offset + read) if read == limit else None
        )

    async def get_run(self, run_id: str) -> OrchestratorRun | None:
        """One run."""
        found = await self._read(lambda store: _runs(store, _rows(store, run_id)))
        return found[0] if found else None

    async def run_events(self, run_id: str) -> list[OrchestratorRunEvent]:
        """What happened in a run, from what the database notes about it and its assets."""

        def work(store: Store) -> list[OrchestratorRunEvent]:
            rows = _rows(store, run_id)
            return _events(rows[0], store.assets_in([run_id])[run_id]) if rows else []

        return await self._read(work)

    async def run_logs(self, run_id: str) -> list[OrchestratorStepLog]:
        """What each step printed and logged, from the project's run journal."""
        return await asyncio.to_thread(_logs, run_id)

    async def list_materializations(
        self, asset_keys: Sequence[AssetKey] | None, *, limit_per_asset: int
    ) -> list[OrchestratorMaterialization]:
        """Recent writes, newest first."""
        if limit_per_asset < 1:
            return []

        def work(store: Store) -> list[OrchestratorMaterialization]:
            keys = (
                [entry["key"] for entry in self._described(store)["assets"]]
                if asset_keys is None
                else [key_string(key) for key in asset_keys]
            )
            rows = store.writes(keys, per_asset=limit_per_asset)
            runs = _runs_by_id(store, rows)
            found = [
                OrchestratorMaterialization(
                    asset_key=asset_key(row["asset"]),
                    run_id=row["run_id"],
                    timestamp=_at(row["materialized_at"]),
                    run=runs.get(row["run_id"]),
                    partition=row["partition_key"],
                    metadata=_write_metadata(row),
                )
                for row in rows
            ] + [
                # Their run was in the database once, or was another orchestrator's.
                OrchestratorMaterialization(
                    asset_key=asset_key(load["asset"]),
                    run_id=load["run_id"] or "",
                    timestamp=_at(load["loaded_at"]),
                    partition=load["partition_key"] or None,
                )
                for load in store.loads_without_run(keys)
            ]
            found.sort(key=lambda write: write.timestamp, reverse=True)
            seen: Counter[AssetKey] = Counter()
            newest = []
            for write in found:
                seen[write.asset_key] += 1
                if seen[write.asset_key] <= limit_per_asset:
                    newest.append(write)
            return newest

        return await self._read(work)

    async def list_check_executions(
        self, asset_key: AssetKey, *, limit: int
    ) -> list[OrchestratorCheckExecution]:
        """Recent results of an asset's checks, newest first."""

        def work(store: Store) -> list[OrchestratorCheckExecution]:
            rows = store.ended_builds(key_string(asset_key), limit=limit)
            runs = _runs_by_id(store, rows)
            return [
                OrchestratorCheckExecution(
                    asset_key=asset_key,
                    check_name=check["check"],
                    run_id=row["run_id"],
                    timestamp=_at(row["finished_at"]),
                    status="SUCCEEDED" if check["passed"] else "FAILED",
                    run=runs.get(row["run_id"]),
                    passed=bool(check["passed"]),
                    severity="ERROR"
                    if check.get("blocked") or check.get("severity") not in {"warn", "warning"}
                    else "WARN",
                    metadata=check.get("metadata") or {},
                )
                for row in rows
                for check in row["result"].get("checks", [])
            ][:limit]

        return await self._read(work)

    async def list_partitions(self, asset_key: AssetKey) -> list[str]:
        """Every complete day of a daily asset, newest first."""
        found = await self._read(self._described)
        for entry in found["assets"]:
            if entry["key"] == key_string(asset_key):
                spec = entry["partitions"]
                if spec is None:
                    return []
                if spec["kind"] != "daily":
                    raise OrchestratorActionRefused(
                        f"Partitions of kind {spec['kind']!r} are not listed on DBOS."
                    )
                return daily_partition_keys(spec)
        return []

    # Actions

    async def launch(
        self,
        job_id: str,
        *,
        assets: Sequence[AssetKey] = (),
        partition: str | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> OrchestratorRun:
        """Record a launch of a job's assets, or of some of them; the worker starts it."""
        name = _job_name(job_id)

        def work(store: Store) -> OrchestratorRun:
            found = self._described(store)
            jobs = {job["name"]: job["assets"] for job in found["jobs"]}
            jobs[MATERIALIZE] = [entry["key"] for entry in found["assets"] if entry["runs"]]
            if name not in jobs:
                raise OrchestratorActionRefused(f"The project has no job {name!r}.")
            keys = [key_string(key) for key in assets] or jobs[name]
            if outside := sorted(set(keys) - set(jobs[name])):
                raise OrchestratorActionRefused(f"{name} does not run {', '.join(outside)}.")
            project = planning_project(found)
            launch_id = uuid.uuid4().hex
            every_tag = {"phlo/trigger": "observatory", **dict(tags or {})}
            try:
                if partition:
                    plan = plan_launch(
                        launch_id, project, keys, [partition], job=name, tags=every_tag
                    )
                else:
                    now = datetime.now(UTC)
                    plan = plan_tick(
                        launch_id,
                        project,
                        keys,
                        lambda spec: scheduled_partition_key(spec.partitions, now),
                        job=name,
                        tags=every_tag,
                    )
            except SelectionError as exc:
                raise OrchestratorActionRefused(str(exc)) from exc
            store.add_launch(launch_id, plan, origin="observatory")
            return _runs(store, _rows(store, plan["runs"][0]["run_id"]))[0]

        return await self._read(work)

    async def retry(self, run_id: str, *, tags: Mapping[str, str] | None = None) -> OrchestratorRun:
        """Start a run of what a failed or cancelled run did not build, for the same partitions."""

        def work(store: Store) -> OrchestratorRun:
            rows = _rows(store, run_id)
            if not rows:
                raise OrchestratorActionRefused("There is no such run.")
            run = rows[0]
            if run["state"] not in {"failed", "cancelled"}:
                raise OrchestratorActionRefused("Only failed or cancelled runs can be retried.")
            if WAP_RUN_ID_TAG in run["tags"]:
                # What it did build was never published, so the rest alone is no whole.
                raise OrchestratorActionRefused(
                    "A write-audit-publish run is not retried in part: run its assets "
                    "again, which writes them to a private copy of their own."
                )
            left = {
                row["asset"]: row["partition_key"]
                for row in store.assets_in([run_id])[run_id]
                if row["state"] != "success"
            }
            launch_id = uuid.uuid4().hex
            try:
                plan = plan_tick(
                    launch_id,
                    planning_project(self._described(store)),
                    list(left),
                    lambda spec: left[spec.key],
                    job=run["job"],
                    tags={
                        **_backfills(store, rows)[run["launch_id"]],
                        **run["tags"],
                        **dict(tags or {}),
                        RETRY_OF_TAG: run_id,
                    },
                )
            except SelectionError as exc:
                raise OrchestratorActionRefused(str(exc)) from exc
            store.add_launch(launch_id, plan, origin="observatory")
            return _runs(store, _rows(store, plan["runs"][0]["run_id"]))[0]

        return await self._read(work)

    async def cancel(self, run_id: str, *, reason: str | None = None) -> OrchestratorRun:
        """Ask for a run, with the rest of its launch, to be cancelled."""

        def work(store: Store) -> OrchestratorRun:
            rows = _rows(store, run_id)
            if not rows:
                raise OrchestratorActionRefused("There is no such run.")
            asked = f"Cancelled from the Observatory{f': {reason}' if reason else ''}"
            if rows[0]["state"] not in _UNFINISHED or not store.request_cancel(
                rows[0]["launch_id"], asked[:1000]
            ):
                raise OrchestratorActionRefused("The run has already ended.")
            return _runs(store, _rows(store, run_id))[0]

        return await self._read(work)

    async def start_queued_launch(self, logical_run_id: str) -> None:
        """Nothing to do: the worker looks for queued launches itself."""


def _rows(store: Store, run_id: str) -> list[dict[str, Any]]:
    return store.list_runs(limit=1, run_ids=[run_id])


def _runs(store: Store, rows: Sequence[Mapping[str, Any]]) -> list[OrchestratorRun]:
    if not rows:
        return []
    assets = store.assets_in([row["run_id"] for row in rows])
    together = _backfills(store, rows)
    ref = default_ref()
    return [_run(row, assets[row["run_id"]], ref, together[row["launch_id"]]) for row in rows]


def _backfills(store: Store, rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """What the runs of each launch are tagged with when it builds several partitions."""
    asked = {row["launch_id"]: row["created_at"] for row in rows}
    return {
        launch_id: backfill_tags(
            partitions, backfill_id=launch_id, started_at=_at(asked[launch_id])
        )
        for launch_id, partitions in store.partitions_of(list(asked)).items()
    }


def _runs_by_id(store: Store, rows: Sequence[Mapping[str, Any]]) -> dict[str, OrchestratorRun]:
    ids = sorted({row["run_id"] for row in rows})
    found = store.list_runs(limit=len(ids), run_ids=ids) if ids else []
    return {run.run_id: run for run in _runs(store, found)}


def _run(
    row: Mapping[str, Any],
    assets: Sequence[Mapping[str, Any]],
    ref: str | None,
    together: Mapping[str, str],
) -> OrchestratorRun:
    tags = {str(key): str(value) for key, value in row["tags"].items()}
    # A launch that is part of a backfill, or tries one of its days again, says so itself.
    if BACKFILL_TAG not in tags and together:
        tags |= {**together, BACKFILL_ENDS_TOGETHER_TAG: "true"}
    if ref and not any(tags.get(key) for key in ("phlo/wap_branch", "phlo/ref")):
        tags["phlo/ref"] = ref
    tags["phlo/orchestrator"] = "dbos"
    if row["partition_key"]:
        tags.setdefault("phlo/partition", row["partition_key"])
    status = _STATES[row["state"]]
    if row["cancel_requested"] and row["state"] in _UNFINISHED:
        status = "CANCELING"
    return OrchestratorRun(
        run_id=row["run_id"],
        job_id=job_id(row["job"]),
        status=status,
        created_at=_at(row["created_at"]),
        location=LOCATION,
        started_at=_time(row["started_at"]),
        ended_at=_time(row["finished_at"]),
        assets=_ordered_keys(assets),
        tags=tags,
        launch_run_id=row["launch_id"] if WAP_RUN_ID_TAG in tags else None,
    )


def _job_words(
    job: Mapping[str, Any], known: Mapping[AssetKey, OrchestratorAsset]
) -> tuple[str, str]:
    """What people call a schedule or a watch, and what it does."""
    cron, builds = job["cron"], [known[asset_key(key)] for key in job["assets"]]
    if cron:
        name = job_names.schedule_name(cron, builds)
        return name, job_names.schedule_about(cron, builds, job["timezone"])
    watched = known[asset_key(job["name"].removeprefix("watch "))]
    return job_names.watch_name(watched), job_names.watch_about(watched, builds)


def _assets(found: Mapping[str, Any]) -> list[OrchestratorAsset]:
    jobs: dict[str, list[str]] = {}
    for job in found["jobs"]:
        for key in job["assets"]:
            jobs.setdefault(key, []).append(job_id(job["name"]))
    return [
        OrchestratorAsset(
            key=asset_key(entry["key"]),
            description=entry["description"],
            group=entry["group"],
            kinds=tuple(entry["kinds"]),
            deps=tuple(asset_key(dep) for dep in entry["deps"]),
            tags=entry["tags"],
            metadata=entry["metadata"],
            job_ids=(MATERIALIZE, *jobs.get(entry["key"], [])) if entry["runs"] else (),
            checks=tuple(
                OrchestratorCheck(
                    name=check["name"],
                    description=check["description"],
                    blocking=check["blocking"],
                )
                for check in entry["checks"]
            ),
            partition_kind=entry["partitions"]["kind"] if entry["partitions"] else None,
            freshness_fail_seconds=entry["freshness_fail_seconds"] or None,
            materializable=entry["runs"],
        )
        for entry in found["assets"]
    ]


def _write_metadata(row: Mapping[str, Any]) -> dict[str, Any]:
    writes = (row["result"] or {}).get("materializations") or [{}]
    return dict(writes[-1].get("metadata") or {})


_ENDS = {
    "success": ("RUN_SUCCESS", "Run succeeded.", "INFO"),
    "failed": ("RUN_FAILURE", "Run failed.", "ERROR"),
}


def _events(
    run: Mapping[str, Any], assets: Sequence[Mapping[str, Any]]
) -> list[OrchestratorRunEvent]:
    events = [
        OrchestratorRunEvent(
            event_type="RUN_ENQUEUED",
            message=f"Queued {run['job']}.",
            timestamp=_at(run["created_at"]),
        )
    ]
    if run["started_at"]:
        events.append(
            OrchestratorRunEvent(
                event_type="RUN_START", message="Run started.", timestamp=_at(run["started_at"])
            )
        )
    for row in assets:
        events += _asset_events(row)
    if run["finished_at"]:
        kind, message, level = _ENDS.get(
            run["state"], ("RUN_CANCELED", run["cancel_requested"] or "Run cancelled.", "WARNING")
        )
        events.append(
            OrchestratorRunEvent(
                event_type=kind, message=message, timestamp=_at(run["finished_at"]), level=level
            )
        )
    return sorted(events, key=lambda event: event.timestamp)


def _asset_events(row: Mapping[str, Any]) -> list[OrchestratorRunEvent]:
    asset, error = row["asset"], row["error"]
    events: list[OrchestratorRunEvent] = []

    def add(kind: str, message: str, moment: float, level: str = "INFO") -> None:
        events.append(
            OrchestratorRunEvent(
                event_type=kind,
                message=message,
                timestamp=_at(moment),
                step_key=asset,
                level=level,
                error=error if kind == "STEP_FAILURE" else None,
            )
        )

    if row["started_at"]:
        add("STEP_START", f"Started {asset}.", row["started_at"])
    if row["materialized_at"]:
        add("ASSET_MATERIALIZATION", f"Wrote {asset}.", row["materialized_at"])
    if not row["finished_at"]:
        return events
    for check in (row["result"] or {}).get("checks", []):
        add(
            "ASSET_CHECK_EVALUATION",
            f"Check {check['check']} on {asset} {'passed' if check['passed'] else 'did not pass'}.",
            row["finished_at"],
            "INFO" if check["passed"] else "WARNING",
        )
    if row["state"] == "success":
        add("STEP_SUCCESS", f"{asset} succeeded.", row["finished_at"])
    elif row["state"] == "failed":
        tries = f" after {row['tries']} tries" if row["tries"] > 1 else ""
        add("STEP_FAILURE", f"{asset} failed{tries}.", row["finished_at"], "ERROR")
    elif row["state"] == "skipped":
        add("STEP_SKIPPED", f"{asset} was skipped: {error or 'not run'}.", row["finished_at"])
    return events


def _logs(run_id: str) -> list[OrchestratorStepLog]:
    from phlo.runs import journal
    from phlo.runs.render import render_step
    from phlo.runs.tree import build_run_tree

    root = journal.journal_root()
    if root is None:
        return []
    logs = []
    events: list[dict[str, Any]] = []
    with suppress(OSError):
        events = journal.run_events(root, run_id)
    for step in build_run_tree(run_id, events).steps:
        text = "\n".join(render_step(step))
        data = text.encode()
        truncated = len(data) > _LOG_BYTES
        if truncated:
            text = data[-_LOG_BYTES:].decode(errors="ignore")
        logs.append(OrchestratorStepLog(step_key=step.key, text=text, truncated=truncated))
    return logs
