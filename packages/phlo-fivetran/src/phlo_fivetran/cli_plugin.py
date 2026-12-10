"""CLI plugin registration for the ``phlo fivetran`` command group."""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_fivetran.cli import fivetran_group

FivetranCliPlugin = cli_command_plugin_class(
    "FivetranCliPlugin",
    name="fivetran",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Fivetran connection, table and sync commands",
    commands=[fivetran_group],
)
