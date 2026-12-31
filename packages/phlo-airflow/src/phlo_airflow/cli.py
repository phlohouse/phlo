"""``phlo run`` and ``phlo status`` when Airflow is the orchestrator.

Both run ``python -m phlo_airflow.runs`` in the ``airflow-scheduler``
container, which has the project, Airflow's database and the credentials,
and render the JSON lines it prints. The scheduler then runs each DAG as it
would a scheduled one, so a run from the terminal and a scheduled run take
the same path.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

import click
from phlo.cli import show
from phlo.cli.backfill import Backfill, backfill_command, stopped_elsewhere
from phlo.cli.contract import PhloCommand
from phlo.cli.full_refresh import full_refresh_option, refuse_full_refresh_of_a_day
from phlo.cli.output import json_envelope, service_unavailable_error
from phlo.cli.partitions import parse_partitions
from phlo.cli.run_result import (
    recorded,
    running,
    say_failed,
    say_not_live,
    say_plan,
    say_recorded,
)
from phlo.cli.starts_runs import starts_runs
from phlo.config.env import resolve_project_root
from phlo.orchestrators.backfill_stops import stoppable
from phlo.orchestrators.backfills import BACKFILL_TAG, backfill_tags

SCHEDULER = "airflow-scheduler"


def _exec_command(child: Sequence[str]) -> list[str]:
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.cli.launcher_link import LAUNCHER_LINK_ENV
    from phlo.plugins.compose.secret_env import with_secret_env

    phlo_dir = ensure_phlo_dir()
    return [
        *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
        "exec",
        # No terminal, but standard input stays attached: closing it is how
        # Ctrl-C here stops the runner in the scheduler (exec forwards no signal).
        "-T",
        "-e",
        f"{LAUNCHER_LINK_ENV}=1",
        *host_identity_exec_args(SCHEDULER),
        SCHEDULER,
        *with_secret_env(list(child)),
    ]


def _stream(
    command: Sequence[str], on_event: Callable[[dict[str, Any]], None]
) -> tuple[int, list[str]]:
    """Run ``command``, handing each JSON line to ``on_event``; other lines are kept."""
    from phlo.cli.launcher_link import linked_process

    other: list[str] = []
    try:
        with linked_process(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                text = line.rstrip("\n")
                try:
                    record = json.loads(text)
                except ValueError:
                    record = None
                if isinstance(record, dict) and "event" in record:
                    on_event(record)
                elif text.strip():
                    other.append(text)
    except FileNotFoundError:
        raise service_unavailable_error(SCHEDULER) from None
    return process.returncode, other


def _unavailable(returncode: int, other: list[str]) -> click.ClickException:
    detail = "\n".join(other[-8:])
    if "is not running" in detail or "no such service" in detail.lower():
        return service_unavailable_error(SCHEDULER)
    return click.ClickException(
        f"The Airflow scheduler could not run the command (exit {returncode}).\n{detail}".rstrip()
    )


def _doing(asset_name: str | None, select: str | None, dry_run: bool, **_: Any) -> str | None:
    return None if dry_run else running(select or asset_name)


@click.command("run", cls=PhloCommand, help="Run assets, each in its Airflow DAG.")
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
    help="With several runs, carry on after a failed one",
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
@full_refresh_option
@click.option(
    "--wait",
    is_flag=True,
    help="With write-audit-publish, wait until the data is live; exit non-zero otherwise",
)
@click.option(
    "--timeout",
    type=float,
    default=6 * 3600.0,
    show_default=True,
    help="Seconds to wait per run (and, with --wait, for publication)",
)
@click.option("--dry-run", is_flag=True, help="Show command without executing")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@starts_runs
@show.while_working(_doing)
def run_assets(
    asset_name: str | None,
    partition: str | None,
    partition_range: str | None,
    keep_going: bool,
    no_default_partition: bool,
    select: str | None,
    no_contract_refresh: bool,
    tags: tuple[str, ...],
    full_refresh: bool,
    wait: bool,
    timeout: float,
    dry_run: bool,
    output_json: bool,
) -> None:
    """Start the selected assets' DAG runs on Airflow and wait for each.

    Runs go upstream first, one per partition. An omitted ``--partition``
    builds partitioned assets for the latest complete day, as on Dagster.
    """
    selection = select or asset_name
    if not selection:
        raise click.UsageError("Provide ASSET_NAME or --select.")
    if asset_name and select:
        raise click.UsageError("Give ASSET_NAME or --select, not both.")
    partitions = parse_partitions(partition, partition_range)
    refuse_full_refresh_of_a_day(full_refresh, partitions)
    if not partitions and not no_default_partition and not full_refresh:
        from phlo.orchestrators.partition_keys import last_daily_partition_key

        default_key = last_daily_partition_key()
        partitions = [default_key] if default_key else []
    together = {} if dry_run else backfill_tags(partitions)
    with stoppable(
        resolve_project_root(None), together.get(BACKFILL_TAG), interrupt=stopped_elsewhere
    ):
        returncode = _run(
            selection,
            partitions,
            tags=(*(f"{name}={value}" for name, value in together.items()), *tags),
            full_refresh=full_refresh,
            timeout=timeout,
            keep_going=keep_going,
            no_contract_refresh=no_contract_refresh,
            wait=wait,
            dry_run=dry_run,
            output_json=output_json,
        )
    if returncode:
        sys.exit(returncode)


def _run(
    selection: str,
    partitions: list[str],
    *,
    tags: tuple[str, ...],
    timeout: float,
    keep_going: bool,
    no_contract_refresh: bool,
    wait: bool,
    dry_run: bool,
    output_json: bool,
    full_refresh: bool = False,
    ended: list[tuple[str | None, bool]] | None = None,
) -> int:
    """Run the DAGs in the scheduler and report; ``ended`` receives each run's day and success."""
    command = _exec_command(
        _runs_argv(
            selection,
            partitions,
            tags=tags,
            full_refresh=full_refresh,
            timeout=timeout,
            keep_going=keep_going,
            no_contract_refresh=no_contract_refresh,
            wait=wait,
        )
    )
    if dry_run:
        _show_dry_run(
            selection, partitions, command, full_refresh=full_refresh, output_json=output_json
        )
        return 0

    collector = _RunEvents(selection, output_json=output_json)
    try:
        returncode, other = _stream(command, collector.on_event)
    finally:
        if ended is not None:
            # A staged batch counts once it is published.
            readable = collector.wap is None or bool((collector.outcome or {}).get("published"))
            ended += [
                (run.get("partition"), readable and run.get("state") == "success")
                for run in collector.finished
            ]
    failed = [run for run in collector.finished if run.get("state") != "success"]
    if returncode != 0 and not collector.finished and not collector.errors:
        raise _unavailable(returncode, other)
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "selection": selection,
                    "partitions": partitions,
                    "runs": collector.finished,
                    "wap": collector.wap,
                    **({"publication": collector.outcome} if collector.outcome else {}),
                },
                errors=collector.errors + [f"{run['dag_id']} {run.get('state')}" for run in failed],
                warnings=collector.warnings,
                reason_code=_reason_code(returncode, collector.outcome),
            )
        )
    else:
        _report(selection, collector, failed, returncode)
    return returncode


