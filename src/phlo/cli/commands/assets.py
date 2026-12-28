"""``phlo assets``: which assets the project has, and turning them off and on.

Turned off is written in ``descriptions/<table>.yml`` (:mod:`phlo.descriptions`), so it
goes with the project's files and counts on every orchestrator.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, user_error
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.group("assets", cls=PhloGroup)
def assets_group() -> None:
    """List the project's assets, and turn them off and on."""


def _root() -> Path:
    from phlo.config.env import resolve_project_root

    return Path(resolve_project_root(None)).resolve()


def _described() -> list[dict[str, Any]]:
    """What the project's code declares, for the assets that phlo runs."""
    from phlo.orchestrators.turned_off import CRON_WHEN_ON, is_turned_off
    from phlo.orchestrators.workflows import load_workflow_specs, workflows_folder

    return [
        {
            "asset": spec.key,
            "table": spec.metadata.get("phlo/relation"),
            "group": spec.group,
            "kinds": sorted(spec.kinds),
            "tags": dict(sorted(spec.tags.items())),
            "reads": list(spec.deps),
            "cron": spec.run.cron or spec.metadata.get(CRON_WHEN_ON),
            "turned_off": is_turned_off(spec),
        }
        for spec in sorted(
            load_workflow_specs(workflows_folder(_root())).assets, key=lambda one: one.key
        )
        if spec.run is not None
    ]


