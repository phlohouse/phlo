"""Logs command: what is happening, what a run did, or the services' raw output.

``phlo logs`` with nothing else says what is running now and what is unusual:
failed runs, numbers outside their normal range, services that went down or
wrote something they never wrote before, and regular things that have gone
missing. ``--follow`` keeps it going.

``phlo logs --run <id>`` reads the project's run journal and prints the run
as a tree: each step, every attempt, the stages inside it, and the log lines,
queries and commits that happened under each stage. ``--runs`` lists recent
runs. Neither needs a container backend.

``phlo logs --all``, naming a service, a raw-output option (``--tail``,
``--until``, ``--timestamps``, ``--backend``) or ``phlo services logs`` is a
thin pass-through to the container backend's compose logs: service selection,
tailing, time windows, and formatting options map directly to compose flags.
"""

import json
import re
import sys
from datetime import timedelta
from pathlib import Path

import click
from click.core import ParameterSource

from phlo.cli import show
from phlo.cli.commands.services.common import compose_failure, parse_service_args, run_compose
from phlo.cli.commands.services.running import require_rendered
from phlo.cli.commands.services.utils import ensure_compose_project, require_container_backend
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.show import color_disabled
from phlo.config.project import runs_without_containers
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.command("logs", help="Show the logs of the project's services.")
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
@click.option(
    "--since",
    help="How far back to look: a duration such as 10m or 2h. Raw output also takes"
    " any timestamp Compose supports.",
)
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
@click.option(
    "--json", "output_json", is_flag=True, help="Emit JSON instead of text (not raw output)."
)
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
    """Show the logs of the project's services.

    Examples:
        phlo logs
        phlo logs --follow
        phlo logs --since 6h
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
    no_color = no_color or color_disabled()
    if run_ref or list_runs_flag:
        if raw_output or services or service_options:
            raise click.UsageError("--run and --runs show runs, not services; drop the others.")
        if follow or since or _raw_asked():
            raise click.UsageError(
                "--run and --runs read what is recorded; they take no --follow, --since or"
                " options for raw output."
            )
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
    if attempt is not None or verbose or show_diff:
        raise click.UsageError(
            "--attempt and --verbose go with --run or --runs; --diff goes with --run."
        )
    if not (raw_output or services or service_options or _raw_asked()):
        _show_now(since, follow=follow, output_json=output_json, color=not no_color)
        return
    if output_json:
        raise click.UsageError("--json does not go with raw output.")
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless, processes

        processes.refuse_container_options(
            {
                "--since": since,
                "--until": until,
                "--timestamps": timestamps,
                "--backend": backend_name,
            }
        )
        containerless.logs(
            parse_service_args((*service_options, *services)), follow=follow, tail=tail
        )
        return
    require_container_backend(backend_name)
    phlo_dir = ensure_compose_project()
    project_name = get_project_name()
    selected_services = parse_service_args((*service_options, *services))
    require_rendered(phlo_dir, selected_services)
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
        creates_containers=False,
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
            # Click 8.5 types exit_code as a class attribute, so carry compose's
            # code on a one-off subclass rather than on the instance.
            failure = type(
                "ComposeLogsFailed", (click.ClickException,), {"exit_code": result.returncode}
            )
            raise failure(compose_failure("read the logs", cmd, result.returncode))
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


_RAW_OPTIONS = ("tail", "until", "timestamps", "backend_name")
_DURATION = re.compile(r"^(\d+)\s*(s|m|h|d)$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_LONGEST_WINDOW = 3650 * 86400


def _raw_asked() -> bool:
    """Whether the command line asks for the containers' own output."""
    ctx = click.get_current_context()
    if ctx.parent is not None and ctx.parent.command.name == "services":
        return True
    return any(
        ctx.get_parameter_source(name) == ParameterSource.COMMANDLINE for name in _RAW_OPTIONS
    )


