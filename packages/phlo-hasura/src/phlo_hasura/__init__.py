"""Hasura GraphQL API automation and management.

This module provides tools for managing Hasura metadata:
- Table tracking and relationships
- Permission configuration and sync
- Metadata export/import
- Schema management

Example:
    >>> from phlo_hasura import HasuraClient
    >>> client = HasuraClient()
    >>> client.track_table("api", "orders")

Classes:
    HasuraClient: Client for Hasura Metadata API operations.
    HasuraPermissionManager: Manages permissions from YAML/JSON config files.
    HasuraTableTracker: Automatically discovers and tracks PostgreSQL tables.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_hasura.client import HasuraClient
    from phlo_hasura.permissions import HasuraPermissionManager
    from phlo_hasura.track import HasuraTableTracker

_EXPORTS: dict[str, tuple[str, str]] = {
    "HasuraClient": ("phlo_hasura.client", "HasuraClient"),
    "HasuraPermissionManager": ("phlo_hasura.permissions", "HasuraPermissionManager"),
    "HasuraTableTracker": ("phlo_hasura.track", "HasuraTableTracker"),
}

__all__ = [
    "HasuraClient",
    "HasuraPermissionManager",
    "HasuraTableTracker",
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
