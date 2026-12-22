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

Every S3 client in phlo (PyIceberg, delta-rs, DuckDB, s3fs) is configured from
the addressing directly. A store that speaks another protocol, such as Google
Cloud Storage, configures those clients itself: its provider implements
:class:`ObjectStoreClients`, and the clients ask it instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

ROOT_ENV = "PHLO_OBJECT_STORE_ROOT"
ENDPOINT_ENV = "S3_ENDPOINT"
REGION_ENV = "AWS_REGION"
PATH_STYLE_ENV = "S3_PATH_STYLE_ACCESS"
# "true" when phlo.yaml switched the bound store on by name.
SELECTED_ENV = "PHLO_OBJECT_STORE_SELECTED"
SECRET_KEY_ENV = "AWS_SECRET_ACCESS_KEY"

# The bundled MinIO: one "lake" bucket, path-style requests, the default region.
BUNDLED_ROOT = "s3://lake"
BUNDLED_ENDPOINT = "http://minio:9000"
BUNDLED_REGION = "us-east-1"

# URL scheme -> protocol. ``protocol`` is also the object_store role key that
# tells the stack's services which kind of store they talk to.
_SCHEMES = {"s3": "s3", "gs": "gs", "abfss": "abfss"}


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


@dataclass(frozen=True, slots=True)
class S3Access:
    """How a client in this process reaches an S3 store, with the store's own keys.

    ``secret_name`` is the project secret ``secret_key`` comes from, for messages
    and recipes that name it without printing it.
    """

    endpoint: str
    access_key: str
    secret_key: str = field(repr=False)
    secret_name: str


@runtime_checkable
class S3AccessibleObjectStore(Protocol):
    """An ``object_store`` provider that hands clients its address and keys.

    A store that runs with the stack implements it: inside the stack the
    endpoint is the service's own address, on this machine the one it is
    published on. The keys are the store's; a key this process can't read is
    empty, and the caller refuses to go on without it.
    """

    def s3_access(self) -> S3Access: ...


@runtime_checkable
class CheckableObjectStore(Protocol):
    """An ``object_store`` provider that can check the bucket is there and usable.

    ``check_access`` raises :class:`ObjectStoreUnreachable` with a message
    naming what is wrong (missing bucket, refused credentials, no route).
    """

    def check_access(self) -> str: ...


