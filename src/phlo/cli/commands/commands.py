"""Discover the installed CLI contract without invoking domain operations.

The Click tree is the source of truth: optional package commands appear only
when registered. Agents can inspect parameters and supported output/preview
modes before choosing a command; humans get a compact command catalogue.
"""

from __future__ import annotations

from typing import Any

import click

from phlo.cli import show
from phlo.cli.contract import NO_JSON_ATTRIBUTE, GlobalOption, PhloCommand
from phlo.cli.output import json_envelope


def _describe(command: click.Command, path: list[str]) -> dict[str, Any]:
    parameters = []
    flags: set[str] = set()
    for param in command.params:
        if isinstance(param, GlobalOption):
            # Listed with the root command, which owns it, but still a flag this command takes.
            if not getattr(command, NO_JSON_ATTRIBUTE, None):
                flags.update(param.opts)
            continue
        options = list(param.opts) if isinstance(param, click.Option) else []
        flags.update(options)
        item: dict[str, Any] = {
            "name": param.name,
            "kind": "option" if isinstance(param, click.Option) else "argument",
            "options": options,
            "type": param.type.name,
            "required": param.required,
            "nargs": param.nargs,
        }
        if isinstance(param, click.Option):
            item.update(multiple=param.multiple, is_flag=param.is_flag, help=param.help)
            item["secondary_options"] = list(param.secondary_opts)
        if isinstance(param.type, click.Choice):
            item["choices"] = list(param.type.choices)
        parameters.append(item)
    group = isinstance(command, click.Group)
    return {
        "command": " ".join(path),
        "description": command.get_short_help_str(limit=200),
        "kind": "group" if group else "command",
        "parameters": parameters,
        "capabilities": {
            "json": "--json" in flags and not group,
            "dry_run": "--dry-run" in flags,
            "confirmation_flag": "--yes" in flags,
        },
    }


def commands_of(group: click.Group) -> list[tuple[str, click.Command]]:
    """The commands of a group that help shows, with those it only has when asked."""
    with click.Context(group) as ctx:
        found = {name: group.get_command(ctx, name) for name in sorted(group.list_commands(ctx))}
    return [(name, child) for name, child in found.items() if child and not child.hidden]


def describe_commands(root: click.Group, path: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Return deterministic metadata from registered commands, never execute them."""
    from phlo.cli.lazy import LazyPhloGroup

    if isinstance(root, LazyPhloGroup) and not path:
        root.load_commands()
    command: click.Command = root
    prefix = ["phlo"]
    for part in path:
        if not isinstance(command, click.Group):
            raise click.BadParameter(f"Unknown command path: {' '.join(path)}", param_hint="PATH")
        with click.Context(command) as ctx:
            child = command.get_command(ctx, part)
        if child is None:
            raise click.BadParameter(f"Unknown command path: {' '.join(path)}", param_hint="PATH")
        command = child
        prefix.append(part)
    items = [_describe(command, prefix)]

    def visit(group: click.Group, parent: list[str]) -> None:
        for name, child in commands_of(group):
            child_path = [*parent, name]
            items.append(_describe(child, child_path))
            if isinstance(child, click.Group):
                visit(child, child_path)

    if isinstance(command, click.Group):
        visit(command, prefix)
    return items


@click.command("commands", cls=PhloCommand)
@click.argument("path", nargs=-1)
@click.option(
    "--json", "output_json", is_flag=True, help="Emit installed command metadata as JSON."
)
@click.pass_context
def commands_cmd(ctx: click.Context, path: tuple[str, ...], output_json: bool) -> None:
    """List installed commands and their output, preview, and confirmation options.

    Examples:
        phlo commands
        phlo commands services reset --json
        phlo --json commands
    """
    root = ctx.find_root().command
    if not isinstance(root, click.Group):
        raise click.ClickException("Command discovery must be invoked through phlo.")
    items = describe_commands(root, path)
    if output_json:
        show.raw(json_envelope(data={"commands": items}))
        return
    show.table(
        ["Command", "Options", "What it does"],
        [
            [
                item["command"],
                ", ".join(
                    said
                    for name, said in (("json", "--json"), ("dry_run", "--dry-run"))
                    if item["capabilities"][name]
                ),
                item["description"],
            ]
            for item in items
            if item["kind"] != "group"
        ],
    )
    show.what_next(
        [("phlo commands <command path> --json", "see its parameters and what it can do")]
    )
