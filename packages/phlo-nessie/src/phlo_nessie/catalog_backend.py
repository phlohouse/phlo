"""Nessie-owned PyIceberg catalog helpers.

Builds PyIceberg catalog configuration for the Nessie REST catalog with the
project's object store (S3, or another protocol whose provider configures
PyIceberg itself) and loads cached catalog instances per reference.

Example:
    >>> from phlo_nessie.catalog_backend import load_pyiceberg_catalog
    >>> catalog = load_pyiceberg_catalog(ref="main")

"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from phlo.config.env import load_project_env
from phlo.config.network import resolve_url
from phlo.config.secrets import require_secret
from phlo.config.tls import ca_file
from phlo.logging import get_logger
from phlo.plugins.object_store import object_store_addressing, object_store_clients

from phlo_nessie.settings import get_settings

logger = get_logger(__name__)


def _pyiceberg_catalog_config(ref: str) -> dict[str, Any]:
    """Build the PyIceberg REST-catalog configuration dict connecting to Nessie
    for a given reference.

    Example:
        >>> config = _pyiceberg_catalog_config("main")
        >>> config['type']
        'rest'

    """
    settings = get_settings()
    env = load_project_env()
    store = object_store_addressing()
    clients = object_store_clients(store)
    # PyIceberg verifies the REST catalog against the stack's own CA.
    bundle = ca_file()
    tls: dict[str, Any] = {"ssl": {"cabundle": bundle}} if bundle else {}
    if clients is not None:
        # A store that is not S3 configures PyIceberg's file access itself.
        return {
            "type": "rest",
            "uri": f"{settings.nessie_iceberg_rest_uri()}/{ref}",
            "warehouse": "warehouse",
            **clients.pyiceberg_properties(),
            **tls,
        }
    return {
        "type": "rest",
        "uri": f"{settings.nessie_iceberg_rest_uri()}/{ref}",
        # Nessie REST catalog endpoints expect the configured warehouse identifier,
        # not its physical S3 location.  The local Nessie service names it "warehouse".
        "warehouse": "warehouse",
        "s3.endpoint": resolve_url(
            os.environ.get("ICEBERG_S3_ENDPOINT")
            or os.environ.get("S3_ENDPOINT")
            or store.endpoint,
            port_env_var="MINIO_API_PORT",
        ),
        "s3.access-key-id": env.get("ICEBERG_S3_ACCESS_KEY")
        or env.get("S3_ACCESS_KEY_ID")
        or env.get("MINIO_ROOT_USER", "minio"),
        # Fall back to the bundled object store's generated credential, never a
        # well-known one, so host-side catalog access works in a fresh project.
        "s3.secret-access-key": require_secret(
            env.get("ICEBERG_S3_SECRET_KEY")
            or env.get("S3_SECRET_ACCESS_KEY")
            or env.get("MINIO_ROOT_PASSWORD"),
            "ICEBERG_S3_SECRET_KEY",
        ),
        "s3.path-style-access": "true" if store.path_style else "false",
        "s3.region": os.environ.get("ICEBERG_S3_REGION") or store.region,
        **tls,
    }


@lru_cache(maxsize=16)
def load_pyiceberg_catalog(ref: str = "main"):
    """Load (and cache) the PyIceberg catalog instance for a Nessie reference.

    Raises RuntimeError when PyIceberg is not installed. At most 16 catalogs
    are cached; least recently used entries are evicted.

    Example:
        >>> catalog = load_pyiceberg_catalog("main")
        >>> tables = catalog.list_tables("raw")

    """
    try:
        from pyiceberg.catalog import load_catalog
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "Iceberg catalog support is not installed. Install `phlo-nessie[iceberg-cli]`."
        ) from exc

    logger.debug("nessie_pyiceberg_catalog_load_requested", ref=ref)
    return load_catalog(name=f"iceberg_{ref}", **_pyiceberg_catalog_config(ref))
