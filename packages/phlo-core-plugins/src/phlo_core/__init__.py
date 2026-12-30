"""Core plugins for phlo: quality checks (null, uniqueness, freshness, schema)
and the generic REST API source connector, bundled and automatically available
with phlo.

Example:
    To use these plugins in your phlo project::

        from phlo_core import NullCheckPlugin, RestAPIPlugin

        null_check = NullCheckPlugin()
        rest_source = RestAPIPlugin()

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_core.quality.freshness_check import FreshnessCheckPlugin
    from phlo_core.quality.null_check import NullCheckPlugin
    from phlo_core.quality.schema_check import SchemaCheckPlugin
    from phlo_core.quality.uniqueness_check import UniquenessCheckPlugin
    from phlo_core.sources.rest_api import RestAPIPlugin

_EXPORTS: dict[str, tuple[str, str]] = {
    "FreshnessCheckPlugin": ("phlo_core.quality.freshness_check", "FreshnessCheckPlugin"),
    "NullCheckPlugin": ("phlo_core.quality.null_check", "NullCheckPlugin"),
    "SchemaCheckPlugin": ("phlo_core.quality.schema_check", "SchemaCheckPlugin"),
    "UniquenessCheckPlugin": ("phlo_core.quality.uniqueness_check", "UniquenessCheckPlugin"),
    "RestAPIPlugin": ("phlo_core.sources.rest_api", "RestAPIPlugin"),
}

__version__ = version("phlo-core-plugins")

__all__ = [
    "NullCheckPlugin",
    "UniquenessCheckPlugin",
    "FreshnessCheckPlugin",
    "SchemaCheckPlugin",
    "RestAPIPlugin",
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
