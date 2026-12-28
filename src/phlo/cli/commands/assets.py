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


def _turn(names: Sequence[str], cron: str | None, *, off: bool, output_json: bool) -> None:
    from phlo.changes import live, model_files
    from phlo.cli.commands.exports import reload_orchestrator
    from phlo.config.project import load_project_model
    from phlo.description_files import WordsFor
    from phlo.descriptions import plan_words

    root = _root()
    chosen = _chosen(known_assets(), names, cron)
    changed = [row for row in chosen if row["turned_off"] != off]
    word = "off" if off else "on"
    warnings: list[str] = []
    if changed:
        files = plan_words(
            root,
            [
                WordsFor(
                    table=row["table"] or row["asset"],
                    asset=row["asset"],
                    turned_off=off,
                )
                for row in changed
            ],
        )
        model_files.prepare(root, [file.path for file in files])
        for file in files:
            live.replace_text(model_files.checked_path(root, file.path), file.content)
        turned = [row["asset"] for row in changed]
        logger.info("assets_turned", assets=turned, turned=word)
        if load_project_model(root).changes.commit:
            try:
                live.commit(root, [file.path for file in files], f"Turn {word} {', '.join(turned)}")
            except PhloConfigError as exc:
                warnings.append(f"The files are written but not committed: {exc.message}")
        reload_orchestrator()
    if output_json:
        echo_json(
            {
                "turned": word,
                "assets": [row["asset"] for row in chosen],
                "changed": [row["asset"] for row in changed],
            },
            warnings=warnings,
        )
        return
    for warning in warnings:
        click.echo(f"Warning: {warning}", err=True)
    for row in chosen:
        already = "" if row in changed else "already "
        click.echo(f"{row['asset']} is {already}{word}")
    if off and changed:
        some = " ".join(row["asset"] for row in changed) if len(changed) < 6 else "ASSET"
        click.echo(f"To turn {'it' if len(changed) == 1 else 'them'} on: phlo assets on {some}")
