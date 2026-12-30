"""Nessie service plugin package.

This package provides integration with Apache Nessie, a Git-like catalogue for
Iceberg tables. It includes service management, resource providers, branch
management, and CLI commands for the Nessie catalogue backend.

Example:
    >>> from phlo_nessie import NessieServicePlugin, NessieResource
    >>> plugin = NessieServicePlugin()
    >>> resource = NessieResource()

    Exposes NessieServicePlugin, NessieResourceProvider, NessieResource,
    BranchManagerResource, and NessieSettings.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_nessie.plugin import NessieServicePlugin
    from phlo_nessie.resource import BranchManagerResource, NessieResource
    from phlo_nessie.resource_provider import NessieResourceProvider
    from phlo_nessie.settings import NessieSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "NessieServicePlugin": ("phlo_nessie.plugin", "NessieServicePlugin"),
    "BranchManagerResource": ("phlo_nessie.resource", "BranchManagerResource"),
    "NessieResource": ("phlo_nessie.resource", "NessieResource"),
    "NessieResourceProvider": ("phlo_nessie.resource_provider", "NessieResourceProvider"),
    "NessieSettings": ("phlo_nessie.settings", "NessieSettings"),
    "get_settings": ("phlo_nessie.settings", "get_settings"),
}

__version__ = version("phlo-nessie")

__all__ = [
    "NessieServicePlugin",
    "NessieResourceProvider",
    "NessieResource",
    "BranchManagerResource",
    "NessieSettings",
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