def known_assets() -> list[dict[str, Any]]:
    """The assets as ``phlo assets list`` gives them, from where the project's runs are."""
    done = subprocess.run(
        [sys.executable, "-m", "phlo", "assets", "list", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    for text in (done.stdout, done.stderr):
        start = 0 if text.startswith("{") else text.find("\n{") + 1
        try:
            answer = json.loads(text[start:])
        except ValueError:
            continue
        if done.returncode == 0:
            return answer["data"]["assets"]
        raise PhloConfigError(
            message="The project's assets could not be read",
            suggestions=[str(error) for error in answer.get("errors") or []],
        )
    raise PhloConfigError(
        message="The project's assets could not be read",
        suggestions=[done.stderr.strip()[-2000:] or "Run `phlo assets list` to see why"],
    )


@assets_group.command("list", cls=PhloCommand)
@click.option("--off", "only_off", is_flag=True, help="Only those that are turned off.")
@click.option("--local", is_flag=True, hidden=True)
@json_option
def list_cmd(only_off: bool, local: bool, output_json: bool) -> None:
    """List the assets, with their schedule and whether they are turned off.

    \b
    Examples:
      phlo assets list
      phlo assets list --off
    """
    from phlo.cli.commands.exports import run_in_orchestrator

    if not local:
        # The stack's own packages are where its runs are.
        options = [*(["--off"] if only_off else []), *(["--json"] if output_json else [])]
        status = run_in_orchestrator(["phlo", "assets", "list", "--local", *options])
        if status is not None:
            sys.exit(status)
    rows = [row for row in _described() if row["turned_off"] or not only_off]
    if output_json:
        echo_json({"assets": rows})
        return
    if not rows:
        click.echo("Nothing is turned off." if only_off else "This project has no assets yet.")
        return
    width = max(len("ASSET"), *(len(row["asset"]) for row in rows))
    click.echo(f"{'ASSET':<{width}}  {'STATE':<5}  SCHEDULE")
    for row in rows:
        state = "off" if row["turned_off"] else "on"
        click.echo(f"{row['asset']:<{width}}  {state:<5}  {row['cron'] or '-'}")


@assets_group.command("off", cls=PhloCommand)
@click.argument("assets", nargs=-1)
@click.option("--cron", help="Everything on this schedule, such as '0 6 * * *'.")
@json_option
@require_mutation_authorization("assets.off")
def off_cmd(assets: tuple[str, ...], cron: str | None, output_json: bool) -> None:
    """Turn assets off: nothing runs them, and their tables stay as they are.

    Schedules, watches and backfills leave them out, and so do selections such as
    orders+. Nobody is told that they are late. What reads their tables goes on
    with the last data. ASSETS are names, or a selection as `phlo materialize`
    takes it.

    \b
    Examples:
      phlo assets off dlt_orders
      phlo assets off 'group:marketing'
      phlo assets off --cron '0 6 * * *'
    """
    _turn(assets, cron, off=True, output_json=output_json)


@assets_group.command("on", cls=PhloCommand)
@click.argument("assets", nargs=-1)
@click.option("--cron", help="Everything that was on this schedule, such as '0 6 * * *'.")
@json_option
@require_mutation_authorization("assets.on")
def on_cmd(assets: tuple[str, ...], cron: str | None, output_json: bool) -> None:
    """Turn assets on again. Their schedules go on from the next time.

    \b
    Examples:
      phlo assets on dlt_orders
      phlo assets on --cron '0 6 * * *'
    """
    _turn(assets, cron, off=False, output_json=output_json)


def _chosen(
    rows: Sequence[dict[str, Any]], names: Sequence[str], cron: str | None
) -> list[dict[str, Any]]:
    from phlo.capabilities.specs import AssetSpec
    from phlo.orchestrators.asset_selection import SelectionError, resolve_selection

    if bool(names) == (cron is not None):
        raise user_error("Name the assets, or give --cron.")
    if cron is not None:
        wanted = " ".join(cron.split())
        found = [row for row in rows if row["cron"] and " ".join(row["cron"].split()) == wanted]
        if not found:
            crons = sorted({row["cron"] for row in rows if row["cron"]})
            raise user_error(
                f"Nothing is on the schedule {wanted!r}. "
                + (f"There are: {', '.join(crons)}" if crons else "No asset has a schedule.")
            )
        return found
    specs = [
        AssetSpec(
            key=row["asset"],
            group=row["group"],
            description=None,
            kinds=set(row["kinds"]),
            tags=row["tags"],
            deps=row["reads"],
        )
        for row in rows
    ]
    # By its table's name too, which is how people know it, and as Dagster writes it.
    keys = {row["table"].lower(): row["asset"] for row in rows if row["table"]}
    keys |= {row["asset"].replace("/", ".").lower(): row["asset"] for row in rows}
    terms = [term for name in names for term in name.split(",")]
    known = [keys.get(term.replace("/", ".").lower(), term) for term in terms]
    try:
        chosen = set(resolve_selection(",".join(known), specs))
    except SelectionError as exc:
        raise user_error(str(exc)) from exc
    return [row for row in rows if row["asset"] in chosen]


def _put_in_files(changed: Sequence[dict[str, Any]], word: str) -> tuple[str, bool, list[str]]:
    """Keep it as a change, and put that live unless it needs a review first.

    Gives the change's id, whether it is live, and what went wrong with its commit.
    """
    from phlo.changes import live, model_files, records
    from phlo.cli._local_user import local_user
    from phlo.cli.commands.exports import reload_orchestrator
    from phlo.config.project import load_project_model
    from phlo.description_files import WordsFor
    from phlo.descriptions import plan_words

    root = _root()
    words = [
        WordsFor(table=row["table"] or row["asset"], asset=row["asset"], turned_off=word == "off")
        for row in changed
    ]
    turned = [row["asset"] for row in changed]
    about, now, who = turned[0] if len(turned) == 1 else "assets", records.now(), local_user()
    change = records.Change(
        id=records.new_id(root, about),
        model=about,
        note=f"Turn {word} {', '.join(turned)}"[:4000],
        by=who,
        created_at=now,
        updated_at=now,
        files=[
            records.ChangedFile(
                path=file.path, before=model_files.read(root, file.path), content=file.content
            )
            for file in plan_words(root, words)
        ],
    )
    records.write(root, change)
    settings = load_project_model(root).changes
    if settings.review == "required":
        return change.id, False, []
    outcome = live.put_live(root, change, by=who)
    logger.info("assets_turned", assets=turned, turned=word, change=change.id)
    warnings = []
    if settings.commit:
        try:
            outcome.live.commit = live.commit(
                root, [file.path for file in change.files], f"{change.note}\n\nChange {change.id}"
            )
        except PhloConfigError as exc:
            warnings.append(f"The files are written but not committed: {exc.message}")
    outcome.live.build = "failed"
    try:
        reload_orchestrator()
        outcome.live.build = "done"
    except PhloConfigError as exc:
        outcome.live.said = exc.message
        raise
    finally:
        records.keep(root, outcome)
    return change.id, True, warnings


def _turn(names: Sequence[str], cron: str | None, *, off: bool, output_json: bool) -> None:
    chosen = _chosen(known_assets(), names, cron)
    changed = [row for row in chosen if row["turned_off"] != off]
    word = "off" if off else "on"
    change, live, warnings = _put_in_files(changed, word) if changed else (None, True, [])
    if output_json:
        echo_json(
            {
                "turned": word,
                "assets": [row["asset"] for row in chosen],
                "changed": [row["asset"] for row in changed],
                "change": change,
                "state": "live" if live else "waits_for_review",
            },
            warnings=warnings,
        )
        return
    for warning in warnings:
        click.echo(f"Warning: {warning}", err=True)
    if not live:
        click.echo(f"Nothing is turned {word} yet: this project needs a review first.")
        click.echo(f"Ask for one on the page of change {change} in Observatory, under Changes.")
        return
    for row in chosen:
        already = "" if row in changed else "already "
        click.echo(f"{row['asset']} is {already}{word}")
    if off and changed:
        some = " ".join(row["asset"] for row in changed) if len(changed) < 6 else "ASSET"
        click.echo(f"To turn {'it' if len(changed) == 1 else 'them'} on: phlo assets on {some}")
