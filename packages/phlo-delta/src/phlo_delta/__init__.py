"""phlo Delta Lake package for Delta Lake table format support.

Provides Delta Lake table storage for phlo: table management, schema
conversion, schema migration, and resource provider integration. ``__all__``
lists the public API exports.

Example:
    from phlo_delta import DeltaResource, get_settings

    settings = get_settings()
    resource = DeltaResource()
    table = resource.get_table("raw.events")
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_delta.helpers import (
        identity_partition,
        load_table_schema,
        maintenance_recommendations,
        recommend_table_maintenance,
        table_exists,
    )
    from phlo_delta.plugin import DeltaResourceProvider
    from phlo_delta.resource import DeltaResource
    from phlo_delta.schema_conversion import SchemaConversionError, pandera_to_delta
    from phlo_delta.schema_migrator import DeltaSchemaMigrator
    from phlo_delta.settings import DeltaSettings, get_settings
    from phlo_delta.tables import (
        append_to_table,
        delete_rows_from_table,
        ensure_table,
        expire_snapshots,
        get_table_stats,
        list_table_versions,
        merge_to_table,
        overwrite_table,
        remove_orphan_files,
        rollback_table_to_version,
    )

_EXPORTS = {
    "DeltaResource": "phlo_delta.resource",
    "DeltaResourceProvider": "phlo_delta.plugin",
    "DeltaSchemaMigrator": "phlo_delta.schema_migrator",
    "DeltaSettings": "phlo_delta.settings",
    "SchemaConversionError": "phlo_delta.schema_conversion",
    "append_to_table": "phlo_delta.tables",
    "delete_rows_from_table": "phlo_delta.tables",
    "ensure_table": "phlo_delta.tables",
    "expire_snapshots": "phlo_delta.tables",
    "get_settings": "phlo_delta.settings",
    "get_table_stats": "phlo_delta.tables",
    "identity_partition": "phlo_delta.helpers",
    "list_table_versions": "phlo_delta.tables",
    "load_table_schema": "phlo_delta.helpers",
    "maintenance_recommendations": "phlo_delta.helpers",
    "merge_to_table": "phlo_delta.tables",
    "overwrite_table": "phlo_delta.tables",
    "pandera_to_delta": "phlo_delta.schema_conversion",
    "recommend_table_maintenance": "phlo_delta.helpers",
    "remove_orphan_files": "phlo_delta.tables",
    "rollback_table_to_version": "phlo_delta.tables",
    "table_exists": "phlo_delta.helpers",
}

__all__ = [
    "DeltaResource",
    "DeltaResourceProvider",
    "DeltaSchemaMigrator",
    "DeltaSettings",
    "SchemaConversionError",
    "append_to_table",
    "delete_rows_from_table",
    "ensure_table",
    "expire_snapshots",
    "get_settings",
    "get_table_stats",
    "identity_partition",
    "list_table_versions",
    "load_table_schema",
    "maintenance_recommendations",
    "merge_to_table",
    "overwrite_table",
    "pandera_to_delta",
    "recommend_table_maintenance",
    "remove_orphan_files",
    "rollback_table_to_version",
    "table_exists",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
