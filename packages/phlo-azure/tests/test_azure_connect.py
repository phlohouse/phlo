"""The project's Azure container as a phlo connect endpoint, and in the Iceberg recipes."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint, fill_secrets
from phlo.connect.clients import BUILTIN_CLIENTS
from phlo.connect.plan import build_plan

from phlo_azure.plugin import AzureResourceProvider

LOCATION = "abfss://lake@acmedata.dfs.core.windows.net/phlo"
_AZURE = {"object_store": {"provider": "azure", "location": LOCATION}}


class _Fixed:
    def __init__(self, endpoint: ConnectEndpoint) -> None:
        self.endpoint = endpoint

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return self.endpoint


def _describe(config: dict) -> ConnectEndpoint | None:
    (spec,) = AzureResourceProvider().get_connect_endpoints()
    return spec.provider.describe(ConnectContext(project_root=Path("/p"), config=config))


def test_the_container_is_an_endpoint_only_when_phlo_yaml_picks_it() -> None:
    assert _describe({}) is None
    assert _describe({"object_store": {"provider": "s3"}}) is None
    endpoint = _describe(_AZURE)
    assert endpoint is not None
    assert (endpoint.protocol, endpoint.url) == ("azure", "https://acmedata.blob.core.windows.net")
    assert (endpoint.host, endpoint.port, endpoint.tls) == (
        "acmedata.blob.core.windows.net",
        443,
        True,
    )
    assert endpoint.properties["account"] == "acmedata"
    assert endpoint.credential.user == "acmedata"
    assert endpoint.credential.secret == "AZURE_STORAGE_ACCOUNT_KEY"
    assert endpoint.warnings and endpoint.hints


def test_engines_read_tables_with_the_account_key() -> None:
    container = _describe(_AZURE)
    assert container is not None
    catalogue = ConnectEndpoint(
        name="nessie",
        protocol="iceberg_rest",
        title="Iceberg catalogue",
        url="https://localhost:10013/iceberg/",
        credential=ConnectCredential(sign_in="none", access="read"),
        tls=True,
        ca_file="/p/.phlo/certs/ca.crt",
        properties={
            "warehouse": "warehouse",
            "location": f"{LOCATION}/warehouse",
            "storage_address": "internal",
        },
    )
    plan = build_plan(
        ConnectContext(project_root=Path("/p"), config=_AZURE),
        {"nessie": _Fixed(catalogue), "azure": _Fixed(container)},
        BUILTIN_CLIENTS,
    )
    for name in ("duckdb", "pyiceberg", "spark", "databricks", "snowflake"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, (name, entry and entry.unavailable)
    duckdb = plan.client("duckdb").recipe
    assert "adlfs.AzureBlobFileSystem(" in duckdb.snippet
    assert "SET ca_cert_file = '/p/.phlo/certs/ca.crt'" in duckdb.snippet
    assert duckdb.secrets() == ["AZURE_STORAGE_ACCOUNT_KEY"]
    pyiceberg = plan.client("pyiceberg").recipe
    assert '"adls.account-name": "acmedata"' in pyiceberg.snippet
    assert 'pip install "pyiceberg[adlfs,pyarrow]"' in pyiceberg.steps
    spark = fill_secrets(plan.client("spark").recipe.snippet)
    assert "iceberg-azure-bundle" in spark
    assert "adls.auth.shared-key.account.key=<AZURE_STORAGE_ACCOUNT_KEY>" in spark
    snowflake = plan.client("snowflake").recipe
    assert "STORAGE_PROVIDER = 'AZURE'" in snowflake.snippet
    assert (
        "STORAGE_BASE_URL = 'azure://acmedata.blob.core.windows.net/lake/phlo/warehouse/'"
        in snowflake.snippet
    )
    assert snowflake.secrets() == []
