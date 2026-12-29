"""PyIceberg REST catalogue configuration for Polaris.

Both dlt ingestion and snapshot promotion configure PyIceberg identically:
the writer principal authenticates against Polaris's OAuth2 token endpoint
and reads S3 credentials from the environment (production deployments should
prefer Polaris credential vending over static keys).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from phlo.config.env import load_project_env
from phlo.config.secrets import require_secret

from phlo_polaris.settings import get_settings


def current_snapshot_id(table: Any) -> int | None:
    """Return the table's current snapshot id.

    PyIceberg 0.11 removed ``Table.current_snapshot_id()``; the supported
    path is ``current_snapshot().snapshot_id``.
    """
    snapshot = table.current_snapshot()
    return snapshot.snapshot_id if snapshot is not None else None


def _writer_credential() -> str:
    """Use the same persisted principal credential as the Trino adapter."""
    return get_settings().writer_credential()


def s3_access() -> Any:
    """How this process reaches the object store: Iceberg settings, then the store's own.

    The provider fills what ``ICEBERG_S3_*`` leaves unset, so host-side
    commands work with any S3 store the project runs.
    """
    from phlo.plugins.object_store import s3_client_access

    env = load_project_env()
    return s3_client_access(
        endpoint=env.get("ICEBERG_S3_ENDPOINT"),
        access_key=env.get("ICEBERG_S3_ACCESS_KEY"),
        secret_key=env.get("ICEBERG_S3_SECRET_KEY"),
        secret_name="ICEBERG_S3_SECRET_KEY",
    )


def _pyiceberg_catalog_config() -> dict[str, Any]:
    from phlo.plugins.object_store import object_store_addressing

    settings = get_settings()
    store = object_store_addressing()
    access = s3_access()
    env = load_project_env()
    return {
        "type": "rest",
        "warehouse": settings.polaris_catalog,
        "uri": settings.polaris_rest_catalog_uri(),
        "credential": _writer_credential(),
        "scope": "PRINCIPAL_ROLE:ALL",
        "oauth2-server-uri": settings.oauth_token_uri(),
        "s3.endpoint": access.endpoint,
        "s3.access-key-id": require_secret(access.access_key, "ICEBERG_S3_ACCESS_KEY"),
        "s3.secret-access-key": require_secret(access.secret_key, access.secret_name),
        "s3.path-style-access": "true" if store.path_style else "false",
        "s3.region": env.get("ICEBERG_S3_REGION") or store.region,
    }


@lru_cache(maxsize=4)
def load_pyiceberg_catalog():
    """Load the Polaris-backed PyIceberg REST catalogue."""
    from pyiceberg.catalog import load_catalog

    config = _pyiceberg_catalog_config()
    from phlo.plugins.object_store import keep_client_storage_address

    return keep_client_storage_address(
        load_catalog(name=f"polaris_{config['warehouse']}", **config)
    )
