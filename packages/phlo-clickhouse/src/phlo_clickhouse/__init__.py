"""ClickHouse service and resource plugin package.

This package provides ClickHouse integration for the phlo data platform,
including service plugins, resource providers, CLI commands, and configuration
tools for managing ClickHouse databases.

Example:
    Basic usage of the ClickHouse package:

    >>> from phlo_clickhouse import ClickHouseResource, get_settings
    >>> settings = get_settings()
    >>> resource = ClickHouseResource()
    >>> resource.execute("SELECT 1")
    [[1]]
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_clickhouse.authorization import ClickHouseSurfaceAdapter
    from phlo_clickhouse.authorization import get_adapter as get_clickhouse_adapter
    from phlo_clickhouse.plugin import (
        ClickHouseResourceProvider,
        ClickHouseServicePlugin,
        ClickHouseSetupServicePlugin,
    )
    from phlo_clickhouse.resource import ClickHouseResource
    from phlo_clickhouse.settings import ClickHouseSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "ClickHouseSurfaceAdapter": ("phlo_clickhouse.authorization", "ClickHouseSurfaceAdapter"),
    "get_clickhouse_adapter": ("phlo_clickhouse.authorization", "get_adapter"),
    "ClickHouseResourceProvider": ("phlo_clickhouse.plugin", "ClickHouseResourceProvider"),
    "ClickHouseServicePlugin": ("phlo_clickhouse.plugin", "ClickHouseServicePlugin"),
    "ClickHouseSetupServicePlugin": ("phlo_clickhouse.plugin", "ClickHouseSetupServicePlugin"),
    "ClickHouseResource": ("phlo_clickhouse.resource", "ClickHouseResource"),
    "ClickHouseSettings": ("phlo_clickhouse.settings", "ClickHouseSettings"),
    "get_settings": ("phlo_clickhouse.settings", "get_settings"),
}

__version__ = version("phlo-clickhouse")

__all__ = [
    "ClickHouseResource",
    "ClickHouseResourceProvider",
    "ClickHouseServicePlugin",
    "ClickHouseSetupServicePlugin",
    "ClickHouseSettings",
    "ClickHouseSurfaceAdapter",
    "get_clickhouse_adapter",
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
