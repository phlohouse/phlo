"""Delta Lake settings and configuration management.

This module provides configuration management for Delta Lake storage,
including S3 endpoints, credentials, warehouse paths, and storage options.

Example:
    from phlo_delta.settings import get_settings

    settings = get_settings()
    storage_opts = settings.get_storage_options()

Builds on phlo.config.base, phlo.config.cache, and phlo.config.network URL resolution.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_url
from phlo.config.secrets import require_secret
from pydantic import Field, PrivateAttr


class DeltaSettings(BaseConfig):
    """Delta Lake storage configuration.

    Manages S3 storage paths, endpoints, credentials, and behavior flags for
    Delta Lake operations.

    Example:
        settings = DeltaSettings()
        uri = settings.delta_warehouse_path
        opts = settings.get_storage_options()

    """

    delta_warehouse_path: str = Field(
        default="s3://lake/warehouse/delta", description="S3 path for Delta tables"
    )
    delta_staging_path: str = Field(
        default="s3://lake/stage", description="S3 path for staging parquet files"
    )
    delta_default_namespace: str = Field(
        default="raw", description="Default namespace/schema for Delta tables"
    )
    delta_s3_endpoint: str | None = Field(
        default=None,
        validation_alias="DELTA_S3_ENDPOINT",
        description="S3 endpoint URL for Delta I/O (default: the object store's address)",
    )
    delta_s3_access_key: str = Field(
        default="",
        validation_alias="DELTA_S3_ACCESS_KEY",
        # Unset, the object store's provider supplies its own key.
        description="S3 access key for Delta I/O (default: the object store's own)",
    )
    delta_s3_secret_key: str = Field(
        default="",
        validation_alias="DELTA_S3_SECRET_KEY",
        description="S3 secret key for Delta I/O (default: the object store's own)",
    )
    delta_s3_region: str = Field(
        default="us-east-1",
        validation_alias="DELTA_S3_REGION",
        description="S3 region for Delta I/O (default: the object store's region)",
    )
    delta_s3_allow_unsafe_rename: bool = Field(
        default=True,
        description="Allow unsafe rename for S3 (non-HDFS) backends",
    )

    # Whether the object store takes path-style requests (MinIO) or virtual-hosted
    # ones (AWS); follows the project's object store.
    _path_style: bool = PrivateAttr(default=True)
    _clients: Any = PrivateAttr(default=None)
    # The secret to name when the key is missing: the store's own, if it has one.
    _missing_key_setting: str = PrivateAttr(default="DELTA_S3_SECRET_KEY")

    def model_post_init(self, __context: Any) -> None:
        """Post-initialization hook to resolve S3 endpoint URL.

        Resolves delta_s3_endpoint with the network URL resolver, handling
        port environment variable substitution.
        """
        unset = {
            "delta_warehouse_path",
            "delta_staging_path",
            "delta_s3_endpoint",
            "delta_s3_region",
        } - self.model_fields_set
        if unset:
            # Whatever was not set follows the project's object store, so a
            # project whose bucket lives elsewhere needs no Delta settings.
            from phlo.plugins.object_store import object_store_addressing

            store = object_store_addressing()
            values = {
                "delta_warehouse_path": store.location("warehouse", "delta"),
                "delta_staging_path": store.stage,
                "delta_s3_endpoint": store.endpoint,
                "delta_s3_region": store.region,
            }
            for name in unset:
                object.__setattr__(self, name, values[name])
            self._path_style = store.path_style
            if not str(self.delta_warehouse_path).startswith(("s3://", "s3a://", "/")) and (
                "://" in str(self.delta_warehouse_path)
            ):
                # A store that is not S3 configures delta-rs itself.
                from phlo.plugins.object_store import object_store_clients

                self._clients = object_store_clients(store)
        if self._clients is None and str(self.delta_warehouse_path).startswith(("s3://", "s3a://")):
            # The object store's provider fills the endpoint and keys left unset,
            # at the address this process reaches it, whichever store it is.
            from phlo.plugins.object_store import s3_client_access

            access = s3_client_access(
                endpoint=self.delta_s3_endpoint,
                access_key=self.delta_s3_access_key,
                secret_key=self.delta_s3_secret_key,
                secret_name=self._missing_key_setting,
            )
            object.__setattr__(self, "delta_s3_endpoint", access.endpoint)
            object.__setattr__(self, "delta_s3_access_key", access.access_key)
            object.__setattr__(self, "delta_s3_secret_key", access.secret_key)
            self._missing_key_setting = access.secret_name
        elif self.delta_s3_endpoint:
            object.__setattr__(self, "delta_s3_endpoint", resolve_url(self.delta_s3_endpoint))

    def get_storage_options(self) -> dict[str, str]:
        """Build deltalake storage options dict for S3 access.

        Constructs a dictionary of storage options compatible with the
        deltalake library's S3 I/O operations, containing AWS credentials,
        endpoint URL, region, and safety flags.

        Example:
            settings = DeltaSettings()
            opts = settings.get_storage_options()
            # Returns: {"AWS_ACCESS_KEY_ID": "...", ...}

        """
        if self._clients is not None:
            return self._clients.delta_storage_options()
        opts: dict[str, str] = {
            "AWS_ACCESS_KEY_ID": require_secret(self.delta_s3_access_key, "DELTA_S3_ACCESS_KEY"),
            "AWS_SECRET_ACCESS_KEY": require_secret(
                self.delta_s3_secret_key, self._missing_key_setting
            ),
            "AWS_REGION": self.delta_s3_region,
            "AWS_ALLOW_HTTP": "true",
        }
        if not self._path_style:
            opts["AWS_VIRTUAL_HOSTED_STYLE_REQUEST"] = "true"
        if self.delta_s3_endpoint:
            opts["AWS_ENDPOINT_URL"] = self.delta_s3_endpoint
        if self.delta_s3_allow_unsafe_rename:
            opts["AWS_S3_ALLOW_UNSAFE_RENAME"] = "true"
        return opts

    def to_sling_connection(self) -> dict[str, Any]:
        """Return a Sling-compatible connection dict for this Delta warehouse.

        ``s3://`` warehouses resolve to an ``s3`` connection (bucket split out
        of the root path); local paths keep a ``file`` connection rooted at the
        path. Callers build ``tgt_object`` relative to the bucket.
        """
        root = str(self.delta_warehouse_path)
        if root.startswith("s3://"):
            bucket = root[len("s3://") :].partition("/")[0]
            return {
                "type": "s3",
                "bucket": bucket,
                "endpoint": self.delta_s3_endpoint,
                "access_key": require_secret(self.delta_s3_access_key, "DELTA_S3_ACCESS_KEY"),
                "secret": require_secret(self.delta_s3_secret_key, self._missing_key_setting),
                "region": self.delta_s3_region,
            }
        if "://" in root:
            # Sling has no connection for this store; its runs stage their
            # rows and phlo commits them instead.
            return {}
        return {"type": "file", "root_path": root}


@project_root_cached
def get_settings(project_root: Path) -> DeltaSettings:
    """Get cached Delta Lake settings for the selected project root.

    Settings are cached per resolved project root, with up to 16 entries,
    and reused across the application lifecycle.

    Example:
        settings = get_settings()
        path = settings.delta_warehouse_path

    """
    return DeltaSettings()
