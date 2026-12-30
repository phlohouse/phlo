"""Root command metadata and lazy resolution.

Help uses static descriptions, not provider imports. The complete Click tree is
loaded explicitly by the command catalogue and reference-document generator.
"""

from __future__ import annotations

from contextlib import redirect_stdout
from importlib import import_module
from io import StringIO
from typing import TYPE_CHECKING

import click

from phlo.cli.contract import PhloGroup, format_command_rows, short_help

if TYPE_CHECKING:
    from collections.abc import Callable

#: Root help groups commands by the job they do, in this order. A command not
#: named here (one an installed package adds) is listed under "More commands".
ROOT_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Start and check a project", ("init", "doctor", "status", "monitor", "why", "help")),
    (
        "Build and run pipelines",
        (
            "dev",
            "pipeline",
            "run",
            "try",
            "backfill",
            "assets",
            "wap",
            "test",
            "dbt",
            "transform",
            "sling",
            "connections",
        ),
    ),
    (
        "Query and describe data",
        (
            "query",
            "duckdb",
            "trino",
            "tables",
            "branch",
            "catalog",
            "lineage",
            "schema",
            "contracts",
            "products",
            "semantic",
            "metrics",
        ),
    ),
    (
        "Govern and deliver data",
        ("governance", "retention", "exports", "connect", "authz", "audit", "compliance"),
    ),
    (
        "Run the stack",
        (
            "services",
            "helper",
            "share",
            "logs",
            "secrets",
            "alerts",
            "backup",
            "restore",
            "storage",
            "deploy",
            "host",
            "upgrade",
            "migrate",
            "operations",
            "config",
            "env",
        ),
    ),
    (
        "Use a service directly",
        (
            "postgres",
            "postgrest",
            "minio",
            "clickhouse",
            "clickstack",
            "kafka",
            "polaris",
            "hasura",
            "openmetadata",
            "airbyte",
            "fivetran",
        ),
    ),
    ("Extend phlo", ("packages", "plugin", "mcp", "agents", "commands", "support")),
)


#: In ``Context.meta``: the command someone typed, with all its words.
COMMAND_LINE = "phlo_command_line"


class LazyPhloGroup(PhloGroup):
    """Resolve built-ins individually and discover extensions on a lookup miss."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lazy_commands: dict[str, tuple[str, str]] = {}
        # Commands that phlo runs itself. Help leaves them out without loading them.
        self.hidden_commands: frozenset[str] = frozenset()
        self.plugin_help: Callable[[], dict[str, str]] = dict
        self.load_plugins: Callable[[], None] | None = None
        # Loads only the extensions known to provide a command, before the full scan.
        self.load_plugins_for: Callable[[str], None] | None = None

    def invoke(self, ctx: click.Context) -> object:
        # Click has taken the words apart by the time the group's own function runs.
        ctx.meta[COMMAND_LINE] = [*ctx._protected_args, *ctx.args]
        return super().invoke(ctx)

    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted(set(self.commands) | self.lazy_commands.keys() | self.plugin_help().keys())

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        # Imports and provider initialization are not command output.
        with redirect_stdout(StringIO()):
            if cmd_name in self.lazy_commands:
                target, _ = self.lazy_commands[cmd_name]
                module, attribute = target.split(":")
                command = getattr(import_module(module), attribute)
                if not isinstance(command, click.Command):
                    command = command()
                self.add_command(command, cmd_name)
                del self.lazy_commands[cmd_name]
            command = super().get_command(ctx, cmd_name)
            if command is None and self.load_plugins_for is not None:
                self.load_plugins_for(cmd_name)
                command = super().get_command(ctx, cmd_name)
            if command is None and self.load_plugins is not None:
                self.load_plugins()
                command = super().get_command(ctx, cmd_name)
        return command

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        # Click's default formatter resolves every command, defeating laziness.
        plugin_help = self.plugin_help()
        names = sorted(set(self.commands) | self.lazy_commands.keys() | plugin_help.keys())
        summaries: dict[str, str] = {}
        for name in names:
            if name in self.hidden_commands:
                continue
            command = self.commands.get(name)
            if command is not None:
                if command.hidden:
                    continue
                summaries[name] = short_help(command)
            else:
                text = (
                    self.lazy_commands[name][1] if name in self.lazy_commands else plugin_help[name]
                )
                summaries[name] = short_help(click.Command(name, help=text))
        placed: set[str] = set()
        for heading, members in ROOT_SECTIONS:
            rows = [(name, summaries[name]) for name in members if name in summaries]
            placed.update(name for name, _ in rows)
            format_command_rows(formatter, rows, heading)
        others = [(name, text) for name, text in summaries.items() if name not in placed]
        format_command_rows(formatter, others, "More commands")

    def load_commands(self) -> None:
        """Load the full command contract without executing command callbacks."""
        with click.Context(self) as ctx, redirect_stdout(StringIO()):
            for name in list(self.lazy_commands):
                self.get_command(ctx, name)
            if self.load_plugins is not None:
                self.load_plugins()
