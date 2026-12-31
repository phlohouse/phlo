"""``phlo run``, ``phlo status`` and ``phlo worker`` when DBOS is the orchestrator.

``phlo run`` runs the assets in its own process: there is no server to
reach and no container to start, unless the project's stack has the
``dbos-worker`` service, in whose container the command then runs
(:mod:`phlo_dbos.stack`). The launch and each finished step are kept in
the run database, so a launch whose terminal was closed or whose machine went
down carries on with ``phlo run --resume`` or when ``phlo worker`` runs.
"""

from __future__ import annotations

import contextlib
import sys
import uuid
from collections.abc import Callable, Generator, Sequence
from datetime import UTC, datetime
from typing import Any

import click
from phlo.cli import show
from phlo.cli.backfill import Backfill, backfill_command
from phlo.cli.contract import PhloCommand
from phlo.cli.full_refresh import full_refresh_option, refuse_full_refresh_of_a_day
from phlo.cli.output import json_envelope, only_looks
from phlo.cli.partitions import parse_partitions
from phlo.cli.run_result import running, say_failed, say_ran
from phlo.cli.starts_runs import starts_runs
from phlo.orchestrators.backfills import BACKFILL_ENDS_TOGETHER_TAG

_WAIT_SECONDS = 3600.0


@contextlib.contextmanager
def _answer_only_on_stdout(active: bool) -> Generator[None]:
    """Keep what assets print out of a ``--json`` answer: it goes to stderr meanwhile."""
    if not active:
        yield
        return
    with contextlib.redirect_stdout(sys.stderr):
        yield


@click.command(
    "run", cls=PhloCommand, help="Run assets in this process, and carry on after an interruption."
)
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
    help="Do not refresh schema contracts before the run",
)
@click.option("--tag", "tags", multiple=True, help="Run tag KEY=VALUE (repeatable)")
@full_refresh_option
@click.option(
    "--resume",
    is_flag=True,
    help="Carry on with launches that were interrupted, keeping their finished steps",
)
@click.option(
    "--wait",
    is_flag=True,
    help="With write-audit-publish, wait until the data is live; exit non-zero otherwise",
)
@click.option(
    "--timeout",
    type=click.FloatRange(min=1),
    help="With --wait, seconds to wait for publication once the assets are built (default 3600)",
)
@click.option("--dry-run", is_flag=True, help="Show what would run without running it")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@click.pass_context
@starts_runs
def run_assets(
    ctx: click.Context,
    asset_name: str | None,
    partition: str | None,
    partition_range: str | None,
    keep_going: bool,
    no_default_partition: bool,
    select: str | None,
    no_contract_refresh: bool,
    tags: tuple[str, ...],
    full_refresh: bool,
    resume: bool,
    wait: bool,
    timeout: float | None,
    dry_run: bool,
    output_json: bool,
) -> None:
    """Build the selected assets here, upstream first, independent ones side by side.

    An omitted ``--partition`` builds partitioned assets for the latest
    complete day, as on Dagster; ``--full-refresh`` builds no day at all but
    whole tables. Ctrl-C cancels the launch.
    """
    from phlo_dbos.stack import handed_to_worker, run_in_worker

    if asset_name and select:
        raise click.UsageError("Give ASSET_NAME or --select, not both.")
    if timeout is not None and not wait:
        raise click.UsageError("--timeout applies to --wait.")
    selection = select or asset_name
    wait_seconds = (timeout or _WAIT_SECONDS) if wait else None
    if handed_to_worker():
        run_in_worker(ctx, launched_by=_launched_by())
        return
    if resume:
        if selection or partition or partition_range or tags or full_refresh:
            raise click.UsageError("--resume carries on with what was launched; pass it alone.")
        with (
            _answer_only_on_stdout(output_json),
            _at_work("what stopped half way", dry_run),
        ):
            answer, code = _resume(output_json=output_json, dry_run=dry_run, wait=wait_seconds)
            if not output_json:
                _finish(answer, code, output_json=False)
        _finish(answer, code, output_json=output_json)
        return
    if not selection:
        raise click.UsageError("Provide ASSET_NAME or --select.")
    partitions = parse_partitions(partition, partition_range)
    refuse_full_refresh_of_a_day(full_refresh, partitions)
    if not partitions and not no_default_partition and not full_refresh:
        from phlo.orchestrators.partition_keys import last_daily_partition_key

        default_key = last_daily_partition_key()
        partitions = [default_key] if default_key else []
    launch_tags = _launch_tags(tags)
    with _answer_only_on_stdout(output_json), _at_work(selection, dry_run):
        answer, code = _materialize(
            selection,
            partitions,
            tags=launch_tags,
            full_refresh=full_refresh,
            keep_going=keep_going,
            refresh=not no_contract_refresh,
            wait=wait_seconds,
            dry_run=dry_run,
            output_json=output_json,
        )
        if not output_json:
            # Inside, so that the steps stay when something failed.
            _finish(answer, code, output_json=False)
    _finish(answer, code, output_json=output_json)


