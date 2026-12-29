"""The `phlo packages` group: what is installed in the project, and what could be.

The commands live beside `phlo plugin`, which is for people who write a package.
"""

from __future__ import annotations

import click

from phlo.cli.commands.plugin.info import info_cmd
from phlo.cli.commands.plugin.install import install_cmd
from phlo.cli.commands.plugin.list import list_cmd
from phlo.cli.commands.plugin.search import search_cmd
from phlo.cli.commands.plugin.update import update_cmd
from phlo.cli.contract import PhloGroup


@click.group(name="packages", cls=PhloGroup)
def packages_group():
    """Find, install and update the packages of this project."""


for command in (list_cmd, search_cmd, info_cmd, install_cmd, update_cmd):
    packages_group.add_command(command)

__all__ = ["packages_group"]
