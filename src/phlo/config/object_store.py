"""Where the project's object store is and how S3 clients address it.

Every component that reads or writes table files needs the same four facts: the
root URL phlo keeps its data under (``s3://lake`` for the bundled MinIO, the
project's own bucket otherwise), the endpoint, the region and whether requests
use path-style addressing. This module holds the shared description; ``phlo.plugins.object_store``
answers it once, for any provider:

1. Inside a generated container the stack sets them from the bound
   ``object_store`` role (``PHLO_OBJECT_STORE_ROOT``, ``S3_ENDPOINT``,
   ``AWS_REGION``, ``S3_PATH_STYLE_ACCESS``).
2. Elsewhere (the host, or a container the stack does not configure) the
   selected ``object_store`` capability answers through ``addressing()``.
3. Without either, the bundled MinIO layout applies, as it always has.

Credentials are not part of the answer; each client keeps reading its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit

ROOT_ENV = "PHLO_OBJECT_STORE_ROOT"
ENDPOINT_ENV = "S3_ENDPOINT"
REGION_ENV = "AWS_REGION"
PATH_STYLE_ENV = "S3_PATH_STYLE_ACCESS"

# The bundled MinIO: one "lake" bucket, path-style requests, the default region.
BUNDLED_ROOT = "s3://lake"
BUNDLED_ENDPOINT = "http://minio:9000"
BUNDLED_REGION = "us-east-1"

_SCHEMES = {"s3": "s3"}


@dataclass(frozen=True, slots=True)
class ObjectStoreAddressing:
    """How to reach the project's object store, without credentials.

    ``endpoint`` is the address the stack's services use; a client on the
    host resolves it to the published port (``phlo.config.network.resolve_url``).
    """

    root: str
    endpoint: str
    region: str
    path_style: bool
    protocol: str = "s3"

    @property
    def bucket(self) -> str:
        """The bucket (or container) the root lives in."""
        return urlsplit(self.root).netloc

    @property
    def prefix(self) -> str:
        """The path under the bucket phlo keeps its data in, without slashes."""
        return urlsplit(self.root).path.strip("/")

    def location(self, *parts: str) -> str:
        """Return the URL of ``parts`` under the root, such as ``location("warehouse")``."""
        path = "/".join(part.strip("/") for part in parts if part and part.strip("/"))
        root = self.root.rstrip("/")
        return f"{root}/{path}" if path else root

    @property
    def warehouse(self) -> str:
        """Where table data lives."""
        return self.location("warehouse")

    @property
    def stage(self) -> str:
        """Where files are staged before they are committed to a table."""
        return self.location("stage")


@runtime_checkable
class AddressableObjectStore(Protocol):
    """An ``object_store`` provider that says where its data lives."""

    def addressing(self) -> ObjectStoreAddressing: ...


@runtime_checkable
class CheckableObjectStore(Protocol):
    """An ``object_store`` provider that can check the bucket is there and usable.

    ``check_access`` raises :class:`ObjectStoreUnreachable` with a message
    naming what is wrong (missing bucket, refused credentials, no route).
    """

    def check_access(self) -> str: ...


class ObjectStoreUnreachable(Exception):
    """The selected object store could not be reached or used."""

    def __init__(self, message: str, *, fix: str | None = None, local: bool = True) -> None:
        super().__init__(message)
        self.fix = fix
        # False when the failure may only mean this machine cannot route to an
        # endpoint the stack's containers can (an emulator on the stack network).
        self.local = local


def parse_location(location: str) -> tuple[str, str, str]:
    """Split an object store URL into ``(protocol, bucket, prefix)``.

    Raises ValueError for anything but ``<scheme>://<bucket>[/<prefix>]`` with
    a scheme phlo knows.
    """
    parsed = urlsplit(location.strip())
    protocol = _SCHEMES.get(parsed.scheme)
    if protocol is None:
        known = ", ".join(f"{scheme}://" for scheme in _SCHEMES)
        raise ValueError(f"object store location must start with {known}, got {location!r}")
    if not parsed.netloc or parsed.query or parsed.fragment or "@" in parsed.netloc:
        raise ValueError(
            f"object store location must be {parsed.scheme}://<bucket>[/<prefix>], got {location!r}"
        )
    return protocol, parsed.netloc, parsed.path.strip("/")


def _true(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def addressing_from_environment(env: Mapping[str, str]) -> ObjectStoreAddressing | None:
    """The addressing a generated container was given, or None outside the stack."""
    root = env.get(ROOT_ENV, "").strip()
    if not root:
        return None
    protocol, _, _ = parse_location(root)
    return ObjectStoreAddressing(
        root=root.rstrip("/"),
        endpoint=env.get(ENDPOINT_ENV, "").strip(),
        region=env.get(REGION_ENV, "").strip() or BUNDLED_REGION,
        path_style=_true(env.get(PATH_STYLE_ENV, "true")),
        protocol=protocol,
    )


def bundled_addressing() -> ObjectStoreAddressing:
    """The bundled MinIO layout: one path-style ``lake`` bucket."""
    return ObjectStoreAddressing(
        root=BUNDLED_ROOT,
        endpoint=BUNDLED_ENDPOINT,
        region=BUNDLED_REGION,
        path_style=True,
    )


__all__ = [
    "AddressableObjectStore",
    "CheckableObjectStore",
    "ObjectStoreUnreachable",
    "BUNDLED_ENDPOINT",
    "BUNDLED_REGION",
    "BUNDLED_ROOT",
    "ObjectStoreAddressing",
    "addressing_from_environment",
    "bundled_addressing",
    "parse_location",
]
