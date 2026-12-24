"""Airflow CLI plugin registration.

Registers ``phlo materialize``, ``phlo backfill`` and ``phlo status`` for projects whose
orchestrator is Airflow; the CLI prefers them over another orchestrator's
commands of the same name only when Airflow is the active orchestrator.
"""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_airflow.cli import backfill, materialize, status

AirflowCliPlugin = cli_command_plugin_class(
    "AirflowCliPlugin",
    name="airflow",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Airflow CLI commands (materialize, backfill, status)",
    commands=[materialize, backfill, status],
    orchestrator="airflow",
)
