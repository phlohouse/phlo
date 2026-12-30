"""Run assets on a private copy of the lakehouse (``PrivateRunOrchestrator``).

The run is an ordinary launch: planned, retried and limited like any other, in
a process of its own. Only its run database is a temporary one, so the
project's never hears of it: no load is noted for the live assets, and neither
the worker nor the Observatory sees a run. The run journal does record it, so
``phlo logs`` shows it, marked as a private copy.

``python -m phlo_dbos.private_run REQUEST RESULT`` is the process that runs it;
both arguments are JSON files.
"""

from __future__ import annotations

import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.orchestrators.private_runs import answer_request, note_private_run, run_in_child

from phlo_dbos.settings import DbosSettings, get_settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from phlo.capabilities.interfaces import PrivateRunResult

    from phlo_dbos.project import Project

logger = get_logger(__name__)

JOB = "try"


def run_privately(
    assets: Sequence[str], *, ref: str, partition: str | None = None
) -> PrivateRunResult:
    """Run exactly ``assets`` on ``ref`` in a child process and return how each ended."""
    return run_in_child(
        "phlo_dbos.private_run", assets, ref=ref, partition=partition, orchestrator="DBOS"
    )


def _partition(project: Project, keys: Sequence[str], asked: str | None) -> str | None:
    """The partition to build: the one asked for, else the latest complete day."""
    from phlo.orchestrators.partition_keys import last_daily_partition_key

    if not any(project.assets[key].partitions is not None for key in keys):
        if asked:
            raise SystemExit("A partition was given, but none of the assets are partitioned")
        return None
    return asked or last_daily_partition_key()


def summarise(keys: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """How each of ``keys`` ended, from what the run database says about it."""
    known = {row["asset"]: row for row in rows}
    outcomes = []
    for key in keys:
        row = known[key]
        failed = row["state"] not in {"success", "skipped", "waiting"}
        started, ended = row["started_at"], row["finished_at"]
        result = row["result"] or {}
        measured = [
            float(took)
            for entry in result.get("materializations", ())
            if isinstance(
                took := (entry.get("metadata") or {}).get("transform_duration_ms"), (int, float)
            )
        ]
        outcomes.append(
            {
                "key": key,
                "status": "failed" if failed else row["state"].replace("waiting", "skipped"),
                "duration_seconds": (
                    # Models built together share their step's time; each says its own.
                    sum(measured) / 1000
                    if measured
                    else ended - started
                    if started and ended
                    else None
                ),
                "error": (row["error"] or "the run did not say why") if failed else None,
                "failed_checks": sorted(
                    check["check"]
                    for check in result.get("checks", ())
                    if not check["passed"] and not (check.get("metadata") or {}).get("not_run")
                ),
            }
        )
    return outcomes


def next_scheduled_run(
    project: Project, keys: Sequence[str], settings: DbosSettings, now: datetime
) -> datetime | None:
    """When a schedule nobody stopped next builds one of ``keys``; None when none does."""
    from phlo.backup import cron
    from phlo.config.project import project_timezone

    from phlo_dbos import engine
    from phlo_dbos.schedules import schedule_job, stopped_cursor

    zone = project_timezone()
    due: dict[str, datetime] = {}
    for key in keys:
        run = project.assets[key].run
        if run is not None and run.cron:
            schedule = cron.parse(run.cron)
            due[schedule.expression] = schedule.next_instant(now, zone)
    if not due:
        return None
    store = engine.open_store(settings)
    try:
        running = [
            moment
            for expression, moment in due.items()
            if not store.cursor(stopped_cursor(schedule_job(expression)))
        ]
    finally:
        store.close()
    return min(running, default=None)


def _execute(request: Mapping[str, Any]) -> dict[str, Any]:
    from phlo_dbos import engine
    from phlo_dbos.project import load_project, plan_launch

    project = load_project()
    keys = [str(key) for key in request["assets"]]
    if missing := [key for key in keys if key not in project.assets]:
        raise SystemExit(f"The project does not have {', '.join(missing)}")
    partition = _partition(project, keys, request["partition"])
    launch_id = uuid.uuid4().hex
    plan = plan_launch(
        launch_id,
        project,
        keys,
        [partition] if partition else [],
        job=JOB,
        tags={"phlo/ref": request["ref"], "phlo/private_run": "true"},
    )
    run_id = plan["runs"][0]["run_id"]
    live = get_settings()
    note_private_run(run_id, producer="dbos")
    with tempfile.TemporaryDirectory(prefix="phlo-dbos-private-") as scratch:
        url = f"sqlite:///{Path(scratch) / 'runs.sqlite'}"
        settings = live.model_copy(update={"phlo_dbos_database_url": url})
        store = engine.open_store(settings)
        locks = engine.open_locks(store)
        try:
            with engine.claimed(locks, launch_id):
                store.add_launch(launch_id, plan, origin="cli")
                engine.run_launch(
                    launch_id,
                    project=project,
                    store=store,
                    locks=locks,
                    emit=lambda _event: None,
                    settings=settings,
                )
            launch, rows = store.launch(launch_id), store.assets_of(launch_id)
        finally:
            locks.close()
            store.close()
    scheduled = None
    try:
        scheduled = next_scheduled_run(project, keys, live, datetime.now(UTC))
    except Exception:  # noqa: BLE001  # reason: a note for the user, never worth failing the run
        logger.warning("private_run_schedules_unreadable", exc_info=True)
    return {
        "run_id": run_id,
        "partition": partition,
        "assets": summarise(keys, rows),
        "error": launch["error"] if launch else None,
        "next_scheduled": scheduled.isoformat() if scheduled else None,
    }


if __name__ == "__main__":
    sys.exit(answer_request(_execute))