def _report(
    selection: str, came_to: _RunEvents, failed: list[dict[str, Any]], returncode: int
) -> None:
    outcome = came_to.outcome
    if outcome and not outcome.get("published") and not failed:
        say_not_live(
            selection,
            str(outcome.get("logical_run_id")),
            str(outcome["reason_code"]),
            message=outcome.get("message"),
            status=outcome.get("status"),
        )
    elif returncode:
        say_failed(
            selection,
            [*came_to.errors, *(_ended(run) for run in failed)],
            run_ids=[str(run["run_id"]) for run in failed if run.get("run_id")],
        )
    else:
        live = (
            f"on {outcome.get('target_ref')} at {str(outcome.get('commit_hash'))[:8]}"
            if outcome
            else None
        )
        if came_to.wap and not outcome:
            live = "not yet: it goes live once its checks pass"
        say_recorded(
            selection,
            recorded(str(run["run_id"]) for run in came_to.finished),
            partitions=sorted(
                {run["partition"] for run in came_to.finished if run.get("partition")}
            ),
            live=live,
        )


def _ended(run: dict[str, Any]) -> str:
    bad = sorted(task for task, state in run.get("tasks", {}).items() if state != "success")
    return f"{run['dag_id']} {run.get('state')}" + (f" (tasks: {', '.join(bad)})" if bad else "")


def _backfill(request: Backfill, ended: list[tuple[str | None, bool]]) -> int:
    """Start every day's DAG runs from one command, carrying on after a failed one."""
    return _run(
        request.selection,
        request.partitions,
        tags=tuple(f"{name}={value}" for name, value in request.tags.items()),
        timeout=request.timeout or 6 * 3600.0,
        keep_going=True,
        no_contract_refresh=False,
        wait=True,
        dry_run=request.dry_run,
        output_json=request.output_json,
        ended=ended,
    )


backfill = backfill_command(_backfill)


def _reason_code(returncode: int, outcome: dict[str, Any] | None) -> str:
    if outcome is not None:
        return "run_published" if outcome.get("published") else outcome["reason_code"]
    return "run_failed" if returncode else "run_completed"


def _runs_argv(
    selection: str,
    partitions: list[str],
    *,
    tags: tuple[str, ...],
    timeout: float,
    keep_going: bool,
    no_contract_refresh: bool,
    wait: bool = False,
    full_refresh: bool = False,
) -> list[str]:
    """The ``phlo_airflow.runs materialize`` command run inside the scheduler."""
    child = ["python", "-m", "phlo_airflow.runs", "materialize", selection]
    for key in partitions:
        child += ["--partition", key]
    for tag in tags:
        if "=" not in tag:
            raise click.UsageError(f"--tag {tag!r}: expected KEY=VALUE.")
        child += ["--tag", tag]
    child += ["--timeout", str(timeout)]
    if keep_going:
        child.append("--keep-going")
    if no_contract_refresh:
        child.append("--no-contract-refresh")
    if wait:
        child.append("--wait")
    if full_refresh:
        child.append("--full-refresh")
    if user := _launched_by():
        child += ["--launched-by", user]
    return child


