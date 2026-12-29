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

from phlo_openmetadata.dbt_sync import DbtManifestParser
from phlo_openmetadata.openmetadata import (
    OpenMetadataClient,
    OpenMetadataColumn,
    OpenMetadataTable,
)
from phlo_openmetadata.settings import OpenMetadataSettings, get_settings

__all__ = [
    "DbtManifestParser",
    "OpenMetadataSettings",
    "OpenMetadataClient",
    "OpenMetadataColumn",
    "OpenMetadataTable",
    "get_settings",
]
