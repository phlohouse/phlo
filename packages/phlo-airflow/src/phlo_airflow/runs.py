"""Start phlo asset runs on Airflow and wait for them, from inside the stack.

``phlo materialize`` (on the host) runs ``python -m phlo_airflow.runs
materialize ...`` in the scheduler container, which has the project, Airflow's
database and the credentials. The selection is resolved against the project's
assets, each selected asset's DAG is started in dependency order (once per
partition), and each run is awaited before the next starts, so downstream
assets read what upstream ones just wrote.

Selection syntax: asset keys separated by commas or spaces; ``key+`` adds the
assets downstream of ``key``, ``+key`` those upstream; ``group:<name>``,
``kind:<kind>`` and ``tag:<key>=<value>`` select by attribute.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from typing import Any

from phlo.capabilities.specs import AssetSpec

TERMINAL_STATES = {"success", "failed"}
POLL_SECONDS = 2.0


class SelectionError(ValueError):
    """The selection names nothing, or names an asset the project lacks."""


def _closure(start: set[str], edges: dict[str, set[str]]) -> set[str]:
    seen = set(start)
    pending = list(start)
    while pending:
        for nxt in edges.get(pending.pop(), set()):
            if nxt not in seen:
                seen.add(nxt)
                pending.append(nxt)
    return seen


def resolve_selection(selection: str, assets: Sequence[AssetSpec]) -> list[str]:
    """Asset keys ``selection`` names, upstream before downstream."""
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    downstream: dict[str, set[str]] = {}
    for key, deps in upstream.items():
        for dep in deps:
            downstream.setdefault(dep, set()).add(key)
    chosen: set[str] = set()
    terms = [term for term in selection.replace(",", " ").split() if term]
    if not terms:
        raise SelectionError("Name at least one asset to materialize")
    for term in terms:
        if term.startswith("group:"):
            matched = {s.key for s in assets if s.group == term.removeprefix("group:")}
        elif term.startswith("kind:"):
            matched = {s.key for s in assets if term.removeprefix("kind:") in s.kinds}
        elif term.startswith("tag:"):
            name, _, value = term.removeprefix("tag:").partition("=")
            matched = {
                s.key for s in assets if name in s.tags and (not value or s.tags.get(name) == value)
            }
        else:
            key = term.strip("+")
            if key not in by_key:
                raise SelectionError(f"No asset named {key!r} in this project")
            matched = {key}
            if term.endswith("+"):
                matched = _closure(matched, downstream)
            if term.startswith("+"):
                matched |= _closure({key}, upstream)
        if not matched:
            raise SelectionError(f"{term!r} selects no assets")
        chosen |= matched
    # Order by every path between chosen assets, not only direct edges: in
    # ``a,c`` where c reads b and b reads a, a still goes first.
    graph = {key: (_closure({key}, upstream) - {key}) & chosen for key in chosen}
    return list(TopologicalSorter(graph).static_order())


@dataclass
class PlannedRun:
    """One DAG run ``phlo materialize`` starts."""

    dag_id: str
    assets: list[str]
    partition: str | None
    run_id: str | None = None
    state: str | None = None
    tasks: dict[str, str] = field(default_factory=dict)
    summary: Any = None


def plan_runs(
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    dag_ids: dict[str, str],
    partitions: Sequence[str | None],
) -> list[PlannedRun]:
    """One run per DAG (an asset, or a group sharing one DAG), in order.

    Partitioned assets run once per partition. Unpartitioned ones run once:
    before the partitions when nothing partitioned is upstream of them in the
    selection, otherwise after the last partition.
    """
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    partitioned = [key for key in keys if by_key[key].partitions is not None]
    after = {
        key
        for key in keys
        if key not in partitioned and _closure({key}, upstream) & set(partitioned)
    }
    before = [key for key in keys if key not in partitioned and key not in after]

    runs: list[PlannedRun] = []

    def add(batch: Sequence[str], partition: str | None) -> None:
        seen: dict[str, PlannedRun] = {}
        for key in batch:
            dag_id = dag_ids[key]
            if dag_id in seen:
                seen[dag_id].assets.append(key)
                continue
            seen[dag_id] = PlannedRun(dag_id=dag_id, assets=[key], partition=partition)
            runs.append(seen[dag_id])

    add(before, None)
    if partitioned:
        for partition in partitions:
            add(partitioned, partition)
    add([key for key in keys if key in after], None)
    return runs


def _conf(run: PlannedRun, tags: dict[str, str]) -> dict[str, Any]:
    # A group DAG runs only the selected assets of its group.
    conf: dict[str, Any] = {"tags": {"phlo/trigger": "cli", **tags}, "assets": list(run.assets)}
    if run.partition:
        conf["partition"] = run.partition
    return conf


def _trigger(run: PlannedRun, tags: dict[str, str]) -> None:
    from airflow.api.common.trigger_dag import trigger_dag
    from airflow.utils.types import DagRunTriggeredByType

    dag_run = trigger_dag(
        run.dag_id,
        triggered_by=DagRunTriggeredByType.CLI,
        conf=_conf(run, tags),
        note="Started by phlo materialize",
    )
    if dag_run is None:
        raise RuntimeError(f"Airflow did not start {run.dag_id}")
    run.run_id = dag_run.run_id


def _observe(run: PlannedRun) -> None:
    from airflow.models.dagrun import DagRun
    from airflow.models.taskinstance import TaskInstance
    from airflow.models.xcom import XComModel
    from airflow.utils.session import create_session

    with create_session() as session:
        dag_run = (
            session.query(DagRun)
            .filter(DagRun.dag_id == run.dag_id, DagRun.run_id == run.run_id)
            .one_or_none()
        )
        if dag_run is None:
            return
        run.state = str(getattr(dag_run.state, "value", dag_run.state))
        for ti in session.query(TaskInstance).filter(
            TaskInstance.dag_id == run.dag_id, TaskInstance.run_id == run.run_id
        ):
            run.tasks[ti.task_id] = str(getattr(ti.state, "value", ti.state) or "queued")
        if run.state in TERMINAL_STATES and run.run_id is not None:
            row = session.execute(
                XComModel.get_many(
                    run_id=run.run_id,
                    key="return_value",
                    task_ids="materialize",
                    dag_ids=run.dag_id,
                ).with_only_columns(XComModel.value)
            ).first()
            if row is not None:
                value = row[0]
                run.summary = json.loads(value) if isinstance(value, str | bytes) else value


def _wait(run: PlannedRun, timeout: float, emit: Any) -> None:
    deadline = time.monotonic() + timeout
    reported: dict[str, str] = {}
    while True:
        _observe(run)
        for task, state in sorted(run.tasks.items()):
            if reported.get(task) != state:
                reported[task] = state
                emit({"event": "task", "dag_id": run.dag_id, "task": task, "state": state})
        if run.state in TERMINAL_STATES:
            return
        if time.monotonic() > deadline:
            run.state = "timeout"
            return
        time.sleep(POLL_SECONDS)


def _load() -> tuple[list[AssetSpec], dict[str, str]]:
    from phlo.orchestrators.workflows import load_workflow_specs

    from phlo_airflow.dags import asset_dag_ids
    from phlo_airflow.loader import project_paths

    specs = load_workflow_specs(project_paths()[1])
    return specs.assets, asset_dag_ids(specs.assets)


def _refresh_contracts(keys: Sequence[str], emit: Any) -> None:
    """Refresh the selected ingestion assets' schema contracts, as Dagster runs do.

    A failed refresh is reported and the run goes on against the contracts on
    disk, the same as on Dagster.
    """
    from phlo.cli.commands.schema_migrate import refresh_contracts_for_selection

    try:
        count = refresh_contracts_for_selection(selection=",".join(keys), force=True)
    except Exception as exc:  # noqa: BLE001  # reason: a refresh failure must not stop the run
        emit({"event": "warning", "message": f"Schema contract refresh failed: {exc}"})
        return
    if count:
        emit({"event": "contracts_refreshed", "count": count})


def materialize(
    selection: str,
    partitions: Sequence[str | None],
    *,
    tags: dict[str, str],
    keep_going: bool,
    timeout: float,
    emit: Any,
    refresh_contracts: bool = True,
    wait: bool = False,
    launched_by: str | None = None,
) -> int:
    """Start and await the selected runs; 0 when all succeeded.

    With ``wait`` on a WAP project, 0 only once the batch was published:
    the wait follows its report for up to ``timeout`` seconds after the runs.
    """
    assets, dag_ids = _load()
    keys = resolve_selection(selection, assets)
    if refresh_contracts:
        _refresh_contracts(keys, emit)
    runs = plan_runs(keys, assets, dag_ids, partitions)
    emit(
        {
            "event": "plan",
            "runs": [
                {"dag_id": r.dag_id, "assets": r.assets, "partition": r.partition} for r in runs
            ],
        }
    )
    try:
        batch = _start_wap_batch(keys, emit, launched_by=launched_by, timeout=timeout)
    except Exception as exc:  # noqa: BLE001  # reason: reported as the run's error; nothing ran
        emit({"event": "error", "message": f"Write-Audit-Publish launch failed: {exc}"})
        return 1
    run_tags = {**tags, **batch.tags} if batch is not None else tags
    failed = 0
    finished = False
    try:
        failed = _run_all(
            runs,
            run_tags,
            keep_going=keep_going,
            timeout=timeout,
            emit=emit,
            before_each=(lambda: _extend_wap_deadline(batch, timeout)) if batch else None,
        )
        finished = True
    finally:
        if batch is not None:
            # Interrupted (Ctrl-C, a lost link) before every planned run
            # started: the batch is incomplete and never publishes part of the
            # selection. Runs it did start carry on and are judged as usual.
            complete = finished or all(run.run_id for run in runs)
            _finish_wap_batch(batch, runs, emit, complete=complete)
    if batch is not None and wait:
        return _wait_for_publication(batch, failed=bool(failed), timeout=timeout, emit=emit)
    return 1 if failed else 0


def _wait_for_publication(batch: Any, *, failed: bool, timeout: float, emit: Any) -> int:
    """Follow the batch's WAP report until it is published, blocked or failed."""
    from phlo.orchestrators.wap.wait import RunEnded, wait_for_wap_outcome

    ended = (
        RunEnded(
            reason_code="airflow_run_failed",
            message="An Airflow run of the batch did not succeed; nothing was published.",
        )
        if failed
        else None
    )
    outcome = wait_for_wap_outcome(
        logical_run_id=batch.launch.logical_run_id,
        run_id=batch.batch_id,
        timeout_seconds=timeout,
        # Failed runs never publish; the report still says why if promotion got there first.
        run_ended=lambda: ended,
    )
    emit({"event": "wap_outcome", **outcome.to_dict()})
    return 0 if outcome.published else 1


