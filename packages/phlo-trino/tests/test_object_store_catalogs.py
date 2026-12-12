"""Trino's catalogs reach the project's object store over its own protocol."""

from __future__ import annotations

import pytest

from phlo_trino.object_store_catalogs import (
    filesystem_properties,
    generate_catalog_files,
    with_filesystem,
)
from phlo_trino.plugin import TrinoServicePlugin

GCS = {"object_store": {"provider": "gcs", "location": "gs://acme-lake/phlo"}}


def test_an_s3_store_keeps_the_bundled_catalogs() -> None:
    assert generate_catalog_files({}) == {}
    assert generate_catalog_files({"object_store": {"location": "s3://lake"}}) == {}


def test_a_google_cloud_storage_store_swaps_the_s3_settings() -> None:
    files = generate_catalog_files(GCS)
    assert set(files) == {
        "trino/catalog/iceberg.properties",
        "trino/catalog/iceberg_dev.properties",
        "trino/catalog/delta.properties",
    }
    iceberg = files["trino/catalog/iceberg.properties"]
    assert "s3." not in iceberg and "fs.native-s3" not in iceberg
    assert "fs.gcs.enabled=true" in iceberg
    assert "gcs.endpoint=${ENV:GCS_ENDPOINT}" in iceberg
    assert "iceberg.rest-catalog.uri=http://nessie:19120/iceberg" in iceberg
    assert (
        "hive.metastore.catalog.dir=${ENV:DELTA_WAREHOUSE_PATH}"
        in (files["trino/catalog/delta.properties"])
    )


def test_with_tls_the_https_catalogs_are_the_base() -> None:
    files = generate_catalog_files({**GCS, "tls": {"enabled": True}})
    assert "uri=https://nessie:19120/iceberg" in files["trino/catalog/iceberg.properties"]


def test_the_trino_service_renders_the_catalogs() -> None:
    files = TrinoServicePlugin().generate_service_files(GCS)
    assert "fs.gcs.enabled=true" in files["trino/catalog/iceberg.properties"]


def test_a_catalog_created_at_run_time_names_the_endpoint() -> None:
    assert filesystem_properties("gs", endpoint="http://fakegcs:4443")["gcs.endpoint"] == (
        "http://fakegcs:4443"
    )
    assert filesystem_properties("s3") == {}


def test_a_protocol_trino_cannot_read_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot read a az:// object store"):
        with_filesystem("connector.name=iceberg\n", "az")
