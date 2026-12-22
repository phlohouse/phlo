"""Table files are read at an address this process can reach."""

from __future__ import annotations

from typing import Any

import pytest

from phlo_iceberg import catalog as catalog_module

IN_STACK = {"s3.endpoint": "http://minio:9000/", "s3.region": "us-east-1"}


class _Catalog:
    def __init__(self) -> None:
        self.opened: list[dict[str, Any]] = []

    def _load_file_io(self, properties: Any = None, location: str | None = None) -> None:
        self.opened.append(dict(properties or {}))


@pytest.mark.parametrize(
    ("in_container", "endpoint", "expected"),
    [
        # The catalogue names the address inside the stack; the host has its own.
        (False, "http://localhost:10001", "http://localhost:10001"),
        (True, "http://minio:9000", "http://minio:9000/"),
        # A store that is not S3 has no endpoint to replace.
        (False, None, "http://minio:9000/"),
    ],
)
def test_file_endpoint(
    monkeypatch: pytest.MonkeyPatch, in_container: bool, endpoint: str | None, expected: str
) -> None:
    monkeypatch.setattr(catalog_module, "inside_container", lambda: in_container)
    client = _Catalog()

    catalog_module._reach_files_from_the_host(client, endpoint)
    client._load_file_io(IN_STACK, "s3://lake/warehouse/t/metadata.json")

    assert client.opened == [{**IN_STACK, "s3.endpoint": expected}]


def test_the_wrapped_method_exists_in_pyiceberg() -> None:
    """The seam is private to PyIceberg, so an upgrade that moves it must fail here."""
    from pyiceberg.catalog.rest import RestCatalog

    assert callable(RestCatalog._load_file_io)