def _start_wap_batch(
    keys: Sequence[str],
    emit: Any,
    *,
    launched_by: str | None = None,
    timeout: float = 6 * 3600,
) -> Any:
    """Stage the selection on one Write-Audit-Publish ref, when the project uses WAP.

    Two runs that write the same table cannot both publish, so a batch of
    assets a schedule, watch or person is still running waits for that run
    and stages on what it published (``phlo.orchestrators.wap.serial``).
    """
    import uuid

    from phlo.orchestrators.wap.serial import waiting_in_line

    from phlo_airflow import wap

    if not wap.wap_enabled():
        return None
    logical_run_id = f"airflow-{uuid.uuid4().hex[:20]}"
    with waiting_in_line(
        logical_run_id,
        keys,
        timeout_seconds=timeout,
        on_wait=lambda blockers: emit(
            {"event": "wap_waiting", "logical_run_id": logical_run_id, "waiting_for": blockers}
        ),
    ):
        batch = wap.start_batch(
            keys,
            logical_run_id=logical_run_id,
            tags={"phlo/launched_by": launched_by} if launched_by else None,
        )
    emit(
        {
            "event": "wap_staged",
            "batch_id": batch.batch_id,
            "logical_run_id": batch.launch.logical_run_id,
            "branch": batch.launch.branch,
            "strategy": batch.launch.strategy,
        }
    )
    return batch


