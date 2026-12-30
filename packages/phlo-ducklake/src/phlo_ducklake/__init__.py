"""DuckLake table store and catalogue for phlo: tables as Parquet on local disk."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_ducklake.catalog import DuckLakeCatalog
    from phlo_ducklake.plugin import DuckLakeResourceProvider
    from phlo_ducklake.resource import DuckLakeResource
    from phlo_ducklake.settings import DuckLakeSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "DuckLakeCatalog": ("phlo_ducklake.catalog", "DuckLakeCatalog"),
    "DuckLakeResourceProvider": ("phlo_ducklake.plugin", "DuckLakeResourceProvider"),
    "DuckLakeResource": ("phlo_ducklake.resource", "DuckLakeResource"),
    "DuckLakeSettings": ("phlo_ducklake.settings", "DuckLakeSettings"),
    "get_settings": ("phlo_ducklake.settings", "get_settings"),
}

__all__ = [
    "DuckLakeCatalog",
    "DuckLakeResource",
    "DuckLakeResourceProvider",
    "DuckLakeSettings",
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
