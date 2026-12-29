"""DBOS CLI plugin registration.

Registers ``phlo run``, ``phlo backfill``, ``phlo status`` and ``phlo worker`` for
projects whose orchestrator is DBOS.
"""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_dbos.cli import backfill, run_assets, status, worker

DbosCliPlugin = cli_command_plugin_class(
    "DbosCliPlugin",
    name="dbos",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="DBOS CLI commands (run, backfill, status, worker)",
    commands=[run_assets, backfill, status, worker],
    orchestrator="dbos",
)