@runtime_checkable
class ObjectStoreClients(Protocol):
    """An ``object_store`` provider that configures phlo's storage clients itself.

    Providers of S3 storage leave this out: phlo's clients speak S3 from the
    addressing alone. A provider of another protocol implements it, so the
    clients reach its store without knowing the protocol:

    - ``pyiceberg_properties`` returns PyIceberg FileIO properties (the
      Iceberg REST catalog configuration's storage keys).
    - ``delta_storage_options`` returns delta-rs ``storage_options``.
    - ``filesystem_options`` returns an fsspec protocol and its arguments for
      the store's URLs; DuckDB registers that filesystem to read the files.
    """

    def pyiceberg_properties(self) -> dict[str, Any]: ...

    def delta_storage_options(self) -> dict[str, str]: ...

    def filesystem_options(self) -> tuple[str, dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class ListedObject:
    """One object a listing returned: its key under the bucket, size, time and version."""

    key: str
    size: int
    modified_at: datetime | None = None
    version: str | None = None


@dataclass(frozen=True, slots=True)
class ObjectListPage:
    """One page of a listing, and the token for the next page (None after the last)."""

    objects: tuple[ListedObject, ...]
    next_token: str | None = None


@runtime_checkable
class ListableObjectStore(Protocol):
    """An ``object_store`` provider that lists a prefix page by page, with its own API.

    Cleanups that delete unreferenced files must prove they saw every object;
    each page's continuation token is that evidence. S3 stores are listed
    through ``ListObjectsV2`` directly, so only other protocols provide this.
    """

    def list_page(
        self, bucket: str, prefix: str, *, page_size: int, token: str | None
    ) -> ObjectListPage: ...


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
    a scheme phlo knows. An Azure location names its storage account too:
    ``abfss://<container>@<account>.dfs.<endpoint suffix>[/<prefix>]``, and its
    ``bucket`` is that whole ``<container>@<host>`` part.
    """
    parsed = urlsplit(location.strip())
    protocol = _SCHEMES.get(parsed.scheme)
    if protocol is None:
        known = ", ".join(f"{scheme}://" for scheme in _SCHEMES)
        raise ValueError(f"object store location must start with {known}, got {location!r}")
    if protocol == "abfss":
        container, _, host = parsed.netloc.partition("@")
        account, _, suffix = host.partition(".dfs.")
        if not container or not account or not suffix or parsed.query or parsed.fragment:
            raise ValueError(
                "object store location must be "
                f"abfss://<container>@<account>.dfs.core.windows.net[/<prefix>], got {location!r}"
            )
        return protocol, parsed.netloc, parsed.path.strip("/")
    if not parsed.netloc or parsed.query or parsed.fragment or "@" in parsed.netloc:
        raise ValueError(
            f"object store location must be {parsed.scheme}://<bucket>[/<prefix>], got {location!r}"
        )
    return protocol, parsed.netloc, parsed.path.strip("/")


def configured_protocol(project_config: Mapping[str, Any] | None) -> str:
    """The protocol of the store phlo.yaml's ``object_store`` block names; ``s3`` without one.

    Services whose own configuration differs per protocol (a query engine's
    file system settings) render from this, without knowing the provider.
    """
    block = (project_config or {}).get("object_store")
    location = block.get("location") if isinstance(block, Mapping) else None
    if not isinstance(location, str) or not location.strip():
        return "s3"
    return parse_location(location)[0]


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


@dataclass(frozen=True, slots=True)
class StackObjectStore:
    """The bound ``object_store`` role as a generated container's environment gives it.

    It needs no provider package: a container that runs only the project's own
    dependencies reaches the store all the same.
    """

    _addressing: ObjectStoreAddressing
    _access: S3Access

    def addressing(self) -> ObjectStoreAddressing:
        """Where the bound store keeps its data."""
        return self._addressing

    def s3_access(self) -> S3Access:
        """The bound store's address in the stack and the keys the stack handed over."""
        return self._access


def _stack_access(addressing: ObjectStoreAddressing, env: Mapping[str, str]) -> S3Access:
    return S3Access(
        endpoint=addressing.endpoint,
        access_key=env.get("AWS_ACCESS_KEY_ID", "").strip(),
        secret_key=env.get(SECRET_KEY_ENV, "").strip(),
        secret_name=SECRET_KEY_ENV,
    )


def stack_access_from_environment(env: Mapping[str, str]) -> S3Access | None:
    """The bound store's address and keys as a generated container has them, else None.

    Only the stack sets the store's root, so on the host, where ``AWS_*`` and
    ``S3_ENDPOINT`` belong to whatever else the shell talks to, this is None.
    """
    addressing = addressing_from_environment(env)
    return _stack_access(addressing, env) if addressing is not None else None


def selected_store_from_environment(env: Mapping[str, str]) -> StackObjectStore | None:
    """The in-stack store phlo.yaml switched on, for a generated container, else None."""
    addressing = addressing_from_environment(env)
    if addressing is None or not _true(env.get(SELECTED_ENV, "")):
        return None
    return StackObjectStore(addressing, _stack_access(addressing, env))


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
    "ListableObjectStore",
    "ListedObject",
    "ObjectListPage",
    "CheckableObjectStore",
    "S3Access",
    "S3AccessibleObjectStore",
    "StackObjectStore",
    "ObjectStoreUnreachable",
    "BUNDLED_ENDPOINT",
    "BUNDLED_REGION",
    "BUNDLED_ROOT",
    "ObjectStoreAddressing",
    "ObjectStoreClients",
    "addressing_from_environment",
    "configured_protocol",
    "bundled_addressing",
    "parse_location",
    "selected_store_from_environment",
    "stack_access_from_environment",
]
