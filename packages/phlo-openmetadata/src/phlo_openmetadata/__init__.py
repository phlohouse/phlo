"""phlo OpenMetadata integration package.

This package provides the OpenMetadata catalogue integration for phlo,
enabling metadata synchronization, lineage tracking, and quality
check publishing to an OpenMetadata data catalogue.

Key components:
    - OpenMetadataClient: REST API client for OpenMetadata
    - OpenMetadataSettings: Configuration management
    - DbtManifestParser: Syncs dbt documentation to OM

Example:
    >>> from phlo_openmetadata import OpenMetadataClient, get_settings
    >>> settings = get_settings()
    >>> client = OpenMetadataClient(
    ...     base_url=settings.openmetadata_uri(),
    ...     username=settings.openmetadata_username,
    ...     password=settings.admin_password(),
    ... )
    >>> client.health_check()
    True

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_openmetadata.dbt_sync import DbtManifestParser
    from phlo_openmetadata.openmetadata import (
        OpenMetadataClient,
        OpenMetadataColumn,
        OpenMetadataTable,
    )
    from phlo_openmetadata.settings import OpenMetadataSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "DbtManifestParser": ("phlo_openmetadata.dbt_sync", "DbtManifestParser"),
    "OpenMetadataClient": ("phlo_openmetadata.openmetadata", "OpenMetadataClient"),
    "OpenMetadataColumn": ("phlo_openmetadata.openmetadata", "OpenMetadataColumn"),
    "OpenMetadataTable": ("phlo_openmetadata.openmetadata", "OpenMetadataTable"),
    "OpenMetadataSettings": ("phlo_openmetadata.settings", "OpenMetadataSettings"),
    "get_settings": ("phlo_openmetadata.settings", "get_settings"),
}

__all__ = [
    "DbtManifestParser",
    "OpenMetadataSettings",
    "OpenMetadataClient",
    "OpenMetadataColumn",
    "OpenMetadataTable",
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