def _extend_wap_deadline(batch: Any, timeout: float) -> None:
    from phlo_airflow import wap

    wap.extend_deadline(batch, timeout)


def _finish_wap_batch(
    batch: Any, runs: Sequence[PlannedRun], emit: Any, *, complete: bool = True
) -> None:
    from phlo_airflow import wap

    wap.finish_batch(batch, [(run.dag_id, run.run_id) for run in runs], complete=complete)
    emit(
        {
            "event": "wap_batch_finished",
            "batch_id": batch.batch_id,
            "branch": batch.launch.branch,
            "message": "Staged; phlo publishes once the runs succeeded and blocking checks passed.",
        }
    )


def _run_all(
    runs: Sequence[PlannedRun],
    tags: dict[str, str],
    *,
    keep_going: bool,
    timeout: float,
    emit: Any,
    before_each: Any = None,
) -> int:
    failed = 0
    for run in runs:
        if before_each is not None:
            before_each()
        _trigger(run, tags)
        emit(
            {
                "event": "started",
                "dag_id": run.dag_id,
                "run_id": run.run_id,
                "assets": run.assets,
                "partition": run.partition,
            }
        )
        _wait(run, timeout, emit)
        emit(
            {
                "event": "finished",
                "dag_id": run.dag_id,
                "run_id": run.run_id,
                "assets": run.assets,
                "partition": run.partition,
                "state": run.state,
                "tasks": run.tasks,
                "summary": run.summary,
            }
        )
        if run.state != "success":
            failed += 1
            if not keep_going:
                break
    return failed


