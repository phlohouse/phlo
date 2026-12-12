"""phlo.yaml's object_store block becomes the azure provider's role values."""

from __future__ import annotations

import pytest

from phlo.config.object_store import parse_location
from phlo_azure.settings import KEY_FILE, container_from_config, generate_provides, parse_key

LOCATION = "abfss://lake@acmedata.dfs.core.windows.net/phlo"


def _config(**block):
    return {"object_store": {"provider": "azure", **block}}


def test_a_container_signs_with_the_account_key() -> None:
    role = generate_provides(_config(location=LOCATION))["object_store"]
    assert role["root"] == LOCATION
    assert (
        role["endpoint"] == role["azure_blob_endpoint"] == "https://acmedata.blob.core.windows.net"
    )
    assert role["tls_endpoint"] == role["host_endpoint"] == role["endpoint"]
    assert role["azure_account"] == "acmedata"
    assert role["azure_endpoint_suffix"] == "core.windows.net"
    assert role["azure_auth_type"] == "STORAGE_SHARED_KEY"
    assert role["azure_key_file"] == KEY_FILE
    assert role["azure_key"].startswith("${AZURE_STORAGE_ACCOUNT_KEY:?")
    # S3-only and Cloud Storage keys are not declared, so consumers leave them out.
    assert not {"region", "path_style", "access_key", "secret_key", "gcs_endpoint"} & set(role)


def test_addressing_is_the_shared_description() -> None:
    addressing = container_from_config(
        _config(location="abfss://lake@acmedata.dfs.core.windows.net/data/")
    ).addressing()
    assert addressing.protocol == "abfss"
    assert addressing.warehouse == "abfss://lake@acmedata.dfs.core.windows.net/data/warehouse"
    assert addressing.bucket == "lake@acmedata.dfs.core.windows.net"
    assert addressing.prefix == "data"


def test_a_container_without_a_prefix_is_the_root() -> None:
    container = container_from_config(
        _config(location="abfss://lake@acmedata.dfs.core.windows.net")
    )
    assert container.root == "abfss://lake@acmedata.dfs.core.windows.net"


def test_core_parses_azure_locations() -> None:
    assert parse_location(LOCATION) == ("abfss", "lake@acmedata.dfs.core.windows.net", "phlo")
    for bad in ("abfss://acmedata.dfs.core.windows.net/x", "abfss://lake@acmedata/x"):
        with pytest.raises(ValueError, match="abfss://<container>@<account>"):
            parse_location(bad)


def test_another_provider_selects_nothing() -> None:
    assert generate_provides({"object_store": {"provider": "s3"}}) == {}
    assert generate_provides({}) == {}


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ({"location": "gs://lake"}, "abfss:// URL"),
        ({}, "location is required"),
        ({"location": LOCATION, "endpoint": "x"}, "does not know: endpoint"),
        ({"location": "abfss://lake@acme.dfs.core.chinacloudapi.cn"}, "public cloud"),
        ({"location": "abfss://lake@ac.dfs.core.windows.net"}, "not a storage account name"),
        ({"location": "abfss://lake@Acmedata.dfs.core.windows.net"}, "lowercase"),
        ({"location": "abfss://La@acmedata.dfs.core.windows.net"}, "not a container name"),
        ({"location": "abfss://a--b@acmedata.dfs.core.windows.net"}, "not a container name"),
    ],
)
def test_bad_settings_name_the_key(block, message) -> None:
    with pytest.raises(ValueError, match=message):
        container_from_config(_config(**block))


def test_a_key_must_be_base64() -> None:
    assert parse_key(" a2V5 \n") == "a2V5"
    with pytest.raises(ValueError, match="not a storage account key"):
        parse_key("not base64!")
    with pytest.raises(ValueError, match="is empty"):
        parse_key("")