def _at_work(selection: str, dry_run: bool) -> contextlib.AbstractContextManager[Any]:
    return contextlib.nullcontext() if dry_run else show.working(running(selection))


def _forward_backfill(ctx: click.Context) -> bool:
    from phlo_dbos.stack import handed_to_worker, run_in_worker

    if not handed_to_worker():
        return False
    run_in_worker(ctx, launched_by=_launched_by())
    return True


def _backfill(request: Backfill, ended: list[tuple[str | None, bool]]) -> int:
    """Build the days as one launch, so models that read them all run once, after them."""
    # Its runs are one launch, which is cancelled as one.
    together = {**request.tags, BACKFILL_ENDS_TOGETHER_TAG: "true"} if request.tags else {}
    with _answer_only_on_stdout(request.output_json), _at_work(request.selection, request.dry_run):
        answer, code = _materialize(
            request.selection,
            request.partitions,
            tags={**_launch_tags(()), **together},
            keep_going=True,
            refresh=True,
            wait=request.timeout or _WAIT_SECONDS,
            dry_run=request.dry_run,
            output_json=request.output_json,
            ended=ended,
            keep=request.keep,
            parallel=request.parallel,
        )
    if request.output_json and answer is not None:
        show.raw(answer)
    return code


backfill = backfill_command(
    _backfill, forward=_forward_backfill, timeout_needs_wap=True, fetches_ahead=True
)


def _finish(answer: str | None, code: int, *, output_json: bool) -> None:
    if output_json and answer is not None:
        show.raw(answer)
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

    from phlo_dbos.settings import get_process_settings

    if given := get_process_settings().phlo_dbos_launched_by:
        return given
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
    except Exception as exc:  # reason: a refresh failure must not stop the run
        warnings.append(f"Schema contract refresh failed: {exc}")
        if not quiet:
            show.warning(f"{warnings[-1]}")
        return
    if count and not quiet:
        show.detail(f"Refreshed {show.count(count, 'schema contract')}")


def _materialize(
    selection: str,
    partitions: list[str],
    *,
    tags: dict[str, str],
    keep_going: bool,
    refresh: bool,
    wait: float | None,
    dry_run: bool,
    output_json: bool,
    full_refresh: bool = False,
    ended: list[tuple[str | None, bool]] | None = None,
    keep: Callable[[], None] | None = None,
    parallel: int = 1,
) -> tuple[str | None, int]:
    """Plan, record and run one launch; ``ended`` receives each run's day and success.

    A launch that is stopped ends this process. ``keep`` is called before that.
    """
    from phlo.capabilities.asset_roles import supports_full_refresh
    from phlo.orchestrators.asset_selection import (
        SelectionError,
        plan_full_refresh,
    )
    from phlo.orchestrators.turned_off import left_out_words, resolve_launch

    from phlo_dbos import engine
    from phlo_dbos.project import load_project, plan_launch

    with engine.interrupt_kept():
        project = load_project()
    launch_id = uuid.uuid4().hex
    try:
        keys, left_out = resolve_launch(selection, list(project.assets.values()))
        if full_refresh:
            able = {key for key, spec in project.assets.items() if supports_full_refresh(spec)}
            tags = {**tags, **plan_full_refresh(keys, able)}
        plan = plan_launch(
            launch_id,
            project,
            keys,
            partitions,
            job="materialize",
            tags=tags,
            keep_going=keep_going,
            parallel=parallel,
        )
    except SelectionError as exc:
        raise click.UsageError(str(exc)) from exc
    warnings = [left_out_words(left_out)] if left_out else []
    if parallel > 1 and not any(engine.fetches(run) for run in plan["runs"]):
        warnings.append(
            "Nothing here can be read ahead of its turn, so the days are built one at a time: "
            "only loads can that read a source and no other table."
        )
    if not output_json:
        for warning in warnings:
            show.warning(warning)
    if dry_run:
        return _show_plan(
            selection,
            partitions,
            plan,
            warnings,
            full_refresh=full_refresh,
            output_json=output_json,
        ), 0
    if full_refresh and not output_json:
        show.detail(f"Rebuilding from scratch: {', '.join(keys)}")
    if refresh:
        with engine.interrupt_kept():
            _refresh_contracts(keys, warnings, quiet=output_json)

    store = engine.open_store()
    locks = engine.open_locks(store, on_lost=engine.database_lost)
    held: bool | None = None
    printed = _printer(output_json)
    if not output_json:
        _expect(plan)

    def emit(event: dict[str, Any]) -> None:
        printed(event)
        if event["event"] == "stopped" and ended is not None and keep is not None:
            ended.extend(_ended(store, launch_id, held))
            keep()

    try:
        if not output_json:
            _mention_interrupted(store, locks)
        # Taken before the launch is recorded, so a worker never sees it unclaimed.
        with engine.claimed(locks, launch_id):
            store.add_launch(launch_id, plan, origin="cli")
            state = engine.run_launch(
                launch_id, project=project, store=store, locks=locks, emit=emit
            )
        outcomes, held = _outcomes(store, locks, project, [launch_id], wait)
        answer = _report(
            store, [launch_id], selection, warnings, outcomes, printed, output_json=output_json
        )
        return answer, 0 if state == "success" and not held else 1
    finally:
        if ended is not None:
            ended += _ended(store, launch_id, held)
        with contextlib.suppress(Exception):
            engine.forget_expired(store)
        locks.close()
        store.close()


