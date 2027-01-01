"""write-audit-publish on Airflow.

``phlo run`` on a WAP project stages the whole selection on one
staging ref: it prepares the launch (:mod:`phlo.orchestrators.wap.launch`),
registers a batch ID as the launch's physical run, and starts every DAG run
with the launch tags plus ``phlo/airflow_batch``. Tasks write to the staging
ref and refuse to run unless the launch verifies.

Promotion and cleanup (:mod:`phlo.orchestrators.wap.promotion`) see a batch
as one run: it is finished when ``phlo run`` recorded the batch's DAG
runs and all of them are finished, and it succeeded only when every one did.
A batch whose launcher died before recording its runs is failed once the
last run it started could have ended, plus an hour, so it is never published.
A batch that needs a DAG the project no longer has (its schedule or its asset
changed meanwhile) is failed at once: Airflow never ends such a run, and later
runs of its tables would wait for it.

Tasks may not open Airflow's database (Airflow 3), so the store reads batches
from their WAP reports and asks Airflow for run states and task results
through the Task SDK.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from phlo.logging import get_logger
from phlo.orchestrators.results import NOT_BLOCKING
from phlo.orchestrators.wap.launch import (
    WAP_RUN_ID_TAG,
    WapLaunch,
    prepare_wap_launch,
    write_wap_report,
)
from phlo.run_evidence.models import EvidenceCompleteness, ResourceRef, RunEvent, RunStage
from phlo.run_evidence.reconciliation import RunLookupOutcome, RunObservation

from phlo_airflow.naming import asset_dag_id

logger = get_logger(__name__)

BATCH_TAG = "phlo/airflow_batch"
BATCH_PREFIX = "airflow-batch-"
# A batch whose launcher never recorded its runs is failed this long after the
# last run it started could have ended.
ABANDONED_AFTER = timedelta(hours=1)
_TERMINAL = {"success": "success", "failed": "failure"}
# Where a batch's tags hold the DAG that launched it, by what triggered it.
_LAUNCHER_TAGS = {"cron": "phlo/schedule_name", "watch": "phlo/sensor_name"}


def wap_enabled() -> bool:
    from phlo.infrastructure import load_wap_config

    return bool(load_wap_config().enabled)


def configured_location() -> str | None:
    """The code location WAP launches bind to (``wap.repository_location_name``, else Airflow's)."""
    from phlo.infrastructure import load_wap_config
    from phlo.orchestrators.wap.context import wap_location

    return wap_location(load_wap_config())


@dataclass
class WapBatch:
    """One ``phlo run`` staged on one WAP ref."""

    launch: WapLaunch
    batch_id: str
    extra_tags: dict[str, str] = field(default_factory=dict)

    @property
    def tags(self) -> dict[str, str]:
        return {**self.extra_tags, **self.launch.tags, BATCH_TAG: self.batch_id}


def start_batch(
    assets: Sequence[str],
    *,
    environment: str | None = None,
    logical_run_id: str | None = None,
    tags: dict[str, str] | None = None,
    run_timeout: float | None = None,
) -> WapBatch:
    """Prepare the staging ref and register the batch before any DAG run starts.

    ``logical_run_id`` (``airflow-<id>``) is generated unless a scheduled batch
    derives it from its trigger. ``tags`` (schedule or sensor name, trigger)
    are recorded with the batch, so promotion names its author. ``run_timeout``
    is how long the batch's runs may take before it counts as abandoned.
    """
    logical_run_id = logical_run_id or f"airflow-{uuid.uuid4().hex[:20]}"
    launch = prepare_wap_launch(
        logical_run_id=logical_run_id, environment=environment, asset_selection=assets
    )
    batch_id = f"{BATCH_PREFIX}{logical_run_id.removeprefix('airflow-')}"
    deadline = datetime.now(UTC) + timedelta(seconds=run_timeout or 0) + ABANDONED_AFTER
    recorded = write_wap_report(
        logical_run_id,
        orchestrator="airflow",
        airflow_batch_assets=list(assets),
        airflow_batch_deadline=deadline.isoformat(),
        airflow_batch_tags=dict(tags or {}),
    ) and launch.record_launch_result(status="launched", dagster_run_id=batch_id)
    if not recorded:
        raise RuntimeError(
            f"Could not record the WAP launch for {launch.branch}; the branch was retained "
            "and nothing ran."
        )
    return WapBatch(launch=launch, batch_id=batch_id, extra_tags=dict(tags or {}))


def extend_deadline(batch: WapBatch, run_timeout: float) -> None:
    """Before each DAG run: the batch counts as abandoned only after this run could end."""
    deadline = datetime.now(UTC) + timedelta(seconds=run_timeout) + ABANDONED_AFTER
    write_wap_report(batch.launch.logical_run_id, airflow_batch_deadline=deadline.isoformat())


def finish_batch(
    batch: WapBatch, runs: Iterable[tuple[str, str | None]], *, complete: bool = True
) -> None:
    """Record the batch's DAG runs; promotion waits for this before judging the batch.

    ``complete=False`` when the launcher stopped before starting every run it
    planned (interrupted): the batch then never publishes, even if the runs
    it did start succeeded, since it would publish only part of the selection.
    """
    record_batch_runs(batch.launch.logical_run_id, runs, complete=complete)


def record_batch_runs(
    logical_run_id: str, runs: Iterable[tuple[str, str | None]], *, complete: bool = True
) -> None:
    """Record the DAG runs a batch started (by its logical run ID)."""
    write_wap_report(
        logical_run_id,
        airflow_batch_runs=[[dag_id, run_id] for dag_id, run_id in runs if run_id],
        # Written either way: a retried recording that found every run
        # clears an earlier attempt's marker.
        airflow_batch_incomplete=not complete,
    )


@dataclass
class AirflowWapRun:
    """A batch as promotion sees a run: physical ID, launch tags, state, assets."""

    run_id: str
    tags: dict[str, str]
    status: str | None
    asset_selection: list[str] = field(default_factory=list)
    location: str | None = None
    job_name: str = "phlo_materialize"
    dag_runs: list[tuple[str, str]] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class AirflowApi(Protocol):
    """What the store asks Airflow, through the Task SDK (tasks may not open its database)."""

    def dag_run_state(self, dag_id: str, run_id: str) -> str | None: ...

    def task_states(self, dag_id: str, run_id: str) -> dict[str, str]: ...

    def task_summaries(self, dag_id: str, run_id: str) -> list[tuple[str, Any]]: ...


class TaskSdkApi:
    """Airflow's Task SDK, available inside a running task."""

    def dag_run_state(self, dag_id: str, run_id: str) -> str | None:
        from airflow.sdk.execution_time.task_runner import RuntimeTaskInstance

        try:
            state = RuntimeTaskInstance.get_dagrun_state(dag_id=dag_id, run_id=run_id)
        except Exception:  # reason: an unknown run reads as not finished
            logger.warning("airflow_wap_run_state_unavailable", dag_id=dag_id, run_id=run_id)
            return None
        return str(getattr(state, "value", state) or "") or None

    def task_states(self, dag_id: str, run_id: str) -> dict[str, str]:
        from airflow.sdk.execution_time.task_runner import RuntimeTaskInstance

        states = RuntimeTaskInstance.get_task_states(dag_id=dag_id, run_ids=[run_id])
        return {
            str(task_id): str(getattr(state, "value", state) or "")
            for task_id, state in ((states or {}).get(run_id) or {}).items()
        }

    def task_summaries(self, dag_id: str, run_id: str) -> list[tuple[str, Any]]:
        from airflow.sdk.execution_time.xcom import XCom

        return [
            (
                task_id,
                XCom.get_one(key="return_value", dag_id=dag_id, task_id=task_id, run_id=run_id),
            )
            for task_id in sorted(self.task_states(dag_id, run_id))
        ]


def _reports() -> list[dict[str, Any]]:
    """Every WAP report a ``phlo run`` on Airflow wrote."""
    from phlo.orchestrators.wap.launch import _evidence

    evidence = _evidence()
    try:
        paths = sorted(evidence.directory.glob("*.json"))
    except OSError:
        return []
    reports = []
    for path in paths:
        report = evidence.read_report(path.stem)
        if (
            isinstance(report, dict)
            # ast-grep-ignore: no-tool-name-check, reason: the package looks for its own reports
            and report.get("orchestrator") == "airflow"
            and str(report.get("dagster_run_id") or "").startswith(BATCH_PREFIX)
        ):
            reports.append(report)
    return reports


class AirflowWapRunStore:
    """The WAP run store for Airflow: batches from their WAP reports, states from Airflow."""

    # Names this orchestrator in failure reasons (``airflow_run_failed``).
    orchestrator = "airflow"

    def __init__(
        self,
        *,
        api: AirflowApi | None = None,
        now: datetime | None = None,
        dag_ids: Collection[str] | None = None,
    ) -> None:
        """``dag_ids`` are the DAGs the project has now, when they are known."""
        self._api = api or TaskSdkApi()
        self._now = now
        self._dag_ids = dag_ids

    def _is_gone(self, dag_id: Any) -> bool:
        """Whether the project no longer has this DAG, so that Airflow never ends its runs."""
        return self._dag_ids is not None and dag_id not in self._dag_ids

    def _status(self, report: dict[str, Any]) -> str | None:
        recorded = report.get("airflow_batch_runs")
        if isinstance(recorded, list):
            if not recorded:
                # The launcher started no run: nothing was staged, never publish.
                return "failure"
            states = [self._api.dag_run_state(str(d), str(r)) for d, r in recorded]
            open_dags = [
                dag
                for (dag, _), state in zip(recorded, states, strict=True)
                if state not in _TERMINAL
            ]
            if open_dags:
                return "failure" if any(self._is_gone(dag) for dag in open_dags) else None
            if report.get("airflow_batch_incomplete") is True:
                # Its launcher stopped before starting every run: never publish part of it.
                return "failure"
            return "success" if all(state == "success" for state in states) else "failure"
        tags = report.get("airflow_batch_tags") or {}
        launcher = tags.get(_LAUNCHER_TAGS.get(tags.get("phlo/trigger"), ""))
        if launcher and self._is_gone(launcher):
            # The schedule or watch that started it was changed or removed meanwhile.
            return "failure"
        deadline = _parse_time(report.get("airflow_batch_deadline")) or (
            (_parse_time(report.get("created_at")) or datetime.now(UTC)) + ABANDONED_AFTER
        )
        # The launcher died before recording its runs: never publish the batch.
        return "failure" if (self._now or datetime.now(UTC)) > deadline else None

    def _view(self, report: dict[str, Any]) -> AirflowWapRun:
        batch_id = str(report["dagster_run_id"])
        status = self._status(report)
        extra = report.get("airflow_batch_tags")
        tags = {str(k): str(v) for k, v in (extra if isinstance(extra, dict) else {}).items()}
        tags.update({str(k): str(v) for k, v in (report.get("launch_tags") or {}).items()})
        tags[BATCH_TAG] = batch_id
        assets = report.get("airflow_batch_assets")
        recorded = report.get("airflow_batch_runs")
        terminal_at = _parse_time(report.get("airflow_batch_terminal_at"))
        if status is not None and terminal_at is None:
            terminal_at = self._now or datetime.now(UTC)
            write_wap_report(
                str(report["run_id"]), airflow_batch_terminal_at=terminal_at.isoformat()
            )
        return AirflowWapRun(
            run_id=batch_id,
            tags=tags,
            status=status,
            asset_selection=[str(a) for a in assets] if isinstance(assets, list) else [],
            location=configured_location(),
            dag_runs=[(str(d), str(r)) for d, r in recorded] if isinstance(recorded, list) else [],
            started_at=_parse_time(report.get("created_at")),
            finished_at=terminal_at,
        )

    def terminal_runs(self, *, updated_after: datetime) -> Iterable[Any]:
        views = []
        for report in _reports():
            seen = _parse_time(report.get("airflow_batch_terminal_at"))
            if seen is not None and seen < updated_after:
                continue
            view = self._view(report)
            if view.status is not None:
                views.append(view)
        return views

    def terminal_runs_by_id(self, run_ids: list[str]) -> Iterable[Any]:
        wanted = set(run_ids)
        views = [self._view(r) for r in _reports() if r.get("dagster_run_id") in wanted]
        return [view for view in views if view.status is not None]

    def runs_with_logical_id(self, logical_run_id: str) -> Iterable[Any]:
        return [self._view(r) for r in _reports() if r.get("run_id") == logical_run_id]

    def task_states(self, dag_id: str, run_id: str) -> dict[str, str]:
        """Each task's state in one of the batch's DAG runs."""
        return self._api.task_states(dag_id, run_id)

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        """Check outcomes from the batch's task summaries (blocking unless declared warn)."""
        report = next((r for r in _reports() if r.get("dagster_run_id") == run_id), None)
        recorded = report.get("airflow_batch_runs") if report else None
        if not isinstance(recorded, list):
            return None
        records: list[dict[str, Any]] = []
        for dag_id, dag_run_id in recorded:
            for task_id, value in self._api.task_summaries(str(dag_id), str(dag_run_id)):
                summary = json.loads(value) if isinstance(value, str | bytes) else value
                if not isinstance(summary, dict):
                    continue
                for index, check in enumerate(summary.get("checks") or []):
                    if not isinstance(check, dict):
                        continue
                    severity = str(check.get("severity") or "error").lower()
                    warn = not check.get("passed") and severity in NOT_BLOCKING
                    record: dict[str, Any] = {
                        "event_id": f"airflow-quality:{dag_id}:{dag_run_id}:{task_id}:{index}",
                        "passed": bool(check.get("passed")),
                        "severity": "warn" if warn else "error",
                        "blocking": not warn,
                    }
                    candidate = check.get("candidate")
                    if isinstance(candidate, dict):
                        record["candidate"] = candidate
                    records.append(record)
        return records

    def mark_promoted(self, run_id: str) -> None:
        # Airflow runs carry no mutable tags; the WAP report records the promotion.
        logger.info("airflow_wap_batch_promoted", batch_id=run_id)

    def evidence_source(self, *, project_id: str) -> Any:
        return AirflowRunEvidenceSource(self, project_id=project_id)


class AirflowRunEvidenceSource:
    """Observes a batch for run reconciliation: its outcome, a terminal event and its tasks."""

    name = "airflow"

    def __init__(self, store: AirflowWapRunStore, *, project_id: str) -> None:
        self.store = store
        self.project_id = project_id

    def observe_run(self, project_id: str, run_id: str) -> RunObservation:
        if project_id != self.project_id:
            raise ValueError("Airflow run source is configured for another project")
        views = list(self.store.terminal_runs_by_id([run_id]))
        if not views:
            return RunObservation(
                project_id=project_id,
                run_id=run_id,
                source=self.name,
                evidence_state=EvidenceCompleteness.MISSING,
                lookup_outcome=RunLookupOutcome.ABSENT,
            )
        view = views[0]
        logical_run_id = view.tags.get(WAP_RUN_ID_TAG, run_id)
        attempt = int(view.tags.get("phlo/attempt") or 1)
        status = "success" if view.status == "success" else "failed"
        resource_ref = ResourceRef(
            resource_type="run",
            resource_id=logical_run_id,
            tenant=project_id,
            attributes={"attempt": str(attempt)},
        )
        observed_at = view.finished_at or datetime.now(UTC)
        asset_by_dag = {asset_dag_id(asset): asset for asset in view.asset_selection}
        stages = tuple(
            RunStage(
                project_id=project_id,
                run_id=logical_run_id,
                stage_id=_digest(logical_run_id, attempt, dag_id, dag_run_id, task_id),
                stage_type="airflow_task",
                provider="airflow",
                tool="airflow",
                asset=asset_by_dag.get(dag_id),
                attempt=attempt,
                status=_STAGE_STATUS.get(state, "unknown"),
                finished_at=observed_at,
                metrics={"dag_id": dag_id, "dag_run_id": dag_run_id, "task_id": task_id},
                resource_ref=resource_ref,
            )
            for dag_id, dag_run_id in view.dag_runs
            for task_id, state in sorted(self.store.task_states(dag_id, dag_run_id).items())
        )
        terminal = RunEvent(
            project_id=project_id,
            run_id=logical_run_id,
            event_id=_digest(run_id, "run.terminal"),
            event_type="run.terminal",
            producer="airflow",
            payload={"status": status, "dag_runs": [list(run) for run in view.dag_runs]},
            observed_at=observed_at,
            attempt=attempt,
            resource_ref=resource_ref,
        )
        return RunObservation(
            project_id=project_id,
            run_id=logical_run_id,
            attempt=attempt,
            pipeline_name=view.job_name,
            provider="airflow",
            provider_run_id=run_id,
            status=status,
            started_at=view.started_at,
            finished_at=view.finished_at,
            source=self.name,
            events=(terminal,),
            stages=stages,
        )


_STAGE_STATUS = {
    "success": "success",
    "failed": "failed",
    "upstream_failed": "failed",
    "skipped": "skipped",
    "running": "running",
}


def _digest(*parts: Any) -> str:
    return hashlib.sha256("\0".join(str(part) for part in parts).encode()).hexdigest()[:32]


def approval_assets(asset_specs: Sequence[Any]) -> frozenset[str]:
    """Asset keys declared with ``approve=True``."""
    from phlo.wap_approval import requires_approval

    return frozenset(spec.key for spec in asset_specs if requires_approval(spec.tags))
