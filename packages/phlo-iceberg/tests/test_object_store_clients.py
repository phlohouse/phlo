"""A warehouse outside S3 is reached through its object store provider's clients."""

from __future__ import annotations

from typing import Any

import pytest

from phlo_iceberg.engine_attachment import duckdb_attachment
from phlo_iceberg.settings import IcebergSettings


class _Clients:
    def pyiceberg_properties(self) -> dict[str, Any]:
        return {"py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO", "gcs.project-id": "p"}

    def delta_storage_options(self) -> dict[str, str]:
        return {}

    def filesystem_options(self) -> tuple[str, dict[str, Any]]:
        return "gcs", {"token": "anon", "endpoint_url": "http://fakegcs:4443"}


@pytest.fixture
def gcs_settings(monkeypatch: pytest.MonkeyPatch) -> IcebergSettings:
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", lambda _host: "127.0.0.1")
    monkeypatch.setattr("phlo.plugins.object_store.object_store_clients", lambda *_args: _Clients())
    return IcebergSettings(
        iceberg_catalog_uri="http://catalog.example:19120/iceberg",
        iceberg_warehouse_path="gs://lake/warehouse",
    )


def test_an_s3_warehouse_has_no_provider_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    def _unexpected(*_args: object) -> None:
        raise AssertionError("an S3 warehouse must not ask a provider")

    monkeypatch.setattr("phlo.plugins.object_store.object_store_clients", _unexpected)
    monkeypatch.setenv("ICEBERG_S3_ACCESS_KEY", "phlo")
    monkeypatch.setenv("ICEBERG_S3_SECRET_KEY", "generated")
    settings = IcebergSettings(iceberg_warehouse_path="s3://lake/warehouse")
    assert settings.object_store_clients() is None


def test_pyiceberg_takes_the_providers_properties(gcs_settings: IcebergSettings) -> None:
    config = gcs_settings.get_pyiceberg_catalog_config(ref="dev")
    assert config == {
        "type": "rest",
        "uri": "http://catalog.example:19120/iceberg/dev",
        "warehouse": "warehouse",
        "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO",
        "gcs.project-id": "p",
    }
    assert not any(key.startswith("s3.") for key in config)


def test_sling_has_no_iceberg_connection_outside_s3(gcs_settings: IcebergSettings) -> None:
    assert gcs_settings.to_sling_connection() == {}


def test_duckdb_reads_through_the_providers_filesystem(gcs_settings: IcebergSettings) -> None:
    attachment = duckdb_attachment(gcs_settings, ref="main")
    assert attachment.secrets == ()
    (filesystem,) = attachment.filesystems
    assert filesystem.protocol == "gcs"
    assert filesystem.options == {"token": "anon", "endpoint_url": "http://fakegcs:4443"}
    assert "gs://lake/warehouse/" in attachment.locations