def _expect(plan: dict[str, Any]) -> None:
    """List what comes before it begins, by the name that the events use for it."""
    for run in plan["runs"]:
        where = f" {run['partition']}" if run["partition"] else ""
        for unit in run["units"]:
            name = f"{', '.join(unit['assets'])}{where}"
            show.item(name, "to come", title=name)


def _ended(store: Any, launch_id: str, held: bool | None) -> list[tuple[str | None, bool]]:
    """Each run's day and whether readers have it; a staged run counts once it is published."""
    from phlo_dbos import wap

    runs = store.runs_of(launch_id)
    if not runs:
        return []
    staged = wap.WAP_RUN_ID_TAG in store.launch(launch_id)["plan"]["tags"]
    readable = not staged if held is None else not held
    return [(run["partition_key"], readable and run["state"] == "success") for run in runs]


def _printer(quiet: bool) -> Any:
    from phlo_dbos.console import LaunchSteps

    return (lambda _record: None) if quiet else LaunchSteps()


def _show_plan(
    selection: str,
    partitions: list[str],
    plan: dict[str, Any],
    warnings: Sequence[str] = (),
    *,
    full_refresh: bool,
    output_json: bool,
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
            data={
                "selection": selection,
                "partitions": partitions,
                "full_refresh": full_refresh,
                "runs": runs,
            },
            warnings=warnings,
            status="planned",
            reason_code="run_planned",
        )
    how = "rebuild from scratch, replacing each whole table" if full_refresh else "build"
    show.heading(f"This would {how}")
    show.line()
    show.table(
        ["Partition", "Assets"],
        [[run["partition"] or "all", ", ".join(run["assets"])] for run in runs],
    )
    show.note("\nNothing ran: this only looked.")
    return None


_FRESHNESS_WORDS = {
    "fresh": "fresh",
    "warning": "getting old",
    "stale": "stale",
    "turned_off": "turned off",
}


_NOTHING_WRONG = frozenset({"fresh", "warning", "no_limit", "turned_off"})


def _freshness(spec: Any, state: str | None, loaded: float | None) -> str:
    """How the table stands by its own limit, or why there is nothing to judge."""
    from phlo.orchestrators.asset_schedules import freshness, with_named_limits
    from phlo.orchestrators.turned_off import is_turned_off

    if spec is not None and is_turned_off(spec):
        return "turned_off"
    if state == "failed":
        return "failed"
    if loaded is None:
        return "never_run"
    run = with_named_limits([spec])[0].run if spec is not None else None
    if run is None:
        return "no_limit"
    cron = run.cron if run.isolated_write is None else None
    at = datetime.fromtimestamp(loaded, UTC)
    return freshness(run.freshness_hours, cron, at, datetime.now(UTC))


def _mention_interrupted(store: Any, locks: Any) -> None:
    from phlo_dbos.interrupted import interrupted_launches

    count = len(interrupted_launches(store, locks))
    if count:
        show.warning(
            f"{show.count(count, 'earlier launch', 'earlier launches')} stopped half way. "
            "Go on with phlo run --resume."
        )


