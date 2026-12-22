"""``phlo materialize``, ``phlo status`` and ``phlo worker`` when DBOS is the orchestrator.

``phlo materialize`` runs the assets in its own process: there is no server to
reach and no container to start. The launch and each finished step are kept in
the run database, so a launch whose terminal was closed or whose machine went
down carries on with ``phlo materialize --resume`` or when ``phlo worker`` runs.
"""

from __future__ import annotations

import contextlib
import sys
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any

import click
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope
from phlo.cli.partitions import parse_partitions


@contextlib.contextmanager
def _answer_only_on_stdout(active: bool) -> Generator[None]:
    """Keep what assets print out of a ``--json`` answer: it goes to stderr meanwhile."""
    if not active:
        yield
        return
    with contextlib.redirect_stdout(sys.stderr):
        yield


@click.command(cls=PhloCommand, help="Materialize assets in this process, with DBOS checkpoints.")
@click.argument("asset_name", required=False)
@click.option(
    "-p",
    "--partition",
    help="Partition date (YYYY-MM-DD), or several separated by commas, built in that order",
)
@click.option(
    "--partition-range",
    help="Build every daily partition from START to END, in order (START..END, both included)",
)
@click.option(
    "--keep-going",
    is_flag=True,
    help="With several partitions, carry on after a failed one",
)
@click.option(
    "--no-default-partition",
    is_flag=True,
    help="Do not default the partition to the latest complete day when --partition is omitted",
)
@click.option(
    "--select",
    help="Assets to run: keys, key+ (and downstream), +key (and upstream), group:, kind:, tag:k=v",
)
@click.option(
    "--no-contract-refresh",
    is_flag=True,
    help="Skip automatic schema contract refresh before materialization",
)
@click.option("--tag", "tags", multiple=True, help="Run tag KEY=VALUE (repeatable)")
@click.option(
    "--resume",
    is_flag=True,
    help="Carry on with launches that were interrupted, keeping their finished steps",
)
@click.option("--dry-run", is_flag=True, help="Show what would run without running it")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def materialize(
    asset_name: str | None,
    partition: str | None,
    partition_range: str | None,
    keep_going: bool,
    no_default_partition: bool,
    select: str | None,
    no_contract_refresh: bool,
    tags: tuple[str, ...],
    resume: bool,
    dry_run: bool,
    output_json: bool,
) -> None:
    """Build the selected assets here, upstream first, independent ones side by side.

    An omitted ``--partition`` builds partitioned assets for the latest
    complete day, as on Dagster. Ctrl-C cancels the launch.
    """
    selection = select or asset_name
    if resume:
        if selection or partition or partition_range or tags:
            raise click.UsageError("--resume carries on with what was launched; pass it alone.")
        with _answer_only_on_stdout(output_json):
            answer, code = _resume(output_json=output_json, dry_run=dry_run)
        _finish(answer, code, output_json=output_json)
        return
    if not selection:
        raise click.UsageError("Provide ASSET_NAME or --select.")
    partitions = parse_partitions(partition, partition_range)
    if not partitions and not no_default_partition:
        from phlo.orchestrators.partition_keys import last_daily_partition_key

        default_key = last_daily_partition_key()
        partitions = [default_key] if default_key else []
    launch_tags = _launch_tags(tags)
    with _answer_only_on_stdout(output_json):
        answer, code = _materialize(
            selection,
            partitions,
            tags=launch_tags,
            keep_going=keep_going,
            refresh=not no_contract_refresh,
            dry_run=dry_run,
            output_json=output_json,
        )
    _finish(answer, code, output_json=output_json)


def _finish(answer: str | None, code: int, *, output_json: bool) -> None:
    if output_json and answer is not None:
        click.echo(answer)
    if code:
        sys.exit(code)


def _launch_tags(tags: tuple[str, ...]) -> dict[str, str]:
    result = {"phlo/trigger": "cli"}
    if user := _launched_by():
        result["phlo/launched_by"] = user
    for tag in tags:
        name, sep, value = tag.partition("=")
        if not sep or not name:
            raise click.UsageError(f"--tag {tag!r}: expected KEY=VALUE.")
        result[name] = value
    return result


def _launched_by() -> str | None:
    """Who runs this CLI: its configured principal, else the local user."""
    import getpass

    from phlo.cli.authorization import CliPrincipalResolver

    subject = CliPrincipalResolver.resolve().subject
    if subject and subject != "anonymous":
        return subject
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return None


def _refresh_contracts(keys: list[str], warnings: list[str], *, quiet: bool) -> None:
    """Refresh the selected ingestion assets' schema contracts, as Dagster runs do."""
    from phlo.cli.commands.schema_migrate import refresh_contracts_for_selection

    try:
        count = refresh_contracts_for_selection(selection=",".join(keys), force=True)
    except Exception as exc:  # noqa: BLE001  # reason: a refresh failure must not stop the run
        warnings.append(f"Schema contract refresh failed: {exc}")
        if not quiet:
            click.echo(f"Warning: {warnings[-1]}", err=True)
        return
    if count and not quiet:
        click.echo(f"Refreshed {count} schema contract(s)")


