"""Write-Audit-Publish on Airflow.

``phlo materialize`` on a WAP project stages the whole selection on one
staging ref: it prepares the launch (:mod:`phlo.orchestrators.wap.launch`),
registers a batch ID as the launch's physical run, and starts every DAG run
with the launch tags plus ``phlo/airflow_batch``. Tasks write to the staging
ref and refuse to run unless the launch verifies.

Promotion and cleanup (:mod:`phlo.orchestrators.wap.promotion`) see a batch
as one run: it is finished when ``phlo materialize`` recorded the batch's DAG
runs and all of them are finished, and it succeeded only when every one did.
A batch whose launcher died is treated as failed once its DAG runs have all
finished and an hour has passed, so it is never published.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from phlo.logging import get_logger
from phlo.orchestrators.wap.launch import (
    WAP_RUN_ID_TAG,
    WapLaunch,
    prepare_wap_launch,
    write_wap_report,
)
from phlo.run_evidence.models import EvidenceCompleteness
from phlo.run_evidence.reconciliation import RunLookupOutcome, RunObservation

logger = get_logger(__name__)

BATCH_TAG = "phlo/airflow_batch"
BATCH_PREFIX = "airflow-batch-"
# A batch whose launcher never recorded its end is failed this long after its
# last DAG run finished.
ABANDONED_AFTER = timedelta(hours=1)
_TERMINAL = {"success": "success", "failed": "failure"}
_RUN_TASKS = ("materialize",)


def wap_enabled() -> bool:
    from phlo.infrastructure import load_wap_config

    return bool(load_wap_config().enabled)


def configured_location() -> str | None:
    """The code location WAP launches bind to (``wap.repository_location_name``)."""
    from phlo.infrastructure import load_wap_config

    return load_wap_config().repository_location_name


@dataclass
class WapBatch:
    """One ``phlo materialize`` staged on one WAP ref."""

    launch: WapLaunch
    batch_id: str

    @property
    def tags(self) -> dict[str, str]:
        return {**self.launch.tags, BATCH_TAG: self.batch_id}


def start_batch(assets: Sequence[str], *, environment: str | None = None) -> WapBatch:
    """Prepare the staging ref and register the batch before any DAG run starts."""
    logical_run_id = f"airflow-{uuid.uuid4().hex[:20]}"
    launch = prepare_wap_launch(logical_run_id=logical_run_id, environment=environment)
    batch_id = f"{BATCH_PREFIX}{logical_run_id.removeprefix('airflow-')}"
    if not launch.record_launch_result(status="launched", dagster_run_id=batch_id):
        raise RuntimeError(
            f"Could not record the WAP launch for {launch.branch}; the branch was retained "
            "and nothing ran."
        )
    write_wap_report(logical_run_id, orchestrator="airflow", airflow_batch_assets=list(assets))
    return WapBatch(launch=launch, batch_id=batch_id)


def finish_batch(batch: WapBatch, runs: Iterable[tuple[str, str | None]]) -> None:
    """Record the batch's DAG runs; promotion waits for this before judging the batch."""
    write_wap_report(
        batch.launch.logical_run_id,
        airflow_batch_runs=[[dag_id, run_id] for dag_id, run_id in runs if run_id],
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


def _conf_tags(conf: Any) -> dict[str, str]:
    if isinstance(conf, str):
        try:
            conf = json.loads(conf)
        except ValueError:
            return {}
    tags = conf.get("tags") if isinstance(conf, dict) else None
    return {str(k): str(v) for k, v in tags.items()} if isinstance(tags, dict) else {}


def _state(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class AirflowWapRunStore:
    """The WAP run store over Airflow's metadata database."""

    def __init__(self, *, now: datetime | None = None) -> None:
        self._now = now

    def _dag_runs(self, *, updated_after: datetime | None = None) -> list[Any]:
        from airflow.models.dagrun import DagRun
        from airflow.utils.session import create_session

        with create_session() as session:
            query = session.query(DagRun).filter(DagRun.dag_id.like("phlo\\_%", escape="\\"))
            if updated_after is not None:
                query = query.filter(
                    (DagRun.end_date >= updated_after) | (DagRun.end_date.is_(None))
                )
            rows = query.all()
            session.expunge_all()
            return rows

    def _batches(self, dag_runs: Iterable[Any]) -> dict[str, list[Any]]:
        batches: dict[str, list[Any]] = {}
        for dag_run in dag_runs:
            batch_id = _conf_tags(dag_run.conf).get(BATCH_TAG)
            if batch_id:
                batches.setdefault(batch_id, []).append(dag_run)
        return batches

    def _view(self, batch_id: str, dag_runs: list[Any]) -> AirflowWapRun:
        from phlo.orchestrators.wap.launch import _evidence

        tags = _conf_tags(dag_runs[0].conf)
        report = _evidence().read_report(tags.get(WAP_RUN_ID_TAG, "")) or {}
        recorded = report.get("airflow_batch_runs")
        states = {(run.dag_id, run.run_id): _state(run.state) for run in dag_runs}
        finished = [_aware(run.end_date) for run in dag_runs if run.end_date is not None]
        all_finished = all(state in _TERMINAL for state in states.values())
        status: str | None = None
        if isinstance(recorded, list):
            expected = {(str(d), str(r)) for d, r in recorded}
            if (
                expected
                and expected <= states.keys()
                and all(states[key] in _TERMINAL for key in expected)
            ):
                failed = any(states[key] != "success" for key in expected)
                status = "failure" if failed else "success"
        elif all_finished and finished:
            now = self._now or datetime.now(UTC)
            if now - max(f for f in finished if f is not None) > ABANDONED_AFTER:
                status = "failure"
        assets = report.get("airflow_batch_assets")
        return AirflowWapRun(
            run_id=batch_id,
            tags=tags,
            status=status,
            asset_selection=[str(a) for a in assets] if isinstance(assets, list) else [],
            location=configured_location(),
            dag_runs=sorted(states),
            started_at=min(
                (_aware(r.start_date) for r in dag_runs if r.start_date is not None),
                default=None,
            ),
            finished_at=max((f for f in finished if f is not None), default=None),
        )

    def terminal_runs(self, *, updated_after: datetime) -> Iterable[Any]:
        recent = self._batches(self._dag_runs(updated_after=updated_after))
        everything = self._batches(self._dag_runs()) if recent else {}
        views = [
            self._view(batch_id, everything.get(batch_id, runs))
            for batch_id, runs in recent.items()
        ]
        return [view for view in views if view.status is not None]

    def terminal_runs_by_id(self, run_ids: list[str]) -> Iterable[Any]:
        wanted = set(run_ids)
        batches = self._batches(self._dag_runs())
        views = [self._view(b, runs) for b, runs in batches.items() if b in wanted]
        return [view for view in views if view.status is not None]

    def runs_with_logical_id(self, logical_run_id: str) -> Iterable[Any]:
        batches = self._batches(
            run
            for run in self._dag_runs()
            if _conf_tags(run.conf).get(WAP_RUN_ID_TAG) == logical_run_id
        )
        return [self._view(batch_id, runs) for batch_id, runs in batches.items()]

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        """Check outcomes from the batch's task summaries (blocking unless declared warn)."""
        from airflow.models.xcom import XComModel
        from airflow.utils.session import create_session

        dag_runs = self._batches(self._dag_runs()).get(run_id)
        if not dag_runs:
            return None
        records: list[dict[str, Any]] = []
        with create_session() as session:
            for dag_run in dag_runs:
                rows = session.execute(
                    XComModel.get_many(
                        run_id=dag_run.run_id, key="return_value", dag_ids=dag_run.dag_id
                    ).with_only_columns(XComModel.task_id, XComModel.value)
                ).all()
                for task_id, value in rows:
                    summary = json.loads(value) if isinstance(value, str | bytes) else value
                    if not isinstance(summary, dict):
                        continue
                    for index, check in enumerate(summary.get("checks") or []):
                        if not isinstance(check, dict):
                            continue
                        severity = str(check.get("severity") or "error").lower()
                        record: dict[str, Any] = {
                            "event_id": (
                                f"airflow-quality:{dag_run.dag_id}:{dag_run.run_id}:"
                                f"{task_id}:{index}"
                            ),
                            "passed": bool(check.get("passed")),
                            "severity": "warn" if severity in {"warn", "warning"} else "error",
                            "blocking": severity not in {"warn", "warning"},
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
    """Observes a batch's outcome for run reconciliation."""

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
        return RunObservation(
            project_id=project_id,
            run_id=view.tags.get(WAP_RUN_ID_TAG, run_id),
            attempt=int(view.tags.get("phlo/attempt") or 1),
            pipeline_name=view.job_name,
            provider="airflow",
            provider_run_id=run_id,
            status="success" if view.status == "success" else "failed",
            started_at=view.started_at,
            finished_at=view.finished_at,
            source=self.name,
        )


def approval_assets(asset_specs: Sequence[Any]) -> frozenset[str]:
    """Asset keys declared with ``approve=True``."""
    from phlo.wap_approval import requires_approval

    return frozenset(spec.key for spec in asset_specs if requires_approval(spec.tags))