def _launched_by() -> str | None:
    """Who runs this CLI (its configured principal, else the local user), for the publication.

    The runner in the scheduler is told the host's answer, since the
    container's own user is not the person. A host user name is self-declared,
    so it is recorded as ``phlo/launched_by``, never ``phlo/actor``.
    """
    import getpass

    from phlo.cli.authorization import CliPrincipalResolver

    subject = CliPrincipalResolver.resolve().subject
    if subject and subject != "anonymous":
        return subject
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return None


def _show_dry_run(
    selection: str,
    partitions: list[str],
    command: list[str],
    *,
    full_refresh: bool,
    output_json: bool,
) -> None:
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "selection": selection,
                    "partitions": partitions,
                    "full_refresh": full_refresh,
                    "argv": command,
                },
                status="planned",
                reason_code="run_planned",
            )
        )
    else:
        say_plan(
            selection,
            {"Partition": ", ".join(partitions) or None},
            full_refresh=full_refresh,
            command=" ".join(command),
        )


class _RunEvents:
    """Collects the runner's JSON events and prints progress lines."""

    def __init__(self, selection: str, *, output_json: bool) -> None:
        self.selection = selection
        self.output_json = output_json
        self.finished: list[dict[str, Any]] = []
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.wap: dict[str, Any] | None = None
        self.outcome: dict[str, Any] | None = None

    def on_event(self, record: dict[str, Any]) -> None:
        kind = record["event"]
        if kind == "finished":
            self.finished.append(record)
        elif kind == "error":
            self.errors.append(str(record.get("message")))
        elif kind == "warning":
            self.warnings.append(str(record.get("message")))
        elif kind == "wap_staged":
            self.wap = {k: v for k, v in record.items() if k != "event"}
        elif kind == "wap_outcome":
            self.outcome = {k: v for k, v in record.items() if k != "event"}
        if not self.output_json:
            self._print(kind, record)

    def _print(self, kind: str, record: dict[str, Any]) -> None:
        if kind == "plan":
            for run in record["runs"]:
                self._item(run, "to come")
            if record.get("full_refresh"):
                assets = [asset for run in record["runs"] for asset in run["assets"]]
                show.detail(f"Rebuilding from scratch: {', '.join(assets)}")
        elif kind == "started":
            self._item(record, "starting")
            show.detail(f"{record['dag_id']}: started {record['run_id']}")
        elif kind == "finished":
            self._item(record, "ready" if record.get("state") == "success" else "failed")
        elif kind == "task":
            if record.get("state") not in {"queued", "scheduled", "none", None}:
                show.detail(f"{record['dag_id']} / {record['task']}: {record['state']}")
        elif kind == "contracts_refreshed":
            show.detail(f"Refreshed {show.count(record['count'], 'schema contract')}")
        elif kind == "wap_waiting":
            show.waiting("Earlier runs", f"waits for {', '.join(record['waiting_for'])}")
        elif kind == "wap_staged":
            show.detail(f"Writing to a private copy, the branch {record['branch']}")
        elif kind == "wap_batch_finished":
            show.detail(record["message"])
        elif kind == "warning":
            show.warning(str(record.get("message")))

    def _item(self, record: dict[str, Any], state: str) -> None:
        day = f" {record['partition']}" if record.get("partition") else ""
        name = f"{', '.join(record['assets'])}{day}"
        show.item(name, state, title=name)


@click.command(cls=PhloCommand, help="Show the latest Airflow run of each phlo asset.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def status(output_json: bool) -> None:
    """The newest run of every phlo DAG, from the scheduler's database."""
    rows: list[dict[str, Any]] = []
    returncode, other = _stream(
        _exec_command(["python", "-m", "phlo_airflow.runs", "status"]),
        lambda record: rows.append(record) if record["event"] == "asset_status" else None,
    )
    if returncode:
        raise _unavailable(returncode, other)
    if output_json:
        show.raw(json_envelope(data={"orchestrator": "airflow", "assets": rows}))
        return
    show.table(
        ["Asset", "Last run", "Finished", "Schedule"],
        [
            [
                ", ".join(row["assets"]),
                f"{show.mark(_MARKS.get(row.get('state') or '', '·'))} "
                + (row.get("state") or "never run"),
                show.minute(row.get("finished_at")),
                _off(row),
            ]
            for row in rows
        ],
        empty="This project has no assets yet.",
    )


_MARKS = {"success": "✓", "failed": "✗", "running": "●"}


def _off(row: dict[str, Any]) -> str | None:
    off = row.get("turned_off") or []
    if not off:
        return None
    return "turned off" if off == row["assets"] else f"turned off: {', '.join(off)}"
