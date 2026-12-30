"""DuckDB query engine for phlo: queries run in-process on the selected table store."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_duckdb.engine import DuckDBEngine
    from phlo_duckdb.plugin import DuckDBResourceProvider
    from phlo_duckdb.settings import DuckDBSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "DuckDBEngine": ("phlo_duckdb.engine", "DuckDBEngine"),
    "DuckDBResourceProvider": ("phlo_duckdb.plugin", "DuckDBResourceProvider"),
    "DuckDBSettings": ("phlo_duckdb.settings", "DuckDBSettings"),
    "get_settings": ("phlo_duckdb.settings", "get_settings"),
}

__all__ = [
    "DuckDBEngine",
    "DuckDBResourceProvider",
    "DuckDBSettings",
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
