"""phlo data lineage tracking and visualization package.

This package provides comprehensive data lineage tracking capabilities for phlo,
including row-level provenance, column-level mappings, and graph-based asset
dependency visualization.

Modules:
    graph: LineageGraph implementation for asset dependency analysis.
    store: PostgreSQL-backed persistence for row and column lineage.
    settings: Configuration management for lineage features.
    dbt_column_lineage: dbt manifest extraction for column-level lineage.
    lineage_sink: Capability provider for the lineage system.
    hooks_plugin: Event-driven lineage graph updates.
    cli_lineage: CLI commands for lineage visualization and analysis.
    cli_plugin: CLI command registration.
    observatory_plugin: Observatory UI extension for lineage graphs.
    resource_provider: Capability provider for the plugin system.

Example:
    >>> from phlo_lineage import LineageStore, get_lineage_graph
    >>> store = LineageStore("postgresql://...")
    >>> graph = get_lineage_graph()

See Also:
    - Documentation: docs/reference/packages.md
    - Repository: https://github.com/phlohouse/phlo

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_lineage.graph import LineageGraph, get_lineage_graph
    from phlo_lineage.settings import LineageSettings, get_settings
    from phlo_lineage.store import ColumnLineage, LineageStore, generate_row_id

_EXPORTS: dict[str, tuple[str, str]] = {
    "LineageGraph": ("phlo_lineage.graph", "LineageGraph"),
    "get_lineage_graph": ("phlo_lineage.graph", "get_lineage_graph"),
    "LineageSettings": ("phlo_lineage.settings", "LineageSettings"),
    "get_settings": ("phlo_lineage.settings", "get_settings"),
    "ColumnLineage": ("phlo_lineage.store", "ColumnLineage"),
    "LineageStore": ("phlo_lineage.store", "LineageStore"),
    "generate_row_id": ("phlo_lineage.store", "generate_row_id"),
}

__all__ = [
    "ColumnLineage",
    "LineageGraph",
    "get_lineage_graph",
    "LineageStore",
    "generate_row_id",
    "LineageSettings",
    "get_settings",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
