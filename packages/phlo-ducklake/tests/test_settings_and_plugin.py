"""DuckLake settings and capability registration."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from phlo.exceptions import PhloConfigError
from phlo_ducklake.catalog import DuckLakeCatalog
from phlo_ducklake.plugin import DuckLakeResourceProvider
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.schema import pandera_to_arrow
from phlo_ducklake.settings import DuckLakeSettings


def _settings(tmp_path: Path, **values: str) -> DuckLakeSettings:
    settings = DuckLakeSettings(_project_root=tmp_path, **values)
    settings._lake_root = tmp_path
    return settings


def test_defaults_keep_the_lake_in_the_project(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.catalog() == ("sqlite", str(tmp_path / ".phlo/ducklake/catalog.sqlite"))
    assert settings.data_path() == f"{tmp_path}/.phlo/ducklake/data/"
    assert settings.extensions() == ("ducklake", "sqlite")


def test_catalog_backends(tmp_path: Path) -> None:
    shared = _settings(tmp_path, ducklake_catalog="postgres:host=db dbname=lake")
    assert shared.attach_path() == "ducklake:postgres:host=db dbname=lake"
    assert shared.extensions() == ("ducklake", "postgres")
    relative = _settings(tmp_path, ducklake_catalog="duckdb:lake/meta.duckdb")
    assert relative.catalog() == ("duckdb", str(tmp_path / "lake/meta.duckdb"))
    with pytest.raises(PhloConfigError):
        _settings(tmp_path, ducklake_catalog="oracle:x").catalog()


def test_provider_registers_table_store_catalog_and_scanner() -> None:
    provider = DuckLakeResourceProvider()
    assert [spec.name for spec in provider.get_table_stores()] == ["ducklake"]
    assert isinstance(provider.get_table_stores()[0].provider, DuckLakeResource)
    catalog = provider.get_catalogs()[0]
    assert catalog.name == "ducklake"
    assert catalog.support.supports_refs is False and catalog.support.supports_promote is False
    assert provider.get_table_stores()[0].support.supports_row_delete is True


def test_catalog_scanner_lists_tables(store: DuckLakeResource) -> None:
    store.ensure_table(table_name="raw.events", schema=pa.schema([pa.field("id", pa.int64())]))
    catalog = DuckLakeCatalog(store)
    assert catalog.list_tables() == {"raw": ["events"]}
    scanned = catalog.scan_all_tables()
    assert scanned["raw"][0]["schema"]["fields"] == [
        {"name": "id", "type": "int64", "required": False}
    ]
    assert catalog.current_snapshot() is not None


def test_pandera_schema_adds_metadata_columns() -> None:
    import pandera.pandas as pa_

    class Events(pa_.DataFrameModel):
        id: int
        name: str | None = pa_.Field(nullable=True)

    schema = pandera_to_arrow(Events)
    assert schema.field("id").type == pa.int64()
    assert schema.field("name").nullable is True
    assert "_phlo_row_id" in schema.names and "_dlt_id" in schema.names
