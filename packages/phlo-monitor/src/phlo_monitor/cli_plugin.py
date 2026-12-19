"""Contributes ``phlo monitor`` to the phlo CLI.

Loaded through the ``phlo.plugins.cli`` entry point; owns no logic beyond
registration.
"""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_monitor.cli import monitor_cmd

MonitorCliPlugin = cli_command_plugin_class(
    "MonitorCliPlugin",
    name="monitor",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="phlo monitor: watch services, assets, pipelines and runs live",
    commands=[monitor_cmd],
)
