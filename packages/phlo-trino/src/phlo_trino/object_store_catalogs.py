"""Trino's file system settings for the project's object store, per protocol.

The bundled catalogue files (``catalog/*.properties`` and their TLS variants)
reach table files over S3. A project whose ``object_store`` block names a store
on another protocol gets the same catalogues with the S3 settings swapped for
that protocol's, so Trino reads and writes the store natively. Values come
from the container's environment, which the stack fills from the bound
``object_store`` role; nothing here names a provider.

A protocol Trino has no settings for is refused when the stack is generated,
never left to fail inside the container.
"""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING, Any

from phlo.config.object_store import configured_protocol
from phlo.config.tls import project_tls_enabled

if TYPE_CHECKING:
    from collections.abc import Mapping

CATALOGS = ("iceberg.properties", "iceberg_dev.properties", "delta.properties")
_S3_PREFIXES = ("fs.native-s3.", "fs.s3.", "s3.")
_ENVIRONMENT = object()


def filesystem_properties(protocol: str, endpoint: Any = _ENVIRONMENT) -> dict[str, str]:
    """Trino's file system settings for ``protocol``; ValueError when Trino has none.

    Without ``endpoint`` the settings read it from the container environment
    (``${ENV:...}``), as the catalogue files do; a catalogue created at run time
    (``CREATE CATALOG``) passes the value itself.
    """
    if protocol == "gs":
        return {
            "fs.gcs.enabled": "true",
            "gcs.endpoint": "${ENV:GCS_ENDPOINT}" if endpoint is _ENVIRONMENT else str(endpoint),
            # Application default credentials: the service account key the
            # stack mounts (GOOGLE_APPLICATION_CREDENTIALS), or none at all for
            # an emulator or a public bucket.
            "gcs.auth-type": "APPLICATION_DEFAULT",
        }
    if protocol == "abfss":
        # Azure Data Lake Storage, signed with the storage account's shared key.
        # Trino reaches https://<account>.dfs.<suffix> for the location's
        # account; the suffix (core.windows.net, or a sovereign cloud's) comes
        # from the blob endpoint https://<account>.blob.<suffix>.
        suffix = (
            "${ENV:AZURE_ENDPOINT_SUFFIX}"
            if endpoint is _ENVIRONMENT
            else str(endpoint).split(".blob.", 1)[-1].rstrip("/")
        )
        return {
            "fs.azure.enabled": "true",
            "azure.auth-type": "ACCESS_KEY",
            # The Trino entrypoint reads the key from the file the stack mounts.
            "azure.access-key": "${ENV:AZURE_STORAGE_ACCOUNT_KEY}",
            "azure.endpoint": suffix,
        }
    if protocol == "s3":
        return {}
    raise ValueError(
        f"Trino cannot read a {protocol}:// object store (it reads s3://, gs://, abfss://)"
    )


def filesystem_lines(protocol: str) -> tuple[str, ...]:
    """The settings as catalogue file lines; empty for S3, which the bundled files carry."""
    return tuple(f"{key}={value}" for key, value in filesystem_properties(protocol).items())


def with_filesystem(text: str, protocol: str) -> str:
    """Return catalogue properties with the S3 file system settings swapped for ``protocol``'s."""
    lines = [line for line in text.splitlines() if not line.startswith(_S3_PREFIXES)]
    return "\n".join([*lines, *filesystem_lines(protocol)]) + "\n"


def generate_catalog_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """The catalogue files for the project's object store; nothing for an S3 store."""
    protocol = configured_protocol(project_config)
    if not filesystem_lines(protocol):
        return {}
    base = "tls/catalog" if project_tls_enabled(project_config) else "catalog"
    return {
        f"trino/catalog/{name}": with_filesystem(
            files("phlo_trino").joinpath(f"{base}/{name}").read_text(encoding="utf-8"), protocol
        )
        for name in CATALOGS
    }
