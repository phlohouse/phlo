"""Nessie CLI plugin registration.

Wires the branch command group into the plugin system via
cli_command_plugin_class; owns no logic beyond registration.
Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Registers the branch command group via phlo.plugins.base.
"""

from __future__ import annotations

from phlo.plugins.base import cli_command_plugin_class

from phlo_nessie.cli_branch import branch

NessieCliPlugin = cli_command_plugin_class(
    "NessieCliPlugin",
    name="nessie",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Nessie branch management commands",
    commands=[branch],
)
