"""phlo dbt integration package.

This package provides dbt integration for the phlo data platform, including:
- Asset specification generation from dbt manifests
- Runtime configuration management for dbt profiles
- Project scaffolding utilities
- CLI commands for dbt operations

Example:
    >>> from phlo_dbt import build_dbt_asset_specs, DbtRuntimeConfig
    >>> specs = build_dbt_asset_specs()
    >>> config = DbtRuntimeConfig(target_name="prod")

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_dbt.assets import build_dbt_asset_specs
    from phlo_dbt.helpers import (
        DbtManifestTable,
        build_partition_vars,
        ensure_compiled,
        extract_manifest_tables,
        normalize_selectors,
        select_manifest_models,
    )
    from phlo_dbt.runtime_config import (
        DEFAULT_DBT_TARGET,
        DbtRuntimeConfig,
        ensure_dbt_profile,
        render_dbt_profile_yaml,
        resolve_dbt_runtime_config,
        resolve_dbt_target_name,
        write_dbt_profile,
    )
    from phlo_dbt.scaffold import write_dbt_scaffold
    from phlo_dbt.settings import DbtSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "build_dbt_asset_specs": ("phlo_dbt.assets", "build_dbt_asset_specs"),
    "DbtManifestTable": ("phlo_dbt.helpers", "DbtManifestTable"),
    "build_partition_vars": ("phlo_dbt.helpers", "build_partition_vars"),
    "ensure_compiled": ("phlo_dbt.helpers", "ensure_compiled"),
    "extract_manifest_tables": ("phlo_dbt.helpers", "extract_manifest_tables"),
    "normalize_selectors": ("phlo_dbt.helpers", "normalize_selectors"),
    "select_manifest_models": ("phlo_dbt.helpers", "select_manifest_models"),
    "DEFAULT_DBT_TARGET": ("phlo_dbt.runtime_config", "DEFAULT_DBT_TARGET"),
    "DbtRuntimeConfig": ("phlo_dbt.runtime_config", "DbtRuntimeConfig"),
    "ensure_dbt_profile": ("phlo_dbt.runtime_config", "ensure_dbt_profile"),
    "render_dbt_profile_yaml": ("phlo_dbt.runtime_config", "render_dbt_profile_yaml"),
    "resolve_dbt_runtime_config": ("phlo_dbt.runtime_config", "resolve_dbt_runtime_config"),
    "resolve_dbt_target_name": ("phlo_dbt.runtime_config", "resolve_dbt_target_name"),
    "write_dbt_profile": ("phlo_dbt.runtime_config", "write_dbt_profile"),
    "write_dbt_scaffold": ("phlo_dbt.scaffold", "write_dbt_scaffold"),
    "DbtSettings": ("phlo_dbt.settings", "DbtSettings"),
    "get_settings": ("phlo_dbt.settings", "get_settings"),
}

__all__ = [
    "DEFAULT_DBT_TARGET",
    "DbtRuntimeConfig",
    "DbtSettings",
    "DbtManifestTable",
    "build_partition_vars",
    "build_dbt_asset_specs",
    "ensure_compiled",
    "ensure_dbt_profile",
    "extract_manifest_tables",
    "get_settings",
    "normalize_selectors",
    "render_dbt_profile_yaml",
    "resolve_dbt_target_name",
    "resolve_dbt_runtime_config",
    "select_manifest_models",
    "write_dbt_profile",
    "write_dbt_scaffold",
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
