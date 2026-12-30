"""phlo Polaris catalogue package.

Provides the Apache Polaris Iceberg REST catalogue service, snapshot-based WAP
promotion, Trino catalogue properties, PyIceberg configuration, the bootstrap
hook, and the Nessie migration command.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_polaris.plugin import PolarisServicePlugin

_EXPORTS: dict[str, tuple[str, str]] = {
    "PolarisServicePlugin": ("phlo_polaris.plugin", "PolarisServicePlugin"),
}

__version__ = version("phlo-polaris")

__all__ = [
    "PolarisServicePlugin",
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
