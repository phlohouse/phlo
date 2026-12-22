"""Iceberg settings configuration.

This module provides configuration management for Iceberg connections,
including warehouse paths, S3 storage settings, and Nessie catalog endpoints.

Settings are loaded from environment variables and ``.phlo/.env`` files,
following Phlo's standard configuration pattern.

Configuration precedence:
    1. Environment variables (``PHLO_ICEBERG_*``)
    2. ``.phlo/.env.local`` (local overrides)
    3. ``.phlo/.env`` (project defaults)
    4. Default values defined in this module

Example:
    Basic settings usage::

        from phlo_iceberg.settings import get_settings

        settings = get_settings()
        print(f"Warehouse: {settings.iceberg_warehouse_path}")
        print(f"Default branch: {settings.iceberg_default_ref}")

        # Get catalog config for PyIceberg
        catalog_config = settings.get_pyiceberg_catalog_config(ref="main")

    Environment variables::

        export PHLO_ICEBERG_WAREHOUSE_PATH=s3://my-bucket/warehouse
        export PHLO_ICEBERG_DEFAULT_REF=main
        export PHLO_ICEBERG_S3_ACCESS_KEY=mykey
        export PHLO_ICEBERG_S3_SECRET_KEY=mysecret

Package configuration boundary, building on phlo.config.base, phlo.config.cache,
and phlo.config.network; consumed through get_settings() rather than imported widely.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_url as _resolve_service_url
from phlo.config.secrets import require_secret
from phlo.config.tls import ca_file, tls_enabled
from pydantic import AliasChoices, Field

from phlo_iceberg.compatibility import validate_pyiceberg_rest_catalog_config

_STACK_HOSTS = frozenset({"minio", "nessie", "localhost", "127.0.0.1"})


def _stack_url_scheme(url: str) -> str:
    """Use https for a URL that points into the stack when internal TLS is on.

    Endpoints of other hosts are the operator's choice and are left untouched.
    """
    if not tls_enabled() or not url.startswith("http://"):
        return url
    host = urlsplit(url).hostname
    return "https://" + url.removeprefix("http://") if host in _STACK_HOSTS else url


class IcebergSettings(BaseConfig):
    """Iceberg catalog and storage configuration for connecting via the
    Nessie REST catalog and S3-compatible storage (MinIO).

    Defaults: warehouse path ``s3://lake/warehouse``, staging path
    ``s3://lake/stage``, default namespace ``raw``, default ref ``main``,
    S3 endpoint ``http://minio:10001`` with access key ``minio`` in region
    ``us-east-1``, and catalog URI
    ``http://nessie:19120/iceberg``. Each value can be overridden through
    environment variables (``PHLO_ICEBERG_*`` aliases, plus standard AWS
    variables for S3 credentials and region).

    Example:
        Configure via environment::

            export PHLO_ICEBERG_WAREHOUSE_PATH=s3://production/warehouse
            export PHLO_ICEBERG_CATALOG_URI=http://nessie.prod:19120/iceberg
            export PHLO_ICEBERG_S3_ACCESS_KEY=prod-key
            export PHLO_ICEBERG_S3_SECRET_KEY=prod-secret

        Access in code::

            from phlo_iceberg.settings import get_settings

            settings = get_settings()
            config = settings.get_pyiceberg_catalog_config(ref="main")
            catalog = load_catalog(**config)

    """

    iceberg_warehouse_path: str = Field(
        default="s3://lake/warehouse",
        validation_alias=AliasChoices(
            "iceberg_warehouse_path", "PHLO_ICEBERG_WAREHOUSE_PATH", "ICEBERG_WAREHOUSE_PATH"
        ),
        description="S3 path for Iceberg warehouse",
    )
    iceberg_staging_path: str = Field(
        default="s3://lake/stage", description="S3 path for staging parquet files"
    )
    iceberg_default_namespace: str = Field(
        default="raw", description="Default namespace/schema for Iceberg tables"
    )
    iceberg_default_ref: str = Field(
        default="main", description="Default catalog ref/branch for Iceberg operations"
    )
    iceberg_s3_endpoint: str = Field(
        default="http://minio:10001",
        validation_alias=AliasChoices(
            "iceberg_s3_endpoint", "PHLO_ICEBERG_S3_ENDPOINT", "ICEBERG_S3_ENDPOINT"
        ),
        description="S3 endpoint URL for Iceberg I/O",
    )
    iceberg_s3_access_key: str = Field(
        default="minio",
        validation_alias=AliasChoices(
            "iceberg_s3_access_key",
            "PHLO_ICEBERG_S3_ACCESS_KEY",
            "ICEBERG_S3_ACCESS_KEY",
            # The s3 object store provider's project secret, so host-side
            # commands reach the project's bucket with its own credentials.
            "S3_ACCESS_KEY_ID",
            "AWS_ACCESS_KEY_ID",
            "MINIO_ROOT_USER",
        ),
        description="S3 access key for Iceberg I/O",
    )
    iceberg_s3_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices(
            "iceberg_s3_secret_key",
            "PHLO_ICEBERG_S3_SECRET_KEY",
            "ICEBERG_S3_SECRET_KEY",
            "S3_SECRET_ACCESS_KEY",
            "AWS_SECRET_ACCESS_KEY",
            # The bundled object store's generated credential, so host-side
            # commands work in a project without extra configuration.
            "MINIO_ROOT_PASSWORD",
        ),
        description="S3 secret key for Iceberg I/O",
    )
    iceberg_s3_region: str = Field(
        default="us-east-1",
        validation_alias=AliasChoices(
            "iceberg_s3_region",
            "PHLO_ICEBERG_S3_REGION",
            "ICEBERG_S3_REGION",
        ),
        # A shell's AWS_REGION belongs to whatever else it talks to; the
        # project's bucket region comes from its object store.
        description="S3 region for Iceberg I/O (default: the object store's region)",
    )
    iceberg_s3_path_style: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "iceberg_s3_path_style", "PHLO_ICEBERG_S3_PATH_STYLE", "S3_PATH_STYLE_ACCESS"
        ),
        description="Address the object store with path-style requests (bucket in the path)",
    )
    iceberg_catalog_uri: str = Field(
        default="http://nessie:19120/iceberg",
        validation_alias=AliasChoices(
            "iceberg_catalog_uri", "PHLO_ICEBERG_CATALOG_URI", "ICEBERG_CATALOG_URI"
        ),
        description="Iceberg REST catalog endpoint base URI",
    )

    def _storage_value(self, field: str, value_from_store: Any) -> Any:
        """Return ``field`` when it was set, else what the project's object store says.

        Settings set from the environment (a generated container) or by the
        caller win; otherwise the selected object store's addressing applies, so
        a project whose bucket lives elsewhere needs no Iceberg settings of its own.
        """
        if field in self.model_fields_set:
            return getattr(self, field)
        return value_from_store

    def object_store(self) -> Any:
        """Return the effective addressing of the object store Iceberg files live in."""
        from phlo.plugins.object_store import object_store_addressing

        return object_store_addressing()

    @property
    def warehouse_path(self) -> str:
        """Where Iceberg table data lives."""
        return self._storage_value("iceberg_warehouse_path", self.object_store().warehouse)

    @property
    def staging_path(self) -> str:
        """Where parquet files are staged before a commit."""
        return self._storage_value("iceberg_staging_path", self.object_store().stage)

    @property
    def s3_endpoint(self) -> str:
        """Object store endpoint URL, reachable from this process."""
        return self._storage_value("iceberg_s3_endpoint", self.object_store().endpoint)

    @property
    def s3_region(self) -> str:
        """Object store region."""
        return self._storage_value("iceberg_s3_region", self.object_store().region)

    @property
    def s3_path_style(self) -> bool:
        """Whether requests put the bucket in the path (MinIO) or the host name (AWS)."""
        return self._storage_value("iceberg_s3_path_style", self.object_store().path_style)

    def get_iceberg_warehouse_for_branch(self, branch: str = "main") -> str:
        """Return the warehouse path for a Nessie branch.

        All branches currently share the same warehouse path; future versions may
        support branch-specific locations.

        Example:
            Get warehouse path::

                settings = get_settings()
                path = settings.get_iceberg_warehouse_for_branch("main")
                print(f"Warehouse: {path}")  # s3://lake/warehouse

        """
        return self.warehouse_path

    def get_pyiceberg_catalog_config(self, ref: str = "main") -> dict:
        """Build PyIceberg REST catalog configuration suitable for passing to
        ``pyiceberg.catalog.load_catalog()``.

        Resolves service URLs dynamically based on environment configuration and
        returns a dict with keys ``type`` (always "rest"), ``uri`` (full catalog URI
        including the ``ref`` path), ``warehouse`` (the Nessie warehouse identifier),
        ``s3.endpoint``, ``s3.access-key-id``, ``s3.secret-access-key``,
        ``s3.path-style-access`` (always "true" for MinIO compatibility), and
        ``s3.region``.

        Example:
            Configure PyIceberg catalog::

                from pyiceberg.catalog import load_catalog
                from phlo_iceberg.settings import get_settings

                settings = get_settings()
                config = settings.get_pyiceberg_catalog_config(ref="dev")
                catalog = load_catalog("dev_catalog", **config)

                # Now use catalog
                tables = catalog.list_tables("raw")

        """
        from phlo.plugins.object_store import project_credentials

        catalog_uri = _stack_url_scheme(
            _resolve_service_url(self.iceberg_catalog_uri, port_env_var="NESSIE_PORT")
        )
        clients = self.object_store_clients()
        if clients is not None:
            # A store that is not S3 (Google Cloud Storage, say) configures
            # PyIceberg's file access itself.
            store_config: dict[str, Any] = {
                "type": "rest",
                "uri": f"{catalog_uri}/{ref}",
                "warehouse": "warehouse",
                **clients.pyiceberg_properties(),
            }
            if tls_enabled() and (bundle := ca_file()):
                store_config["ssl"] = {"cabundle": bundle}
            return store_config
        s3_endpoint = _stack_url_scheme(
            _resolve_service_url(self.s3_endpoint, port_env_var="MINIO_API_PORT")
        )
        access_key, secret_key = project_credentials(
            self.iceberg_s3_access_key, self.iceberg_s3_secret_key
        )
        config: dict[str, Any] = {
            "type": "rest",
            "uri": f"{catalog_uri}/{ref}",
            # Nessie's REST catalog uses its configured warehouse identifier here;
            # the physical S3 location remains iceberg_warehouse_path for storage.
            "warehouse": "warehouse",
            "s3.endpoint": s3_endpoint,
            "s3.access-key-id": access_key,
            "s3.secret-access-key": require_secret(secret_key, "ICEBERG_S3_SECRET_KEY"),
            "s3.path-style-access": "true" if self.s3_path_style else "false",
            "s3.region": self.s3_region,
        }
        if tls_enabled() and (bundle := ca_file()):
            # PyIceberg verifies the REST catalog against this bundle.
            config["ssl"] = {"cabundle": bundle}
        validate_pyiceberg_rest_catalog_config(config)
        return config

    def object_store_clients(self) -> Any:
        """The object store's own client configuration, or None for an S3 store.

        The warehouse's URL decides: an ``s3://`` warehouse is reached with the
        S3 settings here, anything else through its provider.
        """
        from phlo.plugins.object_store import object_store_clients

        if urlsplit(self.warehouse_path).scheme in {"s3", "s3a", "s3n", ""}:
            return None
        return object_store_clients(self.object_store())

    def to_sling_connection(self) -> dict[str, Any]:
        """Return a Sling-compatible Iceberg REST catalog connection dict.

        Sling's Iceberg connection reaches table files over S3 only, so a store
        on another protocol has none; Sling runs then stage their rows and phlo
        commits them (see phlo_sling.staged).
        """
        if self.object_store_clients() is not None:
            return {}
        config = self.get_pyiceberg_catalog_config(self.iceberg_default_ref)
        return {
            "type": "iceberg",
            "catalog_type": "rest",
            "rest_uri": config["uri"],
            "rest_warehouse": config["warehouse"],
            "s3_endpoint": config["s3.endpoint"],
            "s3_access_key_id": config["s3.access-key-id"],
            "s3_secret_access_key": config["s3.secret-access-key"],
            "s3_region": config["s3.region"],
            "schema": self.iceberg_default_namespace,
        }


@project_root_cached
def get_settings(project_root: Path) -> IcebergSettings:
    """Get cached Iceberg settings for the selected project root.

    Settings are cached per resolved project root, with up to 16 entries, to avoid
    repeatedly loading and parsing configuration; calls for the same root return the
    same instance. Call ``get_settings.cache_clear()`` to force a reload after
    configuration changes.

    Example:
        Get settings::

            from phlo_iceberg.settings import get_settings

            settings = get_settings()
            print(f"Warehouse: {settings.iceberg_warehouse_path}")
            print(f"Default namespace: {settings.iceberg_default_namespace}")

    """
    return IcebergSettings()
