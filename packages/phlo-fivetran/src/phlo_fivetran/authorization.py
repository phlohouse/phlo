"""phlo-fivetran CLI authorization table.

Declares which ``phlo fivetran`` commands change something (starting a sync)
and which only read, so regulated mode can govern them like every other
package CLI. Outside regulated mode nothing is enforced.
"""

from __future__ import annotations

from phlo.cli.authorization import CliSurfaceAdapter, cli_surface_adapter_class

SURFACE_NAME = "phlo-fivetran"
MUTATION_COMMANDS: frozenset[str] = frozenset(["fivetran.sync"])
READ_COMMANDS: frozenset[str] = frozenset(
    ["fivetran.connections", "fivetran.tables", "fivetran.status"]
)

FivetranSurfaceAdapter = cli_surface_adapter_class(
    "FivetranSurfaceAdapter",
    surface_name=SURFACE_NAME,
    mutation_commands=MUTATION_COMMANDS,
    read_commands=READ_COMMANDS,
    command_resource_map={"fivetran.sync": "connection"},
    command_action_map={"fivetran.sync": "connection.sync"},
    default_action_prefix="fivetran",
    default_resource_prefix="fivetran",
)


def get_adapter() -> CliSurfaceAdapter:
    """Return the shared FivetranSurfaceAdapter instance for this surface."""
    return FivetranSurfaceAdapter.get_instance()
