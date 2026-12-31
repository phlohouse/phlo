"""``phlo helper``: the process that does on this machine what Observatory asks for.

It also does phlo's own jobs when their time comes, which ``phlo upkeep`` lists.
``phlo services start`` starts it, unless `phlo.yaml` says `helper: false`, so these
commands are for looking at it, and for the rare time it has to be started or
ended by hand (after a reboot, for example).

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Collection
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, report, user_error
from phlo.logging import get_logger

logger = get_logger(__name__)

_ASKS = "phlo-api"
_WAIT_SECONDS = 10


def _wanted(root: Path) -> bool:
    from phlo.config.project import load_project_model

    return load_project_model(root).helper


def start_with_services(root: Path, services: Collection[str]) -> None:
    """Start the helper for the API, or for phlo's own jobs. A failure never stops the services."""
    from phlo.hostjobs.helper import ensure_running
    from phlo.hostjobs.upkeep import is_wanted

    if not _wanted(root) or not (_ASKS in services or is_wanted(root)):
        return
    try:
        ensure_running(root)
    except OSError as exc:
        logger.warning("host_helper_not_started", exc_info=True)
        show.warning(
            f"Observatory cannot change services here, and phlo does nothing by itself: {exc}. "
            "Try again with `phlo helper start`."
        )


def stop_with_services(root: Path) -> None:
    """End the helper with the whole stack."""
    from phlo.hostjobs.helper import ask_to_leave

    ask_to_leave(root)


@click.group("helper", cls=PhloGroup)
def helper_group() -> None:
    """The process that does on this machine what Observatory asks for."""


@helper_group.command("status", cls=PhloCommand)
@json_option
def status_cmd(output_json: bool) -> None:
    """Say whether it is there, and what it did lately.

    Examples:
        phlo helper status
    """
    from phlo.hostjobs import store
    from phlo.hostjobs.kinds import KINDS

    root = Path.cwd()
    state = store.helper_state(root)
    there = bool(state and state.is_there)
    jobs = store.recent(root, 10)
    if output_json:
        echo_json(
            {
                "running": there,
                "enabled": _wanted(root),
                "version": state.version if state else None,
                "jobs": [job.model_dump(mode="json") for job in jobs],
            }
        )
        return
    if there:
        show.line("The helper is running.", symbol="✓")
    elif not _wanted(root):
        show.line("The helper is turned off: helper: false in phlo.yaml.", symbol="·")
    else:
        show.line("The helper is not running.", symbol="✗")
    if jobs:
        show.line()
        show.table(
            ["Asked", "Job", "State", "Services"],
            [
                [
                    job.asked_at.astimezone().strftime("%d %b %H:%M"),
                    KINDS[job.kind].title if job.kind in KINDS else job.kind,
                    job.state,
                    ", ".join(str(part) for part in job.details.get("services", [])),
                ]
                for job in jobs
            ],
        )
    if not there and _wanted(root):
        show.what_next([("phlo helper start", "start it")])


@helper_group.command("start", cls=PhloCommand)
@json_option
@require_mutation_authorization("services.start")
def start_cmd(output_json: bool) -> None:
    """Start it. `phlo services start` does this too.

    Examples:
        phlo helper start
    """
    from phlo.hostjobs import store
    from phlo.hostjobs.helper import ensure_running

    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    if not _wanted(root):
        raise user_error(
            "the helper is turned off in phlo.yaml",
            details=["Take out `helper: false` to use it."],
        )
    ensure_running(root)
    deadline = time.monotonic() + _WAIT_SECONDS
    while time.monotonic() < deadline:
        state = store.helper_state(root)
        if state and state.is_there:
            report("The helper is running.", output_json=output_json, version=state.version)
            return
        time.sleep(0.2)
    log = root / store.RECORDS / "helper.log"
    raise user_error("the helper did not start", details=[f"What it said: {log}"])


@helper_group.command("stop", cls=PhloCommand)
@json_option
@require_mutation_authorization("services.stop")
def stop_cmd(output_json: bool) -> None:
    """End it, once it has finished what it is doing.

    Examples:
        phlo helper stop
    """
    from phlo.hostjobs.helper import ask_to_leave

    left = ask_to_leave(Path.cwd())
    report(
        "The helper goes as soon as it has finished." if left else "The helper was not running.",
        output_json=output_json,
        was_running=left,
    )


@helper_group.command("show", cls=PhloCommand)
@click.argument("job_id", metavar="JOB")
@json_option
def show_cmd(job_id: str, output_json: bool) -> None:
    """Show one thing it did, with what the command printed.

    Examples:
        phlo helper show 4f1c...
    """
    from phlo.hostjobs import store

    root = Path.cwd()
    found = [job for job in store.recent(root, 300) if job.id.startswith(job_id)]
    if len(found) != 1:
        raise user_error(
            f"{len(found)} jobs start with {job_id}" if found else f"there is no job {job_id}",
            run="phlo helper status --json",
        )
    job = found[0]
    lines = store.lines(root, job.id)
    if output_json:
        echo_json({**job.model_dump(mode="json"), "lines": lines})
        return
    show.heading(f"{job.kind}: {job.state}", f"asked for by {job.asked_by}")
    for line in lines:
        show.raw(f"  {line}")
    if job.said:
        show.raw(job.said, err=True)
    if job.state in ("failed", "refused", "stopped", "interrupted"):
        sys.exit(1)
