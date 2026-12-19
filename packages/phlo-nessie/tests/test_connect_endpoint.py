"""Nessie's Iceberg REST catalogues as phlo connect endpoints."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext

from phlo_nessie.connect import NessieConnectEndpoint, NessieReaderConnectEndpoint

SERVICES = {"nessie": {"ports": ["127.0.0.1:${NESSIE_PORT:-10003}:19120"]}}
WITH_READER = {
    **SERVICES,
    "nessie-reader": {"ports": ["127.0.0.1:${NESSIE_READER_PORT:-10013}:19120"]},
}


def _describe(env: dict | None = None, services: dict = SERVICES):
    context = ConnectContext(project_root=Path("/p"), env=env or {}, services=services)
    return NessieConnectEndpoint().describe(context)


def test_the_catalogue_url_and_warehouse() -> None:
    services = {
        "nessie": {
            **SERVICES["nessie"],
            "environment": {
                "nessie.catalog.warehouses.warehouse.location": (
                    "${ICEBERG_WAREHOUSE_PATH:-s3://acme-lake/phlo/warehouse}"
                )
            },
        }
    }
    # The location comes from the generated stack, so it follows the object store.
    default = _describe(services=services)
    assert default is not None
    assert default.properties["location"] == "s3://acme-lake/phlo/warehouse"
    # Without one in the stack, the catalogue names no location rather than guess.
    assert "location" not in (_describe() or default).properties
    endpoint = _describe({"ICEBERG_WAREHOUSE_PATH": "s3://data/wh"}, services)
    assert endpoint is not None
    assert endpoint.protocol == "iceberg_rest"
    assert endpoint.url == "http://localhost:10003/iceberg/"
    assert endpoint.properties == {
        "warehouse": "warehouse",
        "location": "s3://data/wh",
        "storage_address": "internal",
    }
    assert endpoint.credential.sign_in == "none"
    assert "no sign-in" in endpoint.warnings[0]
    assert any("phlo connect --catalog on" in hint for hint in endpoint.hints)


def test_with_oidc_tools_need_a_token() -> None:
    endpoint = _describe({"NESSIE_OIDC_ENABLED": "true", "NESSIE_AUTHZ_ENABLED": "true"})
    assert endpoint is not None
    assert (endpoint.credential.sign_in, endpoint.credential.access) == ("token", "read")
    assert endpoint.warnings == ()


def test_no_endpoint_without_nessie() -> None:
    assert _describe(services={}) is None


def _reader(
    env: dict | None = None,
    services: dict = WITH_READER,
    host: str | None = None,
    object_store: dict | None = None,
):
    config: dict = {"connect": {"host": host}} if host else {}
    if object_store:
        config["object_store"] = object_store
    context = ConnectContext(
        project_root=Path("/p"), config=config, env=env or {}, services=services
    )
    return NessieReaderConnectEndpoint().describe(context)


def test_the_read_only_catalogue_gives_a_reachable_storage_address() -> None:
    endpoint = _reader()
    assert endpoint is not None
    assert endpoint.url == "http://localhost:10013/iceberg/"
    assert (endpoint.credential.sign_in, endpoint.credential.access) == ("none", "read")
    assert endpoint.properties["storage_address"] == "published"
    assert "object store's own keys" in endpoint.warnings[0]
    main = _describe(services=WITH_READER)
    assert main is not None
    assert not any("--catalog on" in hint for hint in main.hints)


def test_the_read_only_catalogue_warns_when_tools_reach_another_host() -> None:
    endpoint = _reader(host="lake.example.com")
    assert endpoint is not None
    assert any("NESSIE_READER_S3_ENDPOINT" in warning for warning in endpoint.warnings)
    endpoint = _reader(
        {"NESSIE_READER_S3_ENDPOINT": "https://lake.example.com:10001/"}, host="lake.example.com"
    )
    assert endpoint is not None
    assert len(endpoint.warnings) == 1


def test_no_read_only_catalogue_until_it_is_turned_on() -> None:
    assert _reader(services=SERVICES) is None


def test_a_bucket_outside_the_stack_needs_no_published_address() -> None:
    # Cloud Storage and Azure are reached at their own endpoints from anywhere.
    endpoint = _reader(
        {"NESSIE_READER_S3_ENDPOINT": "https://storage.googleapis.com/"},
        host="lake.example.com",
        object_store={"provider": "gcs", "location": "gs://acme-lake/phlo"},
    )
    assert endpoint is not None
    assert len(endpoint.warnings) == 1


def test_a_store_inside_the_stack_at_an_in_stack_address_still_warns() -> None:
    # minio:9000 resolves only inside the stack, so tools on another host can't reach it.
    endpoint = _reader({"NESSIE_READER_S3_ENDPOINT": "http://minio:9000/"}, host="lake.example.com")
    assert endpoint is not None
    assert any("NESSIE_READER_S3_ENDPOINT" in warning for warning in endpoint.warnings)
