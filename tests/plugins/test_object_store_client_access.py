"""Tests how host-side clients reach whichever S3 object store the project runs."""

from __future__ import annotations

import socket
from typing import TYPE_CHECKING, Any

import pytest

from phlo.config.object_store import ObjectStoreAddressing, S3Access
from phlo.plugins import object_store

if TYPE_CHECKING:
    from pathlib import Path


class _Store:
    """An S3 store whose names phlo has never heard of."""

    def __init__(self, secret: str = "store-secret") -> None:
        self.secret = secret

    def addressing(self) -> ObjectStoreAddressing:
        return ObjectStoreAddressing(
            root="s3://lake", endpoint="http://teststore:9000", region="r", path_style=True
        )

    def to_sling_connection(self) -> dict[str, Any]:
        return {"type": "s3"}

    def s3_access(self) -> S3Access:
        return S3Access("http://localhost:19555", "store-key", self.secret, "STORE_SECRET")


@pytest.fixture
def on_host(monkeypatch: pytest.MonkeyPatch) -> None:
    def unresolvable(_host: str) -> str:
        raise socket.gaierror()

    monkeypatch.delenv("PHLO_OBJECT_STORE_ROOT", raising=False)
    monkeypatch.setattr("phlo.plugins.object_store.inside_container", lambda: False)
    monkeypatch.setattr("phlo.config.network.inside_container", lambda: False)
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", unresolvable)


def _select(monkeypatch: pytest.MonkeyPatch, store: _Store) -> None:
    monkeypatch.setattr(object_store, "_resolved_provider", lambda: store)


@pytest.mark.parametrize("endpoint", [None, "http://teststore:9000"])
def test_the_store_supplies_its_published_address_and_keys(
    monkeypatch: pytest.MonkeyPatch, on_host: None, endpoint: str | None
) -> None:
    _select(monkeypatch, _Store())
    # Another store's names, and a shell's AWS keys, are not this store's.
    monkeypatch.setenv("MINIO_API_PORT", "1")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "minio-secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "shell-secret")

    access = object_store.s3_client_access(endpoint=endpoint, secret_name="X")

    assert access == S3Access("http://localhost:19555", "store-key", "store-secret", "STORE_SECRET")


@pytest.mark.parametrize(
    ("own", "reached"),
    [
        ("http://127.0.0.1:7000", "http://127.0.0.1:7000"),
        # Another server on the store's host is not the store.
        ("http://teststore:4566", "http://localhost:4566"),
        ("https://teststore", "https://localhost:443"),
        # TLS that the project asked for is never dropped.
        ("https://teststore:9000", "https://localhost:9000"),
    ],
)
def test_the_callers_own_settings_win(
    monkeypatch: pytest.MonkeyPatch, on_host: None, own: str, reached: str
) -> None:
    _select(monkeypatch, _Store())
    access = object_store.s3_client_access(
        endpoint=own, access_key="mine", secret_key="my-secret", secret_name="X"
    )
    assert access == S3Access(reached, "mine", "my-secret", "X")


def test_the_bundled_store_is_found_at_its_published_port_without_a_provider(
    monkeypatch: pytest.MonkeyPatch, on_host: None
) -> None:
    monkeypatch.setattr(object_store, "_resolved_provider", lambda: None)
    monkeypatch.setenv("MINIO_API_PORT", "19123")
    access = object_store.s3_client_access(access_key="k", secret_key="s", secret_name="X")
    assert access == S3Access("http://localhost:19123", "k", "s", "X")


def test_a_generated_container_needs_no_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(object_store, "inside_container", lambda: True)
    monkeypatch.setattr("phlo.config.network.inside_container", lambda: True)
    monkeypatch.setattr(object_store, "_resolved_provider", lambda: None)
    for name, value in {
        "PHLO_OBJECT_STORE_ROOT": "s3://lake",
        "S3_ENDPOINT": "http://teststore:9000",
        "AWS_ACCESS_KEY_ID": "stack-key",
        "AWS_SECRET_ACCESS_KEY": "stack-secret",
    }.items():
        monkeypatch.setenv(name, value)
    assert object_store.s3_client_access(secret_name="X") == S3Access(
        "http://teststore:9000", "stack-key", "stack-secret", "AWS_SECRET_ACCESS_KEY"
    )


def test_a_key_nobody_has_stays_empty(monkeypatch: pytest.MonkeyPatch, on_host: None) -> None:
    _select(monkeypatch, _Store(secret=""))
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "shell-secret")
    access = object_store.s3_client_access(secret_name="X")
    # The caller refuses it by the name the project sets it under.
    assert (access.secret_key, access.secret_name) == ("", "STORE_SECRET")


def test_tables_are_read_at_the_clients_address_not_the_catalog_servers() -> None:
    class Catalog:
        properties = {"s3.endpoint": "http://localhost:19555", "s3.region": "r"}

        def _load_file_io(self, properties: dict, location: str | None = None) -> dict:
            return {**self.properties, **properties}

    catalog = object_store.keep_client_storage_address(Catalog())
    served = {"s3.endpoint": "http://teststore:9000", "s3.region": "table-region"}

    assert catalog._load_file_io(served, "s3://lake/t") == {
        "s3.endpoint": "http://localhost:19555",
        "s3.region": "table-region",
    }


@pytest.mark.parametrize(
    ("services", "expected"),
    [
        ("{enabled: [rustfs], disabled: [minio]}", "rustfs"),
        ("{rustfs: {enabled: true}, minio: {enabled: false}}", "rustfs"),
        ("{enabled: [rustfs]}", "rustfs"),
        # Both switched on: the default one is used.
        ("{enabled: [minio, rustfs]}", "minio"),
        ("{}", "minio"),
    ],
)
def test_phlo_code_uses_the_store_the_project_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, services: str, expected: str
) -> None:
    from phlo.capabilities import ObjectStoreSpec
    from phlo.capabilities.registry import CapabilityRegistry
    from phlo.capabilities.resolver import resolve_capability
    from phlo.config.env import use_project_root

    (tmp_path / "phlo.yaml").write_text(f"name: shop\nservices: {services}\n")
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    registry = CapabilityRegistry()
    for name in ("minio", "rustfs", "s3"):
        registry.register("object_store", ObjectStoreSpec(name=name, provider=_Store()))

    with use_project_root(tmp_path):
        resolved = resolve_capability("object_store", registry=registry)

    assert resolved is not None
    assert resolved.name == expected
