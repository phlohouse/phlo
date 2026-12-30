"""phlo Trino package - Distributed SQL query engine integration.

This package provides Trino integration for the phlo data platform,
including resource management and query capabilities.

Exports:
    TrinoResourceProvider: Plugin providing Trino resources.
    TrinoServicePlugin: Service plugin for Trino orchestration.
    TrinoResource: Core resource for Trino connections and queries.
    TrinoSettings: Configuration settings for Trino connections.
    get_settings: Cached settings factory function.

Example:
    >>> from phlo_trino import TrinoResource, get_settings
    >>> settings = get_settings()
    >>> trino = TrinoResource()
    >>> results = trino.execute("SELECT * FROM my_table")

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_trino.plugin import TrinoResourceProvider, TrinoServicePlugin
    from phlo_trino.resource import TrinoResource
    from phlo_trino.settings import TrinoSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "TrinoResourceProvider": ("phlo_trino.plugin", "TrinoResourceProvider"),
    "TrinoServicePlugin": ("phlo_trino.plugin", "TrinoServicePlugin"),
    "TrinoResource": ("phlo_trino.resource", "TrinoResource"),
    "TrinoSettings": ("phlo_trino.settings", "TrinoSettings"),
    "get_settings": ("phlo_trino.settings", "get_settings"),
}

__version__ = version("phlo-trino")

__all__ = [
    "TrinoResourceProvider",
    "TrinoServicePlugin",
    "TrinoResource",
    "TrinoSettings",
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
