"""The azure provider fills the stack's object_store role and configures phlo's clients."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
import yaml
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ResourceNotFoundError,
    ServiceRequestError,
)
from phlo.config.object_store import (
    ListableObjectStore,
    ObjectStoreClients,
    ObjectStoreUnreachable,
)
from phlo.plugins.discovery._service_definition import ServiceDefinition

from phlo_azure.plugin import (
    AzureObjectStore,
    AzureResourceProvider,
    AzureServicePlugin,
    check_container,
    listed_page,
)
from phlo_azure.settings import container_from_config

if TYPE_CHECKING:
    from pathlib import Path

# Azurite's published development key, not a secret.
KEY = "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="
LOCATION = "abfss://lake@acmedata.dfs.core.windows.net/phlo"
BUCKET = "lake@acmedata.dfs.core.windows.net"


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, key: str | None = None) -> None:
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump({"name": "p", "object_store": {"provider": "azure", "location": LOCATION}})
    )
    secrets_dir = tmp_path / ".phlo" / "secrets"
    secrets_dir.mkdir(parents=True)
    (secrets_dir / ".env").write_text(f"AZURE_STORAGE_ACCOUNT_KEY='{key}'\n" if key else "")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("AZURE_STORAGE_ACCOUNT_KEY", raising=False)
    monkeypatch.setattr("phlo_azure.plugin.KEY_FILE", str(tmp_path / "no-key-file"))


def test_the_service_runs_outside_the_stack() -> None:
    definition = ServiceDefinition.from_dict(AzureServicePlugin().service_definition, None)
    assert definition.external
    assert definition.image is None and not definition.compose
    assert definition.provides["object_store"]["protocol"] == "abfss"
    assert definition.env_vars["AZURE_STORAGE_ACCOUNT_KEY"]["generate"] is False


def test_the_capability_configures_phlos_clients(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key=KEY)
    [spec] = AzureResourceProvider().get_object_stores()
    store = spec.provider
    assert spec.name == "azure"
    assert isinstance(store, ObjectStoreClients) and isinstance(store, ListableObjectStore)
    assert store.addressing().root == LOCATION
    assert store.pyiceberg_properties() == {
        "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO",
        "adls.account-name": "acmedata",
        "adls.account-key": KEY,
    }
    assert store.delta_storage_options() == {
        "azure_storage_account_name": "acmedata",
        "azure_storage_account_key": KEY,
    }
    assert store.filesystem_options() == ("abfs", {"account_name": "acmedata", "account_key": KEY})
    # Sling stages its files and phlo commits them.
    assert store.to_sling_connection() == {}


def test_a_missing_key_is_named(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    with pytest.raises(ObjectStoreUnreachable, match="AZURE_STORAGE_ACCOUNT_KEY not set"):
        AzureObjectStore().pyiceberg_properties()


def test_a_bad_key_is_named(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key="not base64!")
    with pytest.raises(ObjectStoreUnreachable, match="not a storage account key"):
        AzureObjectStore().check_access()


def test_a_stack_service_reads_the_mounted_key_file(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    key_file = tmp_path / "key"
    key_file.write_text(KEY + "\n")
    monkeypatch.setattr("phlo_azure.plugin.KEY_FILE", str(key_file))
    assert AzureObjectStore().delta_storage_options()["azure_storage_account_key"] == KEY


def _blob(name: str, size: int, etag: str = '"0x1"') -> SimpleNamespace:
    return SimpleNamespace(
        name=name, size=size, etag=etag, last_modified=datetime(2026, 12, 12, tzinfo=UTC)
    )


class _Pages:
    def __init__(self, pages: list[list[SimpleNamespace]], token: str | None) -> None:
        self._pages = iter(pages)
        self.continuation_token = token

    def __iter__(self):
        return self

    def __next__(self):
        return iter(next(self._pages))


class _Client:
    def __init__(self, pages: _Pages) -> None:
        self.pages = pages
        self.calls: list[tuple] = []

    def list_blobs(self, *, name_starts_with, results_per_page):
        client = self

        class _Listing:
            def by_page(self, continuation_token=None):
                client.calls.append((name_starts_with, results_per_page, continuation_token))
                return client.pages

        return _Listing()


def test_list_page_pages_through_the_blob_service(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key=KEY)
    client = _Client(_Pages([[_blob("phlo/warehouse/a.parquet", 12)]], "next"))
    monkeypatch.setattr("phlo_azure.plugin.container_client", lambda *_: client)
    page = AzureObjectStore().list_page(BUCKET, "phlo/warehouse/", page_size=5, token="t")
    [item] = page.objects
    assert (item.key, item.size, item.version) == ("phlo/warehouse/a.parquet", 12, "0x1")
    assert page.next_token == "next"
    assert client.calls == [("phlo/warehouse/", 5, "t")]
    with pytest.raises(ValueError, match="not the project's container"):
        AzureObjectStore().list_page("other@x", "p/", page_size=5, token=None)


def test_a_last_empty_page_ends_the_listing(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key=KEY)
    monkeypatch.setattr("phlo_azure.plugin.container_client", lambda *_: _Client(_Pages([], "")))
    page = AzureObjectStore().list_page(BUCKET, "phlo/", page_size=5, token=None)
    assert page.objects == () and page.next_token is None


def test_a_listed_page_is_read_strictly() -> None:
    with pytest.raises(ValueError, match="without a name"):
        listed_page([SimpleNamespace(name="", size=1)], None)
    with pytest.raises(ValueError, match="has no size"):
        listed_page([SimpleNamespace(name="x", size=None)], None)


class _FailingClient:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def get_container_properties(self):
        raise self.error


def _http_error(status: int) -> HttpResponseError:
    error = HttpResponseError(message=f"status {status}")
    error.status_code = status
    return error


@pytest.mark.parametrize(
    ("error", "message", "local"),
    [
        (ResourceNotFoundError("ContainerNotFound"), "does not exist", True),
        (ClientAuthenticationError("bad signature"), "refused the project's key", True),
        (_http_error(403), "refused the project's key", True),
        (_http_error(500), "answered 500", True),
        (ServiceRequestError("dns"), "Could not reach", False),
    ],
)
def test_the_access_check_names_what_failed(monkeypatch, error, message, local) -> None:
    container = container_from_config({"object_store": {"provider": "azure", "location": LOCATION}})
    monkeypatch.setattr("phlo_azure.plugin.container_client", lambda *_: _FailingClient(error))
    with pytest.raises(ObjectStoreUnreachable, match=message) as raised:
        check_container(container, KEY)
    assert raised.value.local is local
