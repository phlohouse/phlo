"""Table files are read at an address this process can reach."""

from __future__ import annotations

from typing import Any

import pytest
from phlo.plugins.object_store import keep_client_storage_address

IN_STACK = {"s3.endpoint": "http://minio:9000/", "s3.region": "us-east-1"}


class _Catalog:
    def __init__(self, endpoint: str | None) -> None:
        self.properties = {"s3.endpoint": endpoint} if endpoint else {}
        self.opened: list[dict[str, Any]] = []

    def _load_file_io(self, properties: Any = None, location: str | None = None) -> None:
        self.opened.append(dict(properties or {}))


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        # The catalogue names the address inside the stack; the host has its own.
        ("http://localhost:10001", "http://localhost:10001"),
        # A store that is not S3 has no endpoint to replace.
        (None, "http://minio:9000/"),
    ],
)
def test_file_endpoint(endpoint: str | None, expected: str) -> None:
    client = _Catalog(endpoint)

    keep_client_storage_address(client)._load_file_io(IN_STACK, "s3://lake/warehouse/t/m.json")

    assert client.opened == [{**IN_STACK, "s3.endpoint": expected}]


def test_the_wrapped_method_exists_in_pyiceberg() -> None:
    """The seam is private to PyIceberg, so an upgrade that moves it must fail here."""
    from pyiceberg.catalog.rest import RestCatalog

    assert callable(RestCatalog._load_file_io)
