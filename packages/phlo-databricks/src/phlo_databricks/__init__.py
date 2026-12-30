"""Databricks as a warehouse phlo pipelines read from and write to.

Registers the ``databricks`` connection type, so a ``connections:`` entry in
``phlo.yaml`` with ``type: databricks`` works as a Sling source or target, a dlt
source (through SQLAlchemy) and an export destination.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_databricks.connection import DatabricksConnectionType

_EXPORTS: dict[str, tuple[str, str]] = {
    "DatabricksConnectionType": ("phlo_databricks.connection", "DatabricksConnectionType"),
}

__version__ = version("phlo-databricks")

__all__ = [
    "DatabricksConnectionType",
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