def _materialize(
    selection: str,
    partitions: list[str],
    *,
    tags: dict[str, str],
    keep_going: bool,
    refresh: bool,
    dry_run: bool,
    output_json: bool,
) -> tuple[str | None, int]:
    from phlo.orchestrators.asset_selection import SelectionError, resolve_selection

    from phlo_dbos.project import load_project, plan_launch

    project = load_project()
    launch_id = uuid.uuid4().hex
    try:
        keys = resolve_selection(selection, list(project.assets.values()))
        plan = plan_launch(
            launch_id,
            project,
            keys,
            partitions,
            job="materialize",
            tags=tags,
            keep_going=keep_going,
        )
    except SelectionError as exc:
        raise click.UsageError(str(exc)) from exc
    if dry_run:
        return _show_plan(selection, partitions, plan, output_json=output_json), 0
    warnings: list[str] = []
    if refresh:
        _refresh_contracts(keys, warnings, quiet=output_json)

    from phlo_dbos import engine

    store = engine.open_store()
    locks = engine.open_locks(store, on_lost=engine.database_lost)
    try:
        if not output_json:
            _mention_interrupted(store, locks)
        # Taken before the launch is recorded, so a worker never sees it unclaimed.
        with engine.claimed(locks, launch_id):
            store.add_launch(launch_id, plan, origin="cli")
            state = engine.run_launch(
                launch_id, project=project, store=store, locks=locks, emit=_printer(output_json)
            )
        return _report(store, [launch_id], selection, warnings, output_json=output_json), (
            0 if state == "success" else 1
        )
    finally:
        with contextlib.suppress(Exception):
            engine.forget_expired(store)
        locks.close()
        store.close()


def _printer(quiet: bool) -> Any:
    from phlo_dbos.console import LaunchPrinter

    return (lambda _record: None) if quiet else LaunchPrinter()


def _show_plan(
    selection: str, partitions: list[str], plan: dict[str, Any], *, output_json: bool
) -> str | None:
    runs = [
        {
            "partition": run["partition"],
            "assets": [asset for unit in run["units"] for asset in unit["assets"]],
        }
        for run in plan["runs"]
    ]
    if output_json:
        return json_envelope(
            data={"selection": selection, "partitions": partitions, "runs": runs},
            status="planned",
            reason_code="materialization_planned",
        )
    click.echo("Dry run - would build:\n")
    for run in runs:
        where = f" [{run['partition']}]" if run["partition"] else ""
        click.echo(f"  {', '.join(run['assets'])}{where}")
    return None


def _interrupted(store: Any, locks: Any) -> list[dict[str, Any]]:
    from phlo_dbos.engine import launch_lock
    from phlo_dbos.locks import is_free

    return [
        launch for launch in store.unfinished() if is_free(locks, launch_lock(launch["launch_id"]))
    ]


def _mention_interrupted(store: Any, locks: Any) -> None:
    count = len(_interrupted(store, locks))
    if count:
        click.echo(
            f"{count} earlier launch(es) were interrupted; carry on with them with: "
            "phlo materialize --resume",
            err=True,
        )


def _resume(*, output_json: bool, dry_run: bool) -> tuple[str | None, int]:
    from phlo_dbos import engine
    from phlo_dbos.project import load_environment, load_project

    load_environment()  # It can say where the run database is.
    store = engine.open_store()
    locks = engine.open_locks(store, on_lost=engine.database_lost)
    try:
        found = _interrupted(store, locks)
        ids = [launch["launch_id"] for launch in found]
        if not found or dry_run:
            if output_json:
                return json_envelope(
                    data={"launches": ids},
                    status="planned" if found else "completed",
                    reason_code="materialization_planned" if found else "nothing_to_resume",
                ), 0
            click.echo(
                f"Would resume {len(found)} launch(es)" if found else "Nothing was interrupted."
            )
            return None, 0
        project = load_project()
        failed = False
        for launch_id in ids:
            with contextlib.suppress(engine.LaunchBusy):  # a worker took it meanwhile
                with engine.claimed(locks, launch_id):
                    state = engine.run_launch(
                        launch_id,
                        project=project,
                        store=store,
                        locks=locks,
                        emit=_printer(output_json),
                    )
                failed = failed or state != "success"
        answer = _report(store, ids, "interrupted launches", [], output_json=output_json)
        return answer, 1 if failed else 0
    finally:
        locks.close()
        store.close()


