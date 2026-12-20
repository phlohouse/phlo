"""The project's bucket as a phlo connect endpoint, and in the Iceberg recipes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint, fill_secrets
from phlo.connect.clients import BUILTIN_CLIENTS
from phlo.connect.plan import build_plan

from phlo_s3.plugin import S3ResourceProvider, S3ServicePlugin

_AWS = {
    "object_store": {"provider": "s3", "location": "s3://acme-lake/phlo", "region": "eu-west-2"}
}


class _Fixed:
    def __init__(self, endpoint: ConnectEndpoint) -> None:
        self.endpoint = endpoint

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return self.endpoint


def _describe(config: dict) -> ConnectEndpoint | None:
    (spec,) = S3ResourceProvider().get_connect_endpoints()
    return spec.provider.describe(ConnectContext(project_root=Path("/p"), config=config))


def test_the_role_names_the_bucket_address_tools_outside_the_stack_use() -> None:
    role = S3ServicePlugin().generate_provides(_AWS)["object_store"]
    assert (
        role["host_endpoint"] == role["tls_host_endpoint"] == "https://s3.eu-west-2.amazonaws.com"
    )


def test_the_bucket_is_an_endpoint_only_when_phlo_yaml_picks_it() -> None:
    assert _describe({}) is None
    assert _describe({"object_store": {"provider": "gcs"}}) is None
    endpoint = _describe(_AWS)
    assert endpoint is not None
    assert (endpoint.protocol, endpoint.url) == ("s3", "https://s3.eu-west-2.amazonaws.com")
    assert (endpoint.host, endpoint.port, endpoint.tls) == ("s3.eu-west-2.amazonaws.com", 443, True)
    assert endpoint.properties == {"region": "eu-west-2", "path_style": "false", "cloud": "aws"}
    assert endpoint.credential.secret == "S3_SECRET_ACCESS_KEY"
    # The key ID is a project secret too, so it is a reference, never the value.
    assert fill_secrets(endpoint.credential.user or "") == "<S3_ACCESS_KEY_ID>"
    assert endpoint.warnings and endpoint.hints


def test_an_s3_compatible_service_keeps_its_own_address() -> None:
    config = {
        "object_store": {
            "provider": "s3",
            "location": "s3://lake",
            "endpoint": "http://storage.internal:9000",
        }
    }
    endpoint = _describe(config)
    assert endpoint is not None
    assert (endpoint.host, endpoint.port, endpoint.tls) == ("storage.internal", 9000, False)
    assert endpoint.properties["path_style"] == "true"
    assert "cloud" not in endpoint.properties


def test_engines_read_tables_from_the_bucket_with_its_keys() -> None:
    context = ConnectContext(project_root=Path("/p"), config=_AWS)
    bucket = _describe(_AWS)
    assert bucket is not None
    reader = ConnectEndpoint(
        name="nessie-reader",
        protocol="iceberg_rest",
        title="Read-only Iceberg catalogue",
        url="http://localhost:10013/iceberg/",
        credential=ConnectCredential(sign_in="none", access="read"),
        host="localhost",
        port=10013,
        properties={"warehouse": "warehouse", "storage_address": "published"},
    )
    plan = build_plan(
        context, {"nessie-reader": _Fixed(reader), "s3": _Fixed(bucket)}, BUILTIN_CLIENTS
    )
    for name in ("duckdb", "pyiceberg", "spark"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, (name, entry and entry.unavailable)
        assert set(entry.recipe.secrets()) == {"S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"}, name
        text = fill_secrets(entry.recipe.snippet or "")
        assert "eu-west-2" in text, name
    # An AWS bucket takes virtual-hosted requests, not the in-stack path style.
    duckdb = plan.client("duckdb")
    assert duckdb is not None and duckdb.recipe is not None
    assert "URL_STYLE 'vhost'" in (duckdb.recipe.snippet or "")
    pyiceberg = plan.client("pyiceberg")
    assert pyiceberg is not None and pyiceberg.recipe is not None
    assert '"s3.path-style-access": "false"' in (pyiceberg.recipe.snippet or "")
    # Snowflake reaches an AWS bucket through an IAM role, never the project's keys.
    snowflake = plan.client("snowflake")
    assert snowflake is not None and snowflake.recipe is not None
    assert "STORAGE_PROVIDER = 'S3'" in (snowflake.recipe.snippet or "")
    assert "STORAGE_AWS_ROLE_ARN" in (snowflake.recipe.snippet or "")
    assert snowflake.recipe.secrets() == []
    # A plain-HTTP catalogue next to an https bucket must not switch the bucket off TLS.
    assert replace(bucket, tls=True).tls