def _outcomes(
    store: Any,
    locks: Any,
    project: Any,
    launch_ids: list[str],
    wait: float | None,
) -> tuple[list[dict[str, Any]], bool]:
    """What became of staged launches, and whether that makes the command fail.

    A launch that waits for a person's approval did what it could, so it only
    fails the command with ``--wait``, as does one not published in time.
    """
    from phlo_dbos import wap

    found: list[dict[str, Any]] = []
    failed = False
    for launch_id in launch_ids:
        launch = store.launch(launch_id)
        if wap.WAP_RUN_ID_TAG not in launch["plan"]["tags"]:
            continue
        ended = wap.outcome(launch)
        if ended is None and wait is not None:
            ended = wap.wait_until_settled(store, locks, project, launch, wait)
        if ended is not None:
            found.append(ended.to_dict())
            waits_for_person = ended.reason_code == wap.APPROVAL_REQUIRED
            failed |= not ended.published and (wait is not None or not waits_for_person)
    return found, failed


def _resume(*, output_json: bool, dry_run: bool, wait: float | None) -> tuple[str | None, int]:
    from phlo_dbos import engine
    from phlo_dbos.interrupted import interrupted_launches
    from phlo_dbos.project import load_environment, load_project

    load_environment()  # It can say where the run database is.
    store = engine.open_store()
    locks = engine.open_locks(store, on_lost=engine.database_lost)
    try:
        found = interrupted_launches(store, locks)
        ids = [launch["launch_id"] for launch in found]
        if not found or dry_run:
            if output_json:
                return json_envelope(
                    data={"launches": ids},
                    status="planned" if found else "completed",
                    reason_code="run_planned" if found else "nothing_to_resume",
                ), 0
            if found:
                show.line(f"This would go on with {show.count(len(found), 'launch', 'launches')}.")
            else:
                show.done("Nothing to go on with: no launch stopped half way")
            return None, 0
        project = load_project()
        failed = False
        printed = _printer(output_json)
        for launch_id in ids:
            with contextlib.suppress(engine.LaunchBusy):  # a worker took it meanwhile
                with engine.claimed(locks, launch_id):
                    state = engine.run_launch(
                        launch_id,
                        project=project,
                        store=store,
                        locks=locks,
                        emit=printed,
                    )
                failed = failed or state != "success"
        outcomes, held = _outcomes(store, locks, project, ids, wait)
        named = show.count(len(ids), "interrupted launch", "interrupted launches")
        answer = _report(store, ids, named, [], outcomes, printed, output_json=output_json)
        return answer, 1 if failed or held else 0
    finally:
        locks.close()
        store.close()


def _report(
    store: Any,
    launch_ids: list[str],
    selection: str,
    warnings: list[str],
    outcomes: list[dict[str, Any]],
    came_to: Any,
    *,
    output_json: bool,
) -> str | None:
    """The launches' result: an answer for ``--json``, else closing lines."""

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
    days = [(run["partition"], run["state"]) for run in runs if run["partition"]]
    failures = [f"{', '.join(assets)}: {error}" for error, assets in failed.items()]
    if output_json:
        return json_envelope(
            data={
                "selection": selection,
                "runs": runs,
                **({"wap": outcomes} if outcomes else {}),
            },
            errors=broken + failures,
            warnings=warnings,
            reason_code="run_completed" if ok else "run_failed",
        )
    if ok:
        say_ran(
            selection,
            assets=len({row["asset"] for run in runs for row in run["assets"]}),
            partitions=[run["partition"] for run in runs if run["partition"]],
            rows=came_to.rows,
            checks=came_to.checks,
            failed=[
                f"{check} of {asset}" + (f": {why}" if why else "")
                for (asset, check), why in came_to.failed.items()
            ],
            live=_what_became(outcomes or ([came_to.outcome] if came_to.outcome else [])),
            run_id=runs[0]["run_id"] if len(runs) == 1 else None,
        )
        return None
    say_failed(
        selection,
        [*broken, *failures],
        run_ids=[run["run_id"] for run in runs if run["state"] == "failed"],
        asset=next((names[0] for names in failed.values()), None),
        **(
            {
                "partitions": [day for day, state in days if state != "success"],
                "finished": [day for day, state in days if state == "success"],
            }
            if len(days) > 1
            else {}
        ),
    )
    return None


def _what_became(outcomes: list[dict[str, Any]]) -> str | None:
    """Whether readers have the new data, for a launch that wrote to a private copy."""
    from phlo_dbos.console import outcome_lines

    return "\n".join(line.strip() for ended in outcomes for line in outcome_lines(ended)) or None