def _report(
    store: Any, launch_ids: list[str], selection: str, warnings: list[str], *, output_json: bool
) -> str | None:
    """The launches' result: an answer for ``--json``, else closing lines."""
    from phlo.runs.journal import short_run_id

    ended = [store.launch(launch_id) for launch_id in launch_ids]
    runs: list[dict[str, Any]] = []
    for launch_id in launch_ids:
        assets = store.assets_of(launch_id)
        for run in store.runs_of(launch_id):
            runs.append(
                {
                    "run_id": run["run_id"],
                    "partition": run["partition_key"],
                    "state": run["state"],
                    "assets": [
                        {
                            "asset": row["asset"],
                            "partition": row["partition_key"],
                            "state": row["state"],
                            "error": row["error"],
                            "result": row["result"],
                        }
                        for row in assets
                        if row["run_id"] == run["run_id"]
                    ],
                }
            )
    ok = all(launch["state"] == "success" for launch in ended)
    broken = [launch["error"] for launch in ended if launch["error"]]
    failed: dict[str, list[str]] = {}
    for run in runs:
        for row in run["assets"]:
            if row["state"] == "failed":
                named = failed.setdefault(str(row["error"]), [])
                if row["asset"] not in named:
                    named.append(row["asset"])
    failures = [f"{', '.join(assets)}: {error}" for error, assets in failed.items()]
    if output_json:
        return json_envelope(
            data={"selection": selection, "runs": runs},
            errors=broken + failures,
            warnings=warnings,
            reason_code="materialization_completed" if ok else "materialization_failed",
        )
    if ok:
        click.echo(f"\nSuccessfully materialized {selection}")
        return None
    click.echo(f"\nDid not materialize {selection}", err=True)
    for line in [*broken, *failures]:
        # The whole of it was printed when it happened.
        click.echo(f"  {line.splitlines()[0]}", err=True)
    for run in runs:
        if run["state"] == "failed":
            click.echo(f"  More: phlo logs --run {short_run_id(run['run_id'])}", err=True)
    return None


def _when(moment: float | None) -> str:
    if moment is None:
        return "-"
    return datetime.fromtimestamp(moment, UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


@click.command(cls=PhloCommand, help="Show the latest run of each asset and what is unfinished.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def status(output_json: bool) -> None:
    """The newest run of every asset, from the run database, and whether a worker runs."""
    from phlo.runs.journal import short_run_id

    from phlo_dbos import engine
    from phlo_dbos.locks import is_free
    from phlo_dbos.project import load_project
    from phlo_dbos.worker import WORKER_LOCK

    with _answer_only_on_stdout(output_json):
        project = load_project()
    store = engine.open_store()
    locks = engine.open_locks(store)
    try:
        latest = store.latest_assets()
        interrupted = [launch["launch_id"] for launch in _interrupted(store, locks)]
        running = [
            launch["launch_id"]
            for launch in store.unfinished()
            if launch["launch_id"] not in interrupted
        ]
        worker = not is_free(locks, WORKER_LOCK)
    finally:
        locks.close()
        store.close()
    rows: list[dict[str, Any]] = []
    for key in sorted(spec.key for unit in project.units for spec in unit):
        run = latest.get(key)
        state = run["state"] if run else None
        if run and state in {"running", "waiting"} and run["launch_id"] in interrupted:
            state = "interrupted"
        rows.append(
            {
                "asset": key,
                "state": state,
                "run_id": run["run_id"] if run else None,
                "partition": run["partition_key"] if run else None,
                "started_at": run["started_at"] if run else None,
                "finished_at": run["finished_at"] if run else None,
                "error": run["error"] if run else None,
            }
        )
    if output_json:
        click.echo(
            json_envelope(
                data={
                    "orchestrator": "dbos",
                    "worker_running": worker,
                    "assets": rows,
                    "running": running,
                    "interrupted": interrupted,
                }
            )
        )
        return
    width = max([len(row["asset"]) for row in rows] + [5])
    click.echo(f"{'ASSET':<{width}}  {'STATE':<11}  {'FINISHED':<19}  RUN")
    for row in rows:
        run_id = short_run_id(row["run_id"]) if row["run_id"] else "-"
        click.echo(
            f"{row['asset']:<{width}}  {row['state'] or 'never run':<11}  "
            f"{_when(row['finished_at']):<19}  {run_id}"
        )
    click.echo(
        "\nWorker: running" if worker else "\nWorker: not running (schedules need: phlo worker)"
    )
    if running:
        click.echo(f"Running now: {len(running)} launch(es)")
    if interrupted:
        click.echo(
            f"Interrupted: {len(interrupted)} launch(es); carry on with: phlo materialize --resume"
        )


@click.command(cls=PhloCommand, help="Run the project's schedules, watches, alerts and retention.")
def worker() -> None:
    """Stay running and start what is due; restarts itself when the workflows change.

    Also carries on with launches that were interrupted. Stop it with Ctrl-C:
    launches it is running stop too and resume when it next starts.
    """
    from phlo_dbos.worker import supervise

    sys.exit(supervise())
