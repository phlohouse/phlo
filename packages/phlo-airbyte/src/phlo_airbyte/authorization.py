"""phlo-airbyte CLI authorization table.

Declares which ``phlo airbyte`` commands change something (starting a sync)
and which only read, so regulated mode can govern them like every other
package CLI. Outside regulated mode nothing is enforced.
"""

from __future__ import annotations

from phlo.cli.authorization import CliSurfaceAdapter, cli_surface_adapter_class

SURFACE_NAME = "phlo-airbyte"
MUTATION_COMMANDS: frozenset[str] = frozenset(["airbyte.sync"])
READ_COMMANDS: frozenset[str] = frozenset(["airbyte.connections", "airbyte.status"])

AirbyteSurfaceAdapter = cli_surface_adapter_class(
    "AirbyteSurfaceAdapter",
    surface_name=SURFACE_NAME,
    mutation_commands=MUTATION_COMMANDS,
    read_commands=READ_COMMANDS,
    command_resource_map={"airbyte.sync": "connection"},
    command_action_map={"airbyte.sync": "connection.sync"},
    default_action_prefix="airbyte",
    default_resource_prefix="airbyte",
)


def get_adapter() -> CliSurfaceAdapter:
    """Return the shared AirbyteSurfaceAdapter instance for this surface."""
    return AirbyteSurfaceAdapter.get_instance()
