"""Logs command: what a run did, or the raw output of the services.

``phlo logs --run <id>`` reads the project's run journal and prints the run
as a tree: each step, every attempt, the stages inside it, and the log lines,
queries and commits that happened under each stage. ``--runs`` lists recent
runs. Neither needs a container backend.

Without those flags (or with ``--all``) the command is a thin pass-through to
the container backend's compose logs: service selection, tailing, time
windows, and formatting options map directly to compose flags.
"""

import json
import sys

import click

from phlo.cli.commands.services.common import parse_service_args, run_compose
from phlo.cli.commands.services.utils import ensure_compose_project, require_container_backend
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.utils import get_project_name
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.command("logs", help="View logs from Phlo infrastructure services.")
@click.argument("services", nargs=-1)
@click.option(
    "-s",
    "--service",
    "--package",
    "service_options",
    multiple=True,
    help="Service/package to include. Repeat or use commas to select several.",
)
@click.option("-f", "--follow", is_flag=True, help="Follow log output")
@click.option(
    "-n",
    "--tail",
    "--lines",
    "tail",
    default=100,
    type=click.IntRange(min=0),
    show_default=True,
    help="Number of recent lines to show before streaming.",
)
@click.option("--since", help="Show logs since a timestamp or duration supported by Compose.")
@click.option("--until", help="Show logs before a timestamp or duration supported by Compose.")
@click.option("--timestamps", is_flag=True, help="Show log timestamps.")
@click.option("--no-color", is_flag=True, help="Disable colored log output where supported.")
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@click.option(
    "--run",
    "run_ref",
    help="Show one run as a tree. Takes a run id, the start of one, 'last' or 'last-failed'.",
)
@click.option("--runs", "list_runs_flag", is_flag=True, help="List recent runs.")
@click.option(
    "--attempt", type=click.IntRange(min=1), help="With --run: the attempt to open (default last)."
)
@click.option(
    "--level",
    type=click.Choice(["debug", "info", "warn", "error"]),
    default="info",
    show_default=True,
    help="With --run: the lowest level of your own log lines to show.",
)
@click.option(
    "-v", "--verbose", is_flag=True, help="With --run: include bookkeeping events and library logs."
)
@click.option(
    "--diff",
    "show_diff",
    is_flag=True,
    help="With --run: what differs from the last good run of the same steps.",
)
@click.option("--json", "output_json", is_flag=True, help="With --run or --runs: emit JSON.")
@click.option(
    "--all",
    "raw_output",
    is_flag=True,
    help="Raw output of every service, exactly as the containers wrote it.",
)
def logs_cmd(
    services: tuple[str, ...],
    service_options: tuple[str, ...],
    follow: bool,
    tail: int,
    since: str | None,
    until: str | None,
    timestamps: bool,
    no_color: bool,
    backend_name: str | None,
    run_ref: str | None = None,
    list_runs_flag: bool = False,
    attempt: int | None = None,
    level: str = "info",
    verbose: bool = False,
    show_diff: bool = False,
    output_json: bool = False,
    raw_output: bool = False,
):
    """View logs from Phlo infrastructure services.

    Examples:
        phlo services logs
        phlo services logs dagster trino
        phlo logs --service dagster --service trino --follow --lines 200
        phlo logs --backend podman --since 10m postgres
        phlo logs --run last-failed
        phlo logs --run 4e09d3ba --attempt 1
        phlo logs --run last-failed --diff
        phlo logs --runs
        phlo logs --all trino
    """
    if run_ref or list_runs_flag:
        if raw_output or services or service_options:
            raise click.UsageError("--run and --runs show runs, not services; drop the others.")
        _show_runs(
            run_ref,
            attempt=attempt,
            level=level,
            verbose=verbose,
            show_diff=show_diff,
            output_json=output_json,
            color=not no_color,
        )
        return
    if attempt is not None or verbose or output_json or show_diff:
        raise click.UsageError(
            "--attempt, --verbose and --json go with --run or --runs; --diff goes with --run."
        )
    require_container_backend(backend_name)
    phlo_dir = ensure_compose_project()
    project_name = get_project_name()
    selected_services = parse_service_args((*service_options, *services))
    logger.info(
        "services_logs_requested",
        project_name=project_name,
        service_names=selected_services,
        follow=follow,
        tail=tail,
        since=since,
        until=until,
        timestamps=timestamps,
    )

    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        backend_name=backend_name,
    )
    cmd.extend(["logs", "--tail", str(tail)])
    if since:
        cmd.extend(["--since", since])
    if until:
        cmd.extend(["--until", until])
    if timestamps:
        cmd.append("--timestamps")
    if no_color:
        cmd.append("--no-color")

    if follow:
        cmd.append("-f")

    cmd.extend(selected_services)

    try:
        result = run_compose(cmd, check=False, capture_output=False)
        if result.returncode != 0:
            logger.warning(
                "services_logs_failed",
                project_name=project_name,
                service_names=selected_services,
                returncode=result.returncode,
            )
            exc = click.ClickException(
                f"container compose failed with code {result.returncode}: {' '.join(cmd)}"
            )
            exc.exit_code = result.returncode
            raise exc
        logger.info(
            "services_logs_completed",
            project_name=project_name,
            service_names=selected_services,
        )
    except KeyboardInterrupt:
        logger.warning(
            "services_logs_interrupted",
            project_name=project_name,
            service_names=selected_services,
        )


