"""Register the ``phlo duckdb`` command group as a phlo CLI plugin."""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_duckdb.cli import duckdb_group

DuckDBCliPlugin = cli_command_plugin_class(
    "DuckDBCliPlugin",
    name="duckdb",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Query the lakehouse with DuckDB and check SQL portability to Trino",
    commands=[duckdb_group],
)