def _window(since: str | None) -> timedelta:
    from phlo.runs.now import DEFAULT_WINDOW

    if since is None:
        return DEFAULT_WINDOW
    match = _DURATION.match(since.strip().lower())
    if match is None or int(match[1]) == 0:
        raise click.UsageError(
            "--since takes a duration here, such as 10m, 2h or 1d."
            " For raw output since a timestamp, add --all."
        )
    seconds = int(match[1]) * _UNIT_SECONDS[match[2]]
    # Runs are kept for days, so a longer look back finds no more than this.
    return timedelta(seconds=min(seconds, _LONGEST_WINDOW))


def _show_now(since: str | None, *, follow: bool, output_json: bool, color: bool) -> None:
    """Print what is running and what is unusual; with ``follow``, keep going."""
    from phlo.cli.output import user_error
    from phlo.runs import journal
    from phlo.runs.live import follow_everything
    from phlo.runs.now import build_view
    from phlo.runs.render import plain, render_view

    root = journal.journal_root()
    if root is None:
        raise user_error(
            "this directory is not a phlo project",
            details=["Run the command from the project folder (the one holding .phlo)."],
        )
    window = _window(since)
    if follow and output_json:
        raise click.UsageError("--follow prints as things happen; it does not go with --json.")
    view = build_view(root, window=window)
    if output_json:
        show.raw(json.dumps(view.to_dict(), default=str))
        return
    style = click.style if color and sys.stdout.isatty() else plain
    for line in render_view(view, style=style):
        show.raw(line)
    if not follow:
        show.what_next(
            [
                ("phlo logs --follow", "keep watching"),
                ("phlo logs --runs", "see the recent runs"),
                ("phlo logs --all", "see what the services wrote"),
            ]
        )
        return
    show.note("\nWatching. Press Ctrl+C to stop.")
    try:
        follow_everything(
            root, window=window, shown={item.key for item in view.unusual}, style=style
        )
    except KeyboardInterrupt:
        return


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
    from phlo.runs.interrupted import note_interrupted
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
        runs = journal.list_runs(root, private=True)[:30]
        note_interrupted(runs)
        if output_json:
            show.raw(json.dumps([run.to_dict() for run in runs]))
            return
        if not runs:
            show.line("No runs yet. They appear here once something has run.")
            return
        for line in render_runs(runs, style=style):
            show.raw(line)
        show.what_next([("phlo logs --run <id>", "see one of them")])
        return
    summary = journal.resolve_run(root, run_ref)
    if summary is None:
        raise user_error(
            journal.none_like(run_ref) or f"no run matches '{run_ref}'",
            details=["Runs are kept in .phlo/runs for 14 days."],
            run="phlo logs --runs",
        )
    from phlo.runs import services as run_services

    tree = build_run_tree(summary.run_id, run_services.run_events(root, summary.run_id))
    note_interrupted([tree])
    tries = max((len(step.attempts) for step in tree.steps), default=0)
    if attempt is not None and attempt > tries:
        raise user_error(
            f"run {journal.short_run_id(tree.run_id)} has {show.count(tries, 'attempt')}"
        )
    if show_diff:
        _show_diff(root, tree, output_json=output_json, style=style)
        return
    if output_json:
        show.raw(json.dumps(tree.to_dict(), default=str))
        return
    for line in render_tree(tree, style=style, attempt=attempt, verbose=verbose, level=level):
        show.raw(line)


def _show_diff(root, tree, *, output_json: bool, style) -> None:
    """Print what differs between a run and the last good run of its steps."""
    from phlo.cli.output import user_error
    from phlo.runs.diff import compare, earlier_good_runs
    from phlo.runs.journal import short_run_id
    from phlo.runs.render import render_diff

    good = earlier_good_runs(root, tree)
    if not good:
        raise user_error(
            f"no earlier successful run of {', '.join(s.key for s in tree.steps) or 'these steps'}"
            " to compare with",
            details=["Runs are kept in .phlo/runs for 14 days."],
            run=f"phlo logs --run {short_run_id(tree.run_id)}",
        )
    diff = compare(tree, good)
    if output_json:
        show.raw(json.dumps(diff.to_dict(), default=str))
        return
    for line in render_diff(diff, style=style):
        show.raw(line)
