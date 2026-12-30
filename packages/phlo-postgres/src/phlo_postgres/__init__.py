"""phlo PostgreSQL metadata store package.

This package provides the PostgreSQL integration for phlo, including:
- Service plugin for managing PostgreSQL containers
- Resource management with connection pooling
- CLI commands for database operations
- Configuration settings management
- Publish targets for serving data

Example:
    >>> from phlo_postgres import PostgresResource, get_settings
    >>> settings = get_settings()
    >>> with PostgresResource() as db:
    ...     rows = db.query("SELECT * FROM users LIMIT 10")

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_postgres.checkpoints import PostgresIngestionCheckpointStore
    from phlo_postgres.plugin import PostgresServicePlugin
    from phlo_postgres.publish_target import PostgresPublishTarget
    from phlo_postgres.resource import PostgresResource
    from phlo_postgres.settings import PostgresSettings, get_settings
    from phlo_postgres.settings_store import PostgresSettingsStore

_EXPORTS: dict[str, tuple[str, str]] = {
    "PostgresIngestionCheckpointStore": (
        "phlo_postgres.checkpoints",
        "PostgresIngestionCheckpointStore",
    ),
    "PostgresServicePlugin": ("phlo_postgres.plugin", "PostgresServicePlugin"),
    "PostgresPublishTarget": ("phlo_postgres.publish_target", "PostgresPublishTarget"),
    "PostgresResource": ("phlo_postgres.resource", "PostgresResource"),
    "PostgresSettings": ("phlo_postgres.settings", "PostgresSettings"),
    "get_settings": ("phlo_postgres.settings", "get_settings"),
    "PostgresSettingsStore": ("phlo_postgres.settings_store", "PostgresSettingsStore"),
}

__version__ = version("phlo-postgres")

__all__ = [
    "PostgresIngestionCheckpointStore",
    "PostgresPublishTarget",
    "PostgresResource",
    "PostgresServicePlugin",
    "PostgresSettings",
    "PostgresSettingsStore",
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
