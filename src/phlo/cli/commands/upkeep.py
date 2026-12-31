"""``phlo upkeep``: phlo's own jobs, such as looking for a newer phlo and making backups.

The helper on the host does them when their time comes, apart from the runs of the
orchestrator. Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import re
from collections.abc import Callable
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
    from phlo.hostjobs.watches import WATCHES, find_watch

    if find_job(name) is None and find_watch(name) is None:
        raise user_error(
            f"phlo has no job {name}",
            details=[f"There are: {', '.join(job.name for job in (*JOBS, *WATCHES))}."],
            run="phlo upkeep",
        )
    return name


@click.group("upkeep", cls=PhloGroup, invoke_without_command=True)
@click.pass_context
def upkeep_group(ctx: click.Context) -> None:
    """What phlo does by itself, such as updates, backups and tidying tables.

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
    _show_watches(found["watches"], at)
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


_LACKS = {
    "assistant": "It needs Flo, which is off. `phlo assistant` sets it up.",
    "make-issues": "phlo makes no issues by itself, so there is nothing to close.",
}


def _show_watches(watches: list[dict[str, Any]], at: Callable[[datetime | None], str]) -> None:
    show.line()
    show.table(
        ["Name", "About problems", "When", "Last time"],
        [
            [
                watch["name"],
                watch["title"],
                watch["when"] or "off",
                f"{'worked' if last['worked'] else 'did not work'}, {at(last['at'])}"
                if (last := watch["last"])
                else "",
            ]
            for watch in watches
        ],
    )
    for watch in watches:
        if watch["when"] and watch["lacks"]:
            show.warning(f"{watch['title']}: {_LACKS[watch['lacks']]}")
        elif watch["when"] and watch["last"] and not watch["last"]["worked"]:
            show.warning(f"{watch['title']}: {watch['last']['said']}")


_AFTER = re.compile(r"^(\d{1,5})([mhd])$")
_MINUTES = {"m": 1, "h": 60, "d": 1440}


def _set_watch(
    name: str, *, off: bool, after: str | None, most: int | None, place: str | None
) -> dict[str, Any]:
    """Turn on, change or turn off one of the things that phlo does about problems."""
    from phlo.cli.commands.backup_settings import set_upkeep_setting
    from phlo.hostjobs.watches import find_watch

    before = next(one for one in _jobs()["watches"] if one["name"] == name)
    watch = find_watch(name)
    assert watch is not None
    if name == "close-issues":
        if after or most or place:
            raise user_error("close-issues takes only --off")
        set_upkeep_setting(watch.setting, None if off else True)
    elif off:
        set_upkeep_setting(watch.setting, None)
    else:
        new = dict(before["settings"] or {})
        if after is not None:
            if (match := _AFTER.match(after)) is None:
                raise user_error("--after takes a time such as 10m, 24h or 2d")
            minutes = int(match[1]) * _MINUTES[match[2]]
            if name == "look-into":
                new["after_minutes"] = minutes
            elif minutes % 60:
                raise user_error("--after takes whole hours for make-issues, such as 24h")
            else:
                new["after_hours"] = minutes // 60
        if most is not None:
            new["most_a_day"] = most
        if place is not None:
            tracker, _, where = place.partition(":")
            if name != "make-issues" or not where:
                raise user_error("--in is for make-issues, such as --in github:acme/shop-data")
            new |= {"tracker": tracker, "place": where}
        if name == "make-issues" and "place" not in new:
            raise user_error(
                "say where the issues go",
                missing="--in",
                run="phlo upkeep set make-issues --in github:acme/shop-data",
            )
        set_upkeep_setting(watch.setting, new or True)
    return next(one for one in _jobs()["watches"] if one["name"] == name)


@upkeep_group.command("set", cls=PhloCommand)
@click.argument("job")
@click.option("--at", "expression", help="A cron schedule on the project's clock.")
@click.option("--after", help="How long a problem goes on first, such as 10m or 24h.")
@click.option("--most", type=click.IntRange(min=1), help="How many problems in a day.")
@click.option("--in", "place", help="Where issues go, such as github:acme/shop-data.")
@click.option("--off", is_flag=True, help="Do not do it.")
@json_option
@require_mutation_authorization("upkeep.set")
def set_cmd(
    job: str,
    expression: str | None,
    after: str | None,
    most: int | None,
    place: str | None,
    off: bool,
    output_json: bool,
) -> None:
    """Change when phlo does a job, or turn it off. phlo.yaml keeps it.

    With nothing else it is turned on at its usual time. --at is for jobs with a time of day.
    --after, --most and --in are for what phlo does about problems.

    Examples:
        phlo upkeep set updates --at "0 7 * * 1"
        phlo upkeep set look-into --after 10m --most 5
        phlo upkeep set make-issues --in github:acme/shop-data --after 24h
        phlo upkeep set updates --off
    """
    from phlo import cron
    from phlo.cli.commands.backup import turn_off_schedule, turn_on_schedule
    from phlo.cli.commands.backup_settings import set_tidy_time, set_upkeep_setting
    from phlo.config_schema import NEVER
    from phlo.hostjobs.upkeep import find_job

    _jobs()
    found = find_job(_known(job))
    if off and (expression or after or most or place):
        raise user_error("--off goes with nothing else")
    if found is None:
        if expression:
            raise user_error(f"{job} has no time of day", details=["It starts with a problem."])
        now = _set_watch(job, off=off, after=after, most=most, place=place)
        report(
            f"{now['title']}: {_small(now['when']) if now['when'] else 'off'}",
            output_json=output_json,
            job=job,
            settings=now["settings"],
        )
        if now["when"] and now["lacks"] and not output_json:
            show.warning(_LACKS[now["lacks"]])
        return
    if after or most or place:
        raise user_error(f"{job} takes --at or --off")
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
    if found is None:
        raise user_error(f"{job} starts by itself, when there is a problem")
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


def _small(words: str) -> str:
    return words[:1].lower() + words[1:]


def _who() -> str:
    import getpass

    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "someone at this computer"
