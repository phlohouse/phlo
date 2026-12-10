"""Register the `phlo catalog` CLI command group."""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_catalog_plugin.cli import catalog_group

CatalogCliPlugin = cli_command_plugin_class(
    "CatalogCliPlugin",
    name="catalog",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Data catalogue sync, export, and status commands",
    commands=[catalog_group],
)
