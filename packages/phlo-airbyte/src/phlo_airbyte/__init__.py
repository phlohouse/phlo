"""phlo Airbyte integration package.

Runs syncs of connections in an Airbyte the project runs itself (``abctl``,
Helm) or in Airbyte Cloud, through Airbyte's public API, inside phlo's
Dagster-owned lifecycle with job-state evidence.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_airbyte.assets import phlo_airbyte_connection

_EXPORTS: dict[str, tuple[str, str]] = {
    "phlo_airbyte_connection": ("phlo_airbyte.assets", "phlo_airbyte_connection"),
}

__version__ = version("phlo-airbyte")

__all__ = [
    "phlo_airbyte_connection",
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
