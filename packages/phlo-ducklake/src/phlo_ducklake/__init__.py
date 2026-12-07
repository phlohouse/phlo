"""DuckLake table store and catalogue for Phlo: tables as Parquet on local disk."""

from phlo_ducklake.catalog import DuckLakeCatalog
from phlo_ducklake.plugin import DuckLakeResourceProvider
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings, get_settings

__all__ = [
    "DuckLakeCatalog",
    "DuckLakeResource",
    "DuckLakeResourceProvider",
    "DuckLakeSettings",
    "get_settings",
]
