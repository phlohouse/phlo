"""Traefik reverse proxy service package for phlo.

This package provides a Traefik-based reverse proxy service plugin for the phlo
platform, enabling local routing with named service URLs.

Example:
    >>> from phlo_traefik import TraefikServicePlugin
    >>> plugin = TraefikServicePlugin()
    >>> metadata = plugin.metadata

    Exposes TraefikServicePlugin for the reverse proxy service.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_traefik.plugin import TraefikServicePlugin

_EXPORTS: dict[str, tuple[str, str]] = {
    "TraefikServicePlugin": ("phlo_traefik.plugin", "TraefikServicePlugin"),
}

__all__ = [
    "TraefikServicePlugin",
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
