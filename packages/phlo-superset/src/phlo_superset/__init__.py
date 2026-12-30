"""Apache Superset integration for phlo.

This package provides integration with Apache Superset for business intelligence
and data visualization within the phlo data platform.

Example:
    >>> from phlo_superset import SupersetSettings, get_settings
    >>> settings = get_settings()
    >>> print(settings.superset_port)
    10007

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_superset.settings import SupersetSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "SupersetSettings": ("phlo_superset.settings", "SupersetSettings"),
    "get_settings": ("phlo_superset.settings", "get_settings"),
}

__all__ = [
    "SupersetSettings",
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
