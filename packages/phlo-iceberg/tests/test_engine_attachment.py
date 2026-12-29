"""DuckDB attaches the Iceberg REST catalogue read only, from PyIceberg's own configuration."""

from __future__ import annotations

import pytest

from phlo_iceberg import resource
from phlo_iceberg.engine_attachment import duckdb_attachment
from phlo_iceberg.resource import IcebergResource
from phlo_iceberg.settings import IcebergSettings


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> IcebergSettings:
    # Endpoints with explicit hosts that resolve, so no service lookup applies.
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", lambda host: "127.0.0.1")
    return IcebergSettings(
        iceberg_catalog_uri="http://catalog.example:19120/iceberg",
        iceberg_s3_endpoint="https://objects.example:9443",
        iceberg_s3_access_key="reader",
        iceberg_s3_secret_key="generated",
        iceberg_s3_region="eu-west-2",
    )


def test_attachment_reads_the_rest_catalog_on_the_ref(settings: IcebergSettings) -> None:
    attachment = duckdb_attachment(settings, ref="dev")
    assert attachment.alias == "iceberg"
    assert attachment.path == "warehouse"
    assert attachment.options["type"] == "iceberg"
    assert attachment.options["endpoint"] == "http://catalog.example:19120/iceberg"
    assert attachment.locations == ("http://catalog.example:19120/iceberg/", "s3://lake/warehouse/")
    assert attachment.schema == "raw"
    assert attachment.options["read_only"] is True
    assert attachment.extensions == ("httpfs", "avro", "iceberg")
    (secret,) = attachment.secrets
    assert secret.kind == "s3"
    assert secret.options == {
        "key_id": "reader",
        "secret": "generated",
        "region": "eu-west-2",
        "endpoint": "objects.example:9443",
        "use_ssl": True,
        "url_style": "path",
    }


def test_store_serves_duckdb_reads_only(
    settings: IcebergSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resource, "get_settings", lambda: settings)
    store = IcebergResource(ref="main")
    attachment = store.engine_attachment("duckdb", read_only=True)
    assert attachment is not None
    assert attachment.options["endpoint"] == "http://catalog.example:19120/iceberg"
    assert store.engine_attachment("duckdb", read_only=False) is None
    assert store.engine_attachment("other", read_only=True) is None


def test_a_catalogue_elsewhere_is_in_no_backup(settings: IcebergSettings, monkeypatch) -> None:
    monkeypatch.setattr(resource, "get_settings", lambda: settings)
    assert IcebergResource(ref="main").outside_backup() == "the catalogue at catalog.example:19120"
    settings.iceberg_catalog_uri = "http://localhost:19120/iceberg"
    assert IcebergResource(ref="main").outside_backup() is None
