"""``phlo upkeep``: phlo's own jobs, such as looking for a newer phlo and making backups.

The helper on the host does them when their time comes, apart from the runs of the
orchestrator. Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import click
from pydantic_core import to_jsonable_python

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, report, user_error


def _jobs() -> dict[str, Any]:
    from phlo.hostjobs.upkeep import overview

    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return overview(root)


def _known(name: str) -> str:
    from phlo.hostjobs.upkeep import JOBS, find_job

    if find_job(name) is None:
        raise user_error(
            f"phlo has no job {name}",
            details=[f"There are: {', '.join(job.name for job in JOBS)}."],
            run="phlo upkeep",
        )
    return name


@click.group("upkeep", cls=PhloGroup, invoke_without_command=True)
@click.pass_context
def upkeep_group(ctx: click.Context) -> None:
    """What phlo does by itself: look for updates, make backups, tidy tables, delete old data.

    Examples:
        phlo upkeep
        phlo upkeep set backups --at "0 2 * * *"
    """
    if ctx.invoked_subcommand is None:
        _show(_jobs())


@upkeep_group.command("status", cls=PhloCommand)
@json_option
def status_cmd(output_json: bool) -> None:
    """List the jobs: when each runs next, and how it went the last time.

    Examples:
        phlo upkeep status
    """
    found = _jobs()
    if output_json:
        echo_json(to_jsonable_python(found))
        return
    _show(found)


def _show(found: dict[str, Any]) -> None:
    zone = ZoneInfo(found["timezone"])

    def at(moment: datetime | None) -> str:
        return moment.astimezone(zone).strftime("%d %b %H:%M") if moment else ""

    def last(job: dict[str, Any]) -> str:
        if job["going"]:
            return "It is at work now"
        if not (done := job["last"]):
            return ""
        ended = {"done": "worked", "stopped": "was stopped"}.get(done["state"], "did not work")
        return f"{ended}, {at(done['finished_at'])}"

    here = found["enabled"] and found["running"]
    show.table(
        ["Name", "What", "When", "Next", "Last time"],
        [
            [
                job["name"],
                job["title"],
                job["when"] or "off",
                "" if job["elsewhere"] or not here else at(job["next_at"]),
                job["elsewhere"] or last(job),
            ]
            for job in found["jobs"]
        ],
    )
    show.note(f"Times are in {found['timezone']}.")
    for job in found["jobs"]:
        if job["last"] and job["last"]["state"] == "failed" and job["last"]["said"]:
            show.warning(f"{job['title']}: {job['last']['said']}")
    if update := found["update"]:
        show.line()
        show.line(f"There is a newer phlo: {update['newest']}. You have {update['now']}.")
    nexts = [("phlo upgrade plan", "see what the newer phlo changes")] if found["update"] else []
    if not found["enabled"]:
        show.warning("phlo does none of these here: phlo.yaml says `helper: false`.")
    elif not found["running"]:
        show.warning("phlo does none of these now, since its helper does not run.")
        nexts.insert(0, ("phlo helper start", "start it"))
    if nexts:
        show.what_next(nexts)


@upkeep_group.command("set", cls=PhloCommand)
@click.argument("job")
@click.option("--at", "expression", help="A cron schedule on the project's clock.")
@click.option("--off", is_flag=True, help="Do not do it.")
@json_option
@require_mutation_authorization("upkeep.set")
def set_cmd(job: str, expression: str | None, off: bool, output_json: bool) -> None:
    """Change when phlo does a job, or turn it off. phlo.yaml keeps it.

    Without --at or --off it is turned on at its usual time.

    Examples:
        phlo upkeep set updates --at "0 7 * * 1"
        phlo upkeep set updates --off
    """
    from phlo import cron
    from phlo.cli.commands.backup import turn_off_schedule, turn_on_schedule
    from phlo.cli.commands.backup_settings import set_tidy_time, set_upkeep_setting
    from phlo.config_schema import NEVER
    from phlo.hostjobs.upkeep import find_job

    _jobs()
    found = find_job(_known(job))
    assert found is not None
    if off and expression:
        raise user_error("--at and --off do not go together")
    warning = None
    try:
        text = None if off else cron.parse(expression or found.usual).expression
        if job == "tidy":
            set_tidy_time(text)
        elif job != "backups":
            set_upkeep_setting(job.replace("-", "_"), text or NEVER)
        elif text:
            warning = turn_on_schedule(text)["warning"]
        else:
            turn_off_schedule()
    except (ValueError, OSError) as exc:
        raise user_error(str(exc)) from exc
    when = cron.in_words(text) or f"on the schedule {text}" if text else None
    report(
        f"{found.title}: {when}" if when else f"{found.title}: off",
        output_json=output_json,
        job=job,
        cron=text,
        warning=warning,
    )
    if warning and not output_json:
        show.warning(warning)


@upkeep_group.command("run", cls=PhloCommand)
@click.argument("job")
@json_option
@require_mutation_authorization("upkeep.run")
def run_cmd(job: str, output_json: bool) -> None:
    """Have phlo do a job now, whatever its time.

    Examples:
        phlo upkeep run updates
    """
    from phlo.hostjobs import store
    from phlo.hostjobs.upkeep import find_job

    root, found = Path.cwd(), find_job(_known(job))
    assert found is not None
    if not _jobs()["running"]:
        raise user_error("phlo's helper does not run here", run="phlo helper start")
    asked = store.ask(root, found.kind, {}, asked_by=_who())
    report(
        f"{found.title}: phlo does it now.",
        output_json=output_json,
        job=asked.id,
    )
    if not output_json:
        show.what_next([(f"phlo helper show {asked.id[:8]}", "see how it goes")])


def _who() -> str:
    import getpass

    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "someone at this computer"
