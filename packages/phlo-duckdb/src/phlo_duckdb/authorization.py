"""CLI authorization table for the phlo-duckdb surface.

``duckdb.query`` with mutating SQL writes datasets; reads and the portability
check are read-only.
"""

from __future__ import annotations

from phlo.cli.authorization import CliSurfaceAdapter, cli_surface_adapter_class

SURFACE_NAME = "phlo-duckdb"
FRAMEWORK_TYPE = "cli"
MUTATION_COMMANDS: frozenset[str] = frozenset(["duckdb.query"])
READ_COMMANDS: frozenset[str] = frozenset(["duckdb.tables", "duckdb.portability"])
COMMAND_RESOURCE_MAP: dict[str, str] = {"duckdb.query": "dataset"}
COMMAND_ACTION_MAP: dict[str, str] = {"duckdb.query": "dataset.write"}

DuckDBSurfaceAdapter = cli_surface_adapter_class(
    "DuckDBSurfaceAdapter",
    surface_name=SURFACE_NAME,
    mutation_commands=MUTATION_COMMANDS,
    read_commands=READ_COMMANDS,
    command_resource_map=COMMAND_RESOURCE_MAP,
    command_action_map=COMMAND_ACTION_MAP,
    default_action_prefix="duckdb",
    default_resource_prefix="duckdb",
)


def get_adapter() -> CliSurfaceAdapter:
    """Return the shared phlo-duckdb CLI authorization adapter instance."""
    return DuckDBSurfaceAdapter.get_instance()
