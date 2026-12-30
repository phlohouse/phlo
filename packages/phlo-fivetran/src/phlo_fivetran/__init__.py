"""Fivetran connections as phlo ingestion assets.

``@phlo.ingest.fivetran`` declares a connection set up in Fivetran as the
asset ``fivetran_<name>``: phlo starts its syncs (or records the ones Fivetran
schedules), waits for them to finish, fails closed on anything it does not
recognise, and records the landed tables as lineage. ``phlo fivetran`` lists
connections and their tables. Credentials are project secrets.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_fivetran.decorator import fivetran

_EXPORTS: dict[str, tuple[str, str]] = {
    "fivetran": ("phlo_fivetran.decorator", "fivetran"),
}

__version__ = version("phlo-fivetran")

__all__ = [
    "fivetran",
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
