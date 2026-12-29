"""Plugin management commands.

The `phlo plugin` group is for people who write a plugin: it has create and check.
The other modules here (list, info, search, install, update) are the commands of
`phlo packages`, which phlo.cli.commands.packages assembles.
"""

from __future__ import annotations

import click

from phlo.cli.commands.plugin.check import check_cmd
from phlo.cli.commands.plugin.create import create_cmd
from phlo.cli.contract import PhloGroup


@click.group(name="plugin", cls=PhloGroup)
def plugin_group():
    """Write a plugin for phlo, and check it."""


# Register commands
plugin_group.add_command(create_cmd)
plugin_group.add_command(check_cmd)

__all__ = ["plugin_group"]
