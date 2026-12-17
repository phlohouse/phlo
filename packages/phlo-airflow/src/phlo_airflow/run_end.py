"""Note a DAG run's result as phlo's ``pipeline.run`` event when the run ends.

``phlo logs`` and the observer decide that a run is over, and whether it
failed, from that one event. A run is a whole DAG run (the asset's task and
its checks), so the event comes from the DAG's own success and failure
callbacks, which Airflow calls once per run after its last task.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from phlo import telemetry

from phlo_airflow.runtime import CONF_PARTITION

RUN_EVENT = "pipeline.run"
PRODUCER = "airflow"


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def note_run_end(context: Mapping[str, Any], *, failed: bool) -> None:
    """Emit ``pipeline.run`` for the DAG run in ``context`` (never raises)."""
    try:
        dag_run = context.get("dag_run")
        run_id = getattr(dag_run, "run_id", None) or context.get("run_id")
        if not run_id:
            return
        dag = context.get("dag")
        dag_id = getattr(dag, "dag_id", None) or getattr(dag_run, "dag_id", None)
        conf = getattr(dag_run, "conf", None) or {}
        partition = conf.get(CONF_PARTITION) if isinstance(conf, Mapping) else None
        ended = _as_utc(getattr(dag_run, "end_date", None)) or datetime.now(UTC)
        started = _as_utc(getattr(dag_run, "start_date", None)) or ended
        correlation = {
            key: value
            for key, value in {
                "run_id": str(run_id),
                "job_id": dag_id,
                "job_name": dag_id,
                "partition_key": partition,
            }.items()
            if value
        }
        entity = telemetry.run_entity_for(PRODUCER, run_id)
        telemetry.emit(
            RUN_EVENT,
            category="pipeline",
            outcome="failure" if failed else "success",
            severity="error" if failed else "info",
            correlation=correlation,
            entities={"run": entity} if entity else None,
            attributes={"airflow_state": "failed" if failed else "success"},
            producer=PRODUCER,
            started_at=started,
            ended_at=ended,
            duration_ms=max((ended - started).total_seconds() * 1000.0, 0.0),
        )
        telemetry.flush()
    except Exception:  # noqa: BLE001  # reason: noting the result must never fail the run
        return


def run_succeeded(context: Mapping[str, Any]) -> None:
    """DAG ``on_success_callback``."""
    note_run_end(context, failed=False)


def run_failed(context: Mapping[str, Any]) -> None:
    """DAG ``on_failure_callback``."""
    note_run_end(context, failed=True)
