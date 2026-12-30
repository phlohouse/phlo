"""phlo ClickStack package for observability backend.

This package provides a ClickStack service plugin for phlo, bundling
ClickHouse for observability data storage and querying.

Exports:
    ClickStackServicePlugin: Service plugin for ClickStack.
    ClickStackCliPlugin: CLI plugin for ClickStack commands.
    ClickStackSurfaceAdapter: Regulated surface adapter for ClickStack CLI.
    get_clickstack_adapter: Get the ClickStack surface adapter singleton.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_clickstack.authorization import ClickStackSurfaceAdapter
    from phlo_clickstack.authorization import get_adapter as get_clickstack_adapter

_EXPORTS: dict[str, tuple[str, str]] = {
    "ClickStackSurfaceAdapter": ("phlo_clickstack.authorization", "ClickStackSurfaceAdapter"),
    "get_clickstack_adapter": ("phlo_clickstack.authorization", "get_adapter"),
}

__all__ = [
    "ClickStackSurfaceAdapter",
    "get_clickstack_adapter",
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
