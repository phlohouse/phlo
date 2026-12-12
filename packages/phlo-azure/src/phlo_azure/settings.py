"""The project's Azure storage container, as phlo.yaml describes it.

phlo.yaml's ``object_store`` block is the only place the container is configured::

    object_store:
      provider: azure
      # container, storage account, and optionally a prefix
      location: abfss://lake@acmedata.dfs.core.windows.net/phlo

phlo reads and writes with the storage account's shared key, the project
secret ``AZURE_STORAGE_ACCOUNT_KEY``. The key is never a phlo.yaml setting.
The storage account should have a hierarchical namespace (Azure Data Lake
Storage); a plain blob account works too.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from phlo.config.object_store import ObjectStoreAddressing, parse_location

PROVIDER = "azure"
KEY_SECRET = "AZURE_STORAGE_ACCOUNT_KEY"
# Where the stack's services that cannot read the key from their environment
# find it: Trino's entrypoint exports it from this file.
KEY_FILE = "/run/secrets/phlo-azure-key"
# Azure's public cloud. Sovereign clouds use other suffixes, which delta-rs
# cannot address yet, so they are refused rather than half supported.
ENDPOINT_SUFFIX = "core.windows.net"
_SETTINGS = frozenset({"provider", "location"})
_CONTAINER = re.compile(r"[a-z0-9](?:[a-z0-9-]{1,61})[a-z0-9]")


@dataclass(frozen=True, slots=True)
class AzureContainer:
    """Where the project's data lives in Azure Storage and how to reach it."""

    account: str
    container: str
    prefix: str = ""

    @property
    def root(self) -> str:
        """The location as phlo writes it in table metadata."""
        root = f"abfss://{self.container}@{self.account}.dfs.{ENDPOINT_SUFFIX}"
        return f"{root}/{self.prefix}" if self.prefix else root

    @property
    def blob_endpoint(self) -> str:
        """The storage account's Blob service endpoint."""
        return f"https://{self.account}.blob.{ENDPOINT_SUFFIX}"

    def addressing(self) -> ObjectStoreAddressing:
        """The container as the shared object store description."""
        return ObjectStoreAddressing(
            root=self.root,
            endpoint=self.blob_endpoint,
            region="",
            path_style=False,
            protocol="abfss",
        )

    def role_values(self) -> dict[str, str]:
        """The ``object_store`` role values the stack's services read."""
        return {
            "root": self.root,
            "endpoint": self.blob_endpoint,
            # Azure's endpoints already are HTTPS, inside or outside the stack.
            "tls_endpoint": self.blob_endpoint,
            "host_endpoint": self.blob_endpoint,
            "tls_host_endpoint": self.blob_endpoint,
            # Settings only an Azure storage account has; consumers read them
            # as optional keys, next to the S3 and Cloud Storage ones.
            "azure_account": self.account,
            "azure_endpoint_suffix": ENDPOINT_SUFFIX,
            "azure_blob_endpoint": self.blob_endpoint,
            # Nessie's name for signing with the account's shared key.
            "azure_auth_type": "STORAGE_SHARED_KEY",
            "azure_key_file": KEY_FILE,
            "azure_key": (
                f"${{{KEY_SECRET}:?Set the storage account key with "
                f"phlo secrets set {KEY_SECRET} --stdin}}"
            ),
        }


def selected(project_config: Mapping[str, Any] | None) -> bool:
    """Whether phlo.yaml picks this provider for the project's object store."""
    block = (project_config or {}).get("object_store")
    return isinstance(block, Mapping) and block.get("provider") == PROVIDER


def container_from_config(project_config: Mapping[str, Any] | None) -> AzureContainer:
    """Read the container from phlo.yaml; raise ValueError naming the bad key."""
    block = (project_config or {}).get("object_store")
    if not isinstance(block, Mapping) or block.get("provider") != PROVIDER:
        raise ValueError("phlo.yaml has no object_store block with provider: azure")
    unknown = sorted(set(block) - _SETTINGS)
    if unknown:
        raise ValueError(
            f"object_store has settings the azure provider does not know: {', '.join(unknown)} "
            f"(known: {', '.join(sorted(_SETTINGS))})"
        )
    location = str(block.get("location") or "").strip()
    example = f"abfss://lake@acmedata.dfs.{ENDPOINT_SUFFIX}/phlo"
    if not location:
        raise ValueError(f"object_store.location is required, for example {example}")
    protocol, netloc, prefix = parse_location(location)
    if protocol != "abfss":
        raise ValueError(f"object_store.location must be an abfss:// URL, got {location!r}")
    container, _, host = netloc.partition("@")
    account, _, suffix = host.partition(".dfs.")
    if suffix.lower() != ENDPOINT_SUFFIX:
        raise ValueError(
            f"object_store.location must name a storage account in Azure's public cloud "
            f"(<account>.dfs.{ENDPOINT_SUFFIX}), got {location!r}"
        )
    if not (3 <= len(account) <= 24 and account.isascii() and account.isalnum()):
        raise ValueError(
            f"{account!r} is not a storage account name (3 to 24 lowercase letters and digits)"
        )
    if account != account.lower():
        raise ValueError(f"Storage account names are lowercase, got {account!r}")
    if not _CONTAINER.fullmatch(container) or "--" in container:
        raise ValueError(
            f"{container!r} is not a container name (3 to 63 lowercase letters, digits "
            "and single hyphens, starting and ending with a letter or digit)"
        )
    return AzureContainer(account=account, container=container, prefix=prefix)


def parse_key(value: str) -> str:
    """Return a storage account key; ValueError when it is not one."""
    key = value.strip()
    try:
        decoded = base64.b64decode(key, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"{KEY_SECRET} is not a storage account key (base64)") from None
    if not decoded:
        raise ValueError(f"{KEY_SECRET} is empty")
    return key


def generate_provides(project_config: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Role values for the stack, when phlo.yaml picks this provider."""
    if not selected(project_config):
        return {}
    return {"object_store": container_from_config(project_config).role_values()}
