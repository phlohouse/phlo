"""phlo Iceberg package for Apache Iceberg table format support.

This package provides integration with Apache Iceberg for data lake table
management, including catalogue operations, table CRUD, schema conversion,
and migration capabilities.

Modules:
    catalog: Iceberg REST catalog management using Nessie.
    tables: Table operations (append, merge, overwrite, snapshots, cleanup).
    resource: IcebergResource dataclass for asset/resource access.
    schema_conversion: Pandera-to-Iceberg schema conversion utilities.
    schema_migrator: Iceberg-backed SchemaMigrator implementation.
    settings: Configuration and settings management.
    plugin: phlo plugin registration for resource providers.

Example:
    Basic usage of the iceberg package::

        from phlo_iceberg import IcebergResource, get_catalog

        # Get catalogue connection
        catalog = get_catalog(ref="main")

        # Use resource for table operations
        iceberg = IcebergResource(ref="main")
        result = iceberg.append_parquet(
            table_name="raw.events",
            data_path="/path/to/data.parquet"
        )

See Also:
    Apache Iceberg: https://iceberg.apache.org/
    PyIceberg: https://py.iceberg.apache.org/

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_iceberg.catalog import get_catalog
    from phlo_iceberg.helpers import (
        identity_partition,
        maintenance_recommendations,
        partition_spec,
        recommend_table_maintenance,
        table_exists,
        temporal_partition,
    )
    from phlo_iceberg.plugin import IcebergResourceProvider
    from phlo_iceberg.resource import IcebergResource
    from phlo_iceberg.schema_conversion import SchemaConversionError, pandera_to_iceberg
    from phlo_iceberg.schema_migrator import IcebergSchemaMigrator
    from phlo_iceberg.settings import IcebergSettings, get_settings
    from phlo_iceberg.tables import (
        append_to_table,
        ensure_table,
        expire_snapshots,
        get_table_schema,
        get_table_stats,
        merge_to_table,
        remove_orphan_files,
    )

_EXPORTS: dict[str, tuple[str, str]] = {
    "get_catalog": ("phlo_iceberg.catalog", "get_catalog"),
    "identity_partition": ("phlo_iceberg.helpers", "identity_partition"),
    "maintenance_recommendations": ("phlo_iceberg.helpers", "maintenance_recommendations"),
    "partition_spec": ("phlo_iceberg.helpers", "partition_spec"),
    "recommend_table_maintenance": ("phlo_iceberg.helpers", "recommend_table_maintenance"),
    "table_exists": ("phlo_iceberg.helpers", "table_exists"),
    "temporal_partition": ("phlo_iceberg.helpers", "temporal_partition"),
    "IcebergResourceProvider": ("phlo_iceberg.plugin", "IcebergResourceProvider"),
    "IcebergResource": ("phlo_iceberg.resource", "IcebergResource"),
    "SchemaConversionError": ("phlo_iceberg.schema_conversion", "SchemaConversionError"),
    "pandera_to_iceberg": ("phlo_iceberg.schema_conversion", "pandera_to_iceberg"),
    "IcebergSchemaMigrator": ("phlo_iceberg.schema_migrator", "IcebergSchemaMigrator"),
    "IcebergSettings": ("phlo_iceberg.settings", "IcebergSettings"),
    "get_settings": ("phlo_iceberg.settings", "get_settings"),
    "append_to_table": ("phlo_iceberg.tables", "append_to_table"),
    "ensure_table": ("phlo_iceberg.tables", "ensure_table"),
    "expire_snapshots": ("phlo_iceberg.tables", "expire_snapshots"),
    "get_table_schema": ("phlo_iceberg.tables", "get_table_schema"),
    "get_table_stats": ("phlo_iceberg.tables", "get_table_stats"),
    "merge_to_table": ("phlo_iceberg.tables", "merge_to_table"),
    "remove_orphan_files": ("phlo_iceberg.tables", "remove_orphan_files"),
}

__all__ = [
    "append_to_table",
    "ensure_table",
    "expire_snapshots",
    "get_catalog",
    "get_table_schema",
    "get_table_stats",
    "identity_partition",
    "IcebergResource",
    "IcebergResourceProvider",
    "IcebergSchemaMigrator",
    "IcebergSettings",
    "maintenance_recommendations",
    "partition_spec",
    "recommend_table_maintenance",
    "SchemaConversionError",
    "get_settings",
    "merge_to_table",
    "pandera_to_iceberg",
    "remove_orphan_files",
    "table_exists",
    "temporal_partition",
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
