"""Observatory UI package.

The Observatory is phlo's web-based UI for data observability, lineage visualization,
and system monitoring. This package provides the core infrastructure for the
Observatory web interface, including extension discovery, settings management,
and service orchestration.

Key Components:
    - ObservatoryExtensionPlugin: Base class for extending Observatory UI
    - ObservatorySettings: Configuration for the Observatory service
    - SettingsStore: Neutral storage contract for UI settings and preferences
    - ObservatoryServicePlugin: Service plugin for container orchestration

Example:
    >>> from phlo_observatory import ObservatorySettings, get_settings
    >>> settings = get_settings()
    >>> print(settings.observatory_settings_db_url)

See Also:
    - phlo.plugins.observatory: Extension API definitions
    - phlo.plugins.observatory_settings: Settings storage backend

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo.plugins.observatory import (
        ObservatoryExtensionCompatibility,
        ObservatoryExtensionManifest,
        ObservatoryExtensionNavItem,
        ObservatoryExtensionPlugin,
        ObservatoryExtensionRoute,
        ObservatoryExtensionSettings,
        ObservatoryExtensionSettingsPanel,
        ObservatoryExtensionSlot,
        ObservatoryExtensionUI,
        discover_observatory_extensions,
        get_observatory_extension,
    )
    from phlo.plugins.observatory_settings import (
        SettingsRecord,
        SettingsScope,
        SettingsStore,
        get_settings_service,
    )

    from phlo_observatory.plugin import ObservatoryServicePlugin
    from phlo_observatory.settings import ObservatorySettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "ObservatoryExtensionCompatibility": (
        "phlo.plugins.observatory",
        "ObservatoryExtensionCompatibility",
    ),
    "ObservatoryExtensionManifest": ("phlo.plugins.observatory", "ObservatoryExtensionManifest"),
    "ObservatoryExtensionNavItem": ("phlo.plugins.observatory", "ObservatoryExtensionNavItem"),
    "ObservatoryExtensionPlugin": ("phlo.plugins.observatory", "ObservatoryExtensionPlugin"),
    "ObservatoryExtensionRoute": ("phlo.plugins.observatory", "ObservatoryExtensionRoute"),
    "ObservatoryExtensionSettings": ("phlo.plugins.observatory", "ObservatoryExtensionSettings"),
    "ObservatoryExtensionSettingsPanel": (
        "phlo.plugins.observatory",
        "ObservatoryExtensionSettingsPanel",
    ),
    "ObservatoryExtensionSlot": ("phlo.plugins.observatory", "ObservatoryExtensionSlot"),
    "ObservatoryExtensionUI": ("phlo.plugins.observatory", "ObservatoryExtensionUI"),
    "ObservatoryServicePlugin": ("phlo_observatory.plugin", "ObservatoryServicePlugin"),
    "ObservatorySettings": ("phlo_observatory.settings", "ObservatorySettings"),
    "SettingsRecord": ("phlo.plugins.observatory_settings", "SettingsRecord"),
    "SettingsScope": ("phlo.plugins.observatory_settings", "SettingsScope"),
    "SettingsStore": ("phlo.plugins.observatory_settings", "SettingsStore"),
    "discover_observatory_extensions": (
        "phlo.plugins.observatory",
        "discover_observatory_extensions",
    ),
    "get_observatory_extension": ("phlo.plugins.observatory", "get_observatory_extension"),
    "get_settings": ("phlo_observatory.settings", "get_settings"),
    "get_settings_service": ("phlo.plugins.observatory_settings", "get_settings_service"),
}

__version__ = version("phlo-observatory")

__all__ = [
    "ObservatoryExtensionCompatibility",
    "ObservatoryExtensionManifest",
    "ObservatoryExtensionNavItem",
    "ObservatoryExtensionPlugin",
    "ObservatoryExtensionRoute",
    "ObservatoryExtensionSettings",
    "ObservatoryExtensionSettingsPanel",
    "ObservatoryExtensionSlot",
    "ObservatoryExtensionUI",
    "ObservatoryServicePlugin",
    "ObservatorySettings",
    "SettingsRecord",
    "SettingsScope",
    "SettingsStore",
    "discover_observatory_extensions",
    "get_observatory_extension",
    "get_settings",
    "get_settings_service",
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