def status(emit: Any) -> int:
    """The newest run of each phlo DAG."""
    from airflow.models.dagrun import DagRun
    from airflow.utils.session import create_session

    assets, dag_ids = _load()
    by_dag: dict[str, list[str]] = {}
    for key, dag_id in dag_ids.items():
        by_dag.setdefault(dag_id, []).append(key)
    with create_session() as session:
        for dag_id, keys in sorted(by_dag.items()):
            latest = (
                session.query(DagRun)
                .filter(DagRun.dag_id == dag_id)
                .order_by(DagRun.run_after.desc())
                .first()
            )
            emit(
                {
                    "event": "asset_status",
                    "dag_id": dag_id,
                    "assets": sorted(keys),
                    "state": str(getattr(latest.state, "value", latest.state)) if latest else None,
                    "run_id": latest.run_id if latest else None,
                    "finished_at": latest.end_date.isoformat()
                    if latest and latest.end_date
                    else None,
                }
            )
    return 0


def _emit(record: dict[str, Any]) -> None:
    print(json.dumps(record, default=str), flush=True)


def main(argv: Iterable[str] | None = None) -> int:
    from phlo.cli.launcher_link import stop_with_launcher

    # Started by ``phlo materialize`` on the host: stop when it does.
    stop_with_launcher()
    parser = argparse.ArgumentParser(prog="python -m phlo_airflow.runs")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("materialize")
    run.add_argument("selection")
    run.add_argument("--partition", action="append", default=[])
    run.add_argument("--tag", action="append", default=[])
    run.add_argument("--keep-going", action="store_true")
    run.add_argument("--timeout", type=float, default=6 * 3600)
    run.add_argument("--no-contract-refresh", action="store_true")
    run.add_argument("--wait", action="store_true")
    run.add_argument("--launched-by")
    commands.add_parser("status")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "status":
            return status(_emit)
        tags = dict(tag.split("=", 1) for tag in args.tag if "=" in tag)
        return materialize(
            args.selection,
            args.partition or [None],
            tags=tags,
            keep_going=args.keep_going,
            timeout=args.timeout,
            emit=_emit,
            refresh_contracts=not args.no_contract_refresh,
            wait=args.wait,
            launched_by=args.launched_by,
        )
    except SelectionError as exc:
        _emit({"event": "error", "message": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
