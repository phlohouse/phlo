"""The project's Cloud Storage bucket as a phlo connect endpoint, and in the Iceberg recipes."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint, fill_secrets
from phlo.connect.clients import BUILTIN_CLIENTS
from phlo.connect.plan import build_plan
from phlo_gcs.plugin import GCSResourceProvider

_GCS = {"object_store": {"provider": "gcs", "location": "gs://acme-lake/phlo", "project": "acme"}}


class _Fixed:
    def __init__(self, endpoint: ConnectEndpoint) -> None:
        self.endpoint = endpoint

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return self.endpoint


def _describe(config: dict) -> ConnectEndpoint | None:
    (spec,) = GCSResourceProvider().get_connect_endpoints()
    return spec.provider.describe(ConnectContext(project_root=Path("/p"), config=config))


def _plan(config: dict, *, storage_address: str = "published"):
    bucket = _describe(config)
    assert bucket is not None
    catalogue = ConnectEndpoint(
        name="nessie",
        protocol="iceberg_rest",
        title="Iceberg catalogue",
        url="http://localhost:10013/iceberg/",
        credential=ConnectCredential(sign_in="none", access="read"),
        properties={
            "warehouse": "warehouse",
            "location": "gs://acme-lake/phlo/warehouse",
            "storage_address": storage_address,
        },
    )
    context = ConnectContext(project_root=Path("/p"), config=config)
    return build_plan(
        context, {"nessie": _Fixed(catalogue), "gcs": _Fixed(bucket)}, BUILTIN_CLIENTS
    )


def test_the_bucket_is_an_endpoint_only_when_phlo_yaml_picks_it() -> None:
    assert _describe({}) is None
    assert _describe({"object_store": {"provider": "s3"}}) is None
    endpoint = _describe(_GCS)
    assert endpoint is not None
    assert (endpoint.protocol, endpoint.url) == ("gcs", "https://storage.googleapis.com")
    assert (endpoint.host, endpoint.port, endpoint.tls) == ("storage.googleapis.com", 443, True)
    assert endpoint.properties == {
        "location": "gs://acme-lake/phlo",
        "project": "acme",
        "emulated": "false",
    }
    assert endpoint.credential.secret == "GCS_SERVICE_ACCOUNT_KEY"
    assert endpoint.warnings and endpoint.hints


def test_engines_read_tables_with_the_service_account_key() -> None:
    # Cloud Storage is reached at the same address from anywhere, so even the
    # stack's own catalogue works for engines that follow its storage address.
    plan = _plan(_GCS, storage_address="internal")
    for name in ("duckdb", "pyiceberg", "spark", "databricks"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, (name, entry and entry.unavailable)
    duckdb = plan.client("duckdb").recipe
    assert duckdb.snippet_language == "python"
    assert 'gcsfs.GCSFileSystem(token="key.json", project="acme")' in duckdb.snippet
    assert duckdb.secrets() == ["GCS_SERVICE_ACCOUNT_KEY"]
    # The key is a whole JSON document: the step names the command that saves
    # it, rather than pasting it into the step with --show-secrets.
    assert any(
        "phlo secrets get GCS_SERVICE_ACCOUNT_KEY > key.json" in step for step in duckdb.steps
    )
    assert "{{secret:" not in "\n".join(duckdb.steps)
    pyiceberg = plan.client("pyiceberg").recipe
    assert '"gcs.project-id": "acme"' in pyiceberg.snippet
    assert 'pip install "pyiceberg[gcsfs,pyarrow]"' in pyiceberg.steps
    spark = plan.client("spark").recipe
    assert "iceberg-gcp-bundle" in spark.snippet
    assert "io-impl=org.apache.iceberg.gcp.gcs.GCSFileIO" in spark.snippet
    assert "s3." not in fill_secrets(spark.snippet)
    snowflake = plan.client("snowflake").recipe
    assert "STORAGE_PROVIDER = 'GCS'" in snowflake.snippet
    assert "STORAGE_BASE_URL = 'gcs://acme-lake/phlo/warehouse/'" in snowflake.snippet
    assert snowflake.secrets() == []


def test_an_emulator_without_credentials() -> None:
    config = {
        "object_store": {
            "provider": "gcs",
            "location": "gs://lake",
            "endpoint": "http://localhost:4443",
            "credentials": "none",
        }
    }
    endpoint = _describe(config)
    assert endpoint is not None
    assert endpoint.credential.sign_in == "none" and endpoint.credential.secret is None
    assert not endpoint.warnings
    plan = _plan(config)
    duckdb = plan.client("duckdb").recipe
    assert 'token="anon", endpoint_url="http://localhost:4443"' in duckdb.snippet
    pyiceberg = plan.client("pyiceberg").recipe
    assert '"gcs.service.host": "http://localhost:4443"' in pyiceberg.snippet
    assert '"gcs.oauth2.token": "anon"' in pyiceberg.snippet
    assert "gcs.no-auth=true" in plan.client("spark").recipe.snippet
    snowflake = plan.client("snowflake")
    assert snowflake.recipe is None
    assert "Google's endpoint" in (snowflake.unavailable or "")


@pytest.mark.parametrize("name", ["duckdb", "pyiceberg", "spark"])
def test_recipes_never_hold_the_key(name: str) -> None:
    recipe = _plan(_GCS).client(name).recipe
    assert "private_key" not in (recipe.snippet or "")
