"""``phlo agents``: what agents may do in this project without a person."""

from __future__ import annotations

import re
from pathlib import Path
from typing import cast, get_args

import click

from phlo.agents import USUAL, agent_levels, with_levels
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, only_looks, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.project import clear_config_cache
from phlo.config.project_file import read_project_files
from phlo.config_schema import AgentLevel

_NAME = re.compile(r"[a-z][a-z0-9_.]{0,127}")


@click.group("agents", cls=PhloGroup)
def agents_group() -> None:
    """See and change what agents may do without asking.

    An agent that connects over MCP can ask for everything that a person can do.
    Each action is `auto`, `ask` or `never`. It is `ask` unless you say otherwise:
    then it waits in Observatory until a person approves it.

    Examples:
        phlo agents list
        phlo agents set asset_run=auto branch_delete=never
    """


@agents_group.command("list", cls=PhloCommand)
@json_option
@only_looks
def list_levels(output_json: bool) -> None:
    """List the actions that do not wait for a person, or never happen.

    Observatory lists every action, under Agent requests.

    Examples:
        phlo agents list
        phlo agents list --json
    """
    levels = agent_levels(_root())
    if output_json:
        echo_json({"usual": USUAL, "actions": levels})
        return
    show.table(["Action", "Level"], sorted(levels.items()))
    show.line(
        "Everything else is ask: a person approves it."
        if levels
        else "Every action is ask: a person approves it."
    )
    show.what_next([("phlo agents set <action>=<level>", "change one")])


@agents_group.command("set", cls=PhloCommand)
@click.argument("levels", nargs=-1, required=True, metavar="ACTION=LEVEL...")
@json_option
@require_mutation_authorization("agents.set")
def set_levels(levels: tuple[str, ...], output_json: bool) -> None:
    """Say what happens when an agent asks for an action.

    LEVEL is `auto` to run it at once, `ask` to have a person approve it, or
    `never`. What changes access, passwords, files or settings, and what a person
    has to sign, always waits for one, also when it says `auto` here.

    Examples:
        phlo agents set asset_run=auto
        phlo agents set branch_delete=never run_cancel=ask
    """
    asked = dict(_asked(text) for text in levels)
    root = _root()
    files = read_project_files(root)
    changes = files.changed(with_levels(files.document, asked))
    write_settings(root, changes)
    clear_config_cache()
    if output_json:
        echo_json({"actions": agent_levels(root), "changed": bool(changes)})
        return
    show.done(
        "Changed what agents may do" if changes else "Nothing changed: it was so already",
        sorted(agent_levels(root).items()),
    )


def _root() -> Path:
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return root


def _asked(text: str) -> tuple[str, AgentLevel]:
    name, _, level = text.partition("=")
    if not _NAME.fullmatch(name) or level not in get_args(AgentLevel):
        raise user_error(
            f"{text!r} is not ACTION=LEVEL, with auto, ask or never", run="phlo agents list"
        )
    return name, cast(AgentLevel, level)
