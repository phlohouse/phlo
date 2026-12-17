"""WAP backend identity hashes are pinned: re-keying must never change them.

A launch context stores ``backend_id``; if the hash for an unchanged backend
changed, every in-flight WAP branch would be refused as configuration drift.
The golden values below were produced before identity was keyed by provider
capability, and must keep matching.
"""

from types import SimpleNamespace

import phlo_iceberg.resource as iceberg_resource
import phlo_polaris.settings as polaris_settings
import pytest
from phlo.capabilities.resolver import ResolutionResult
from phlo.capabilities.support import CapabilitySupport
from phlo_iceberg.resource import IcebergResource
from phlo_nessie.resource import NessieResource
from phlo_polaris.promotion import PolarisSnapshotPromotionCatalog
from phlo_trino.resource import TrinoResource

from phlo.orchestrators.wap import context as wap_context

NESSIE_FULL = "22b2a0dc6978954cd6d81b161b7a9af2ba3d9707bebfdb228cbe05b01264de56"
NESSIE_NO_WRITERS = "68aca78a1ec0dcce5f84e527b3df506facb79b8a12c37c813cf069419e730ddd"
NESSIE_TABLE_STORE_ONLY = "2ca77aed4c97f76f3b9b5b58e87d8fe12adfa7bf148921a81873d9ae455554b7"
NESSIE_QUERY_ENGINE_ONLY = "dddd83cd9d8edfc88d4f70536f4b05b1863f3a6fe896c755ec7b8a936a8b5da9"
POLARIS = "be925904a4564ae64c6fc0bcefe19fecc08bb070a79d2bf4edb2e472d202299d"


@pytest.fixture
def writers(monkeypatch):
    monkeypatch.setattr(
        iceberg_resource,
        "get_settings",
        lambda: SimpleNamespace(
            iceberg_default_ref="main",
            get_pyiceberg_catalog_config=lambda ref="main": {
                "type": "rest",
                "uri": "http://nessie:19120/iceberg/main",
                "warehouse": "warehouse",
                "s3.endpoint": "http://minio:9000",
                "s3.region": "us-east-1",
                "s3.access-key-id": "never-hashed",
            },
        ),
    )
    monkeypatch.setenv("S3_ENDPOINT", "http://minio:9000")
    installed = {
        "table_store": SimpleNamespace(name="iceberg", provider=IcebergResource()),
        "query_engine": SimpleNamespace(
            name="trino", provider=TrinoResource(host="trino", port=8080, catalog="iceberg")
        ),
    }

    def use(*roles):
        monkeypatch.setattr(
            wap_context,
            "resolve_capability",
            lambda kind: installed[kind] if kind in roles else None,
        )

    return use


def identity(name, provider):
    return wap_context._backend_identity(
        ResolutionResult("catalog", name, provider, {}, CapabilitySupport())
    )


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        (("table_store", "query_engine"), NESSIE_FULL),
        ((), NESSIE_NO_WRITERS),
        (("table_store",), NESSIE_TABLE_STORE_ONLY),
        (("query_engine",), NESSIE_QUERY_ENGINE_ONLY),
    ],
)
def test_nessie_identity_hash_is_stable(writers, roles, expected):
    writers(*roles)
    assert identity("nessie", NessieResource("http://nessie:19120")) == expected


def test_polaris_identity_hash_is_stable(monkeypatch):
    class Settings:
        polaris_catalog = "lakehouse"

        def polaris_rest_catalog_uri(self):
            return "http://polaris:8181/api/catalog"

    monkeypatch.setattr(polaris_settings, "get_settings", lambda: Settings())
    assert identity("polaris", PolarisSnapshotPromotionCatalog()) == POLARIS


def test_nessie_credentials_do_not_change_identity(writers):
    writers("table_store", "query_engine")
    assert identity("nessie", NessieResource("http://user:secret@nessie:19120")) == NESSIE_FULL


def test_unknown_catalog_fails_closed():
    with pytest.raises(ValueError, match="cannot prove"):
        identity("other", object())