@click.command(cls=PhloCommand, help="Show the latest run of each asset and what is unfinished.")
@click.option(
    "--stale",
    is_flag=True,
    help="Show only assets that failed, never ran or are past their freshness_hours or cron",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@click.pass_context
@only_looks
def status(ctx: click.Context, stale: bool, output_json: bool) -> None:
    """The newest run of every asset, from the run database, and whether a worker runs."""
    from phlo.application.discovery import left_out
    from phlo.runs.journal import short_run_id

    from phlo_dbos import engine
    from phlo_dbos.interrupted import interrupted_launches
    from phlo_dbos.locks import is_free
    from phlo_dbos.project import load_project
    from phlo_dbos.stack import handed_to_worker, run_in_worker
    from phlo_dbos.worker import WORKER_LOCK

    if handed_to_worker():
        run_in_worker(ctx)
        return
    with _answer_only_on_stdout(output_json):
        project = load_project()
    store = engine.open_store()
    locks = engine.open_locks(store)
    try:
        latest = store.latest_assets()
        loaded = store.last_loaded()
        interrupted = [launch["launch_id"] for launch in interrupted_launches(store, locks)]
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
    keys = {spec.key for unit in project.units for spec in unit}
    if left_out():
        # The assets of the part that does not load are known by their runs alone.
        keys |= latest.keys() | loaded.keys()
    for key in sorted(keys):
        run = latest.get(key)
        if run and run["finished_at"] and loaded.get(key, 0) > run["finished_at"]:
            run = None  # Loaded since, by another stack this project was on.
        # Without a run here, its data came from the orchestrator the project used before.
        state = run["state"] if run else "loaded" if key in loaded else None
        if run and state in {"running", "waiting"} and run["launch_id"] in interrupted:
            state = "interrupted"
        rows.append(
            {
                "asset": key,
                "state": state,
                "run_id": run["run_id"] if run else None,
                "partition": run["partition_key"] if run else None,
                "started_at": run["started_at"] if run else None,
                "finished_at": run["finished_at"] if run else loaded.get(key),
                "error": run["error"] if run else None,
                "freshness": _freshness(project.assets.get(key), state, loaded.get(key)),
            }
        )
    if stale:
        rows = [row for row in rows if row["freshness"] not in _NOTHING_WRONG]
    if output_json:
        show.raw(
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
    show.table(
        ["Asset", "Last run", "Finished", "Freshness", "Run"],
        [
            [
                row["asset"],
                _state(row["state"]),
                show.minute(row["finished_at"]),
                _FRESHNESS_WORDS.get(row["freshness"], "-"),
                short_run_id(row["run_id"]) if row["run_id"] else "-",
            ]
            for row in rows
        ],
        empty="No table failed, was never loaded or is past its limit."
        if stale
        else "This project has no assets yet.",
    )
    if not rows and not stale:
        show.what_next([("phlo pipeline create", "make the first one")])
        return
    show.line()
    show.facts(
        {
            "Worker": "running" if worker else "not running, and schedules need it",
            "Running": show.count(len(running), "launch", "launches") if running else None,
            "Interrupted": show.count(len(interrupted), "launch", "launches")
            if interrupted
            else None,
        }
    )
    failed = next((row["asset"] for row in rows if row["state"] == "failed"), None)
    show.what_next(
        [
            *([] if worker else [("phlo worker", "run the schedules")]),
            *([("phlo run --resume", "go on with what stopped half way")] if interrupted else []),
            *([(f"phlo why {failed}", "see why it failed")] if failed else []),
        ]
    )


def _state(state: str | None) -> str:
    symbol = {"success": "✓", "failed": "✗"}.get(state or "", "·")
    return f"{show.mark(symbol)} {state or 'never run'}"


@click.command(cls=PhloCommand, help="Run the project's schedules, watches, alerts and retention.")
def worker() -> None:
    """Stay running and start what is due; restarts itself when the pipelines change.

    Also carries on with launches that were interrupted. Stop it with Ctrl-C:
    launches it is running stop too and resume when it next starts.
    """
    from phlo.cli.output import user_error

    from phlo_dbos.stack import WORKER_SERVICE, handed_to_worker
    from phlo_dbos.worker import supervise

    if handed_to_worker():
        raise user_error(
            f"This project's worker runs in its stack, as the {WORKER_SERVICE} service.",
            run="phlo services start",
        )
    sys.exit(supervise())