def _show_runs(
    run_ref: str | None,
    *,
    attempt: int | None,
    level: str,
    verbose: bool,
    show_diff: bool,
    output_json: bool,
    color: bool,
) -> None:
    """Print one run as a tree, or the list of recent runs, from the journal."""
    from phlo.cli.output import user_error
    from phlo.runs import journal
    from phlo.runs.render import plain, render_runs, render_tree
    from phlo.runs.tree import build_run_tree

    root = journal.journal_root()
    if root is None:
        raise user_error(
            "this directory is not a phlo project",
            details=["Run the command from the project folder (the one holding .phlo)."],
        )
    style = click.style if color and sys.stdout.isatty() else plain
    if show_diff and run_ref is None:
        raise click.UsageError("--diff compares one run; name it with --run.")
    if run_ref is None:
        runs = journal.list_runs(root)[:30]
        if output_json:
            click.echo(json.dumps([{**run.__dict__, "status": run.status} for run in runs]))
            return
        if not runs:
            click.echo("No runs recorded yet. Runs appear here once something is materialized.")
            return
        for line in render_runs(runs, style=style):
            click.echo(line)
        click.echo("\nOpen one with: phlo logs --run <id>")
        return
    summary = journal.resolve_run(root, run_ref)
    if summary is None:
        raise user_error(
            f"no run matches '{run_ref}'",
            details=["Runs are kept in .phlo/runs for 14 days."],
            run="phlo logs --runs",
        )
    from phlo.runs import services as run_services

    tree = build_run_tree(summary.run_id, run_services.run_events(root, summary.run_id))
    if show_diff:
        _show_diff(root, tree, output_json=output_json, style=style)
        return
    if output_json:
        click.echo(json.dumps(tree.to_dict(), default=str))
        return
    for line in render_tree(tree, style=style, attempt=attempt, verbose=verbose, level=level):
        click.echo(line)


def _show_diff(root, tree, *, output_json: bool, style) -> None:
    """Print what differs between a run and the last good run of its steps."""
    from phlo.cli.output import user_error
    from phlo.runs.diff import compare, earlier_good_runs
    from phlo.runs.render import render_diff

    good = earlier_good_runs(root, tree)
    if not good:
        raise user_error(
            f"no earlier successful run of {', '.join(s.key for s in tree.steps) or 'these steps'}"
            " to compare with",
            details=["Runs are kept in .phlo/runs for 14 days."],
            run=f"phlo logs --run {tree.run_id[:8]}",
        )
    diff = compare(tree, good)
    if output_json:
        click.echo(json.dumps(diff.to_dict(), default=str))
        return
    for line in render_diff(diff, style=style):
        click.echo(line)
