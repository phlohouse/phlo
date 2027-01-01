"""Apache Iceberg compatibility checks for phlo's lakehouse surface.

Validates PyIceberg REST catalogue configuration against the pinned Iceberg
target (currently 1.11). Nessie-backed PyIceberg clients encode the ref in
the REST URI path while Trino uses a prefix property, so prefix-style refs
are rejected here. Violations raise ValueError before any client is built.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

APACHE_ICEBERG_COMPATIBILITY_TARGET = "1.11"
COMPATIBILITY_TARGET = f"apache-iceberg-{APACHE_ICEBERG_COMPATIBILITY_TARGET}"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_pyiceberg_rest_catalog_config(config: Mapping[str, Any]) -> dict[str, Any]:
    """Validate phlo's PyIceberg REST catalogue config for Iceberg 1.11 expectations.

    Nessie-backed PyIceberg clients encode the ref in the REST URI path, for example
    ``http://nessie:19120/iceberg/main``. Trino uses ``iceberg.rest-catalog.prefix``
    for refs instead, so this guard rejects prefix-style properties in PyIceberg config.
    """
    uri = str(config.get("uri", ""))
    path_parts = [part for part in urlparse(uri).path.split("/") if part]

    _require(
        config.get("type") == "rest", "Iceberg 1.11 compatibility requires REST catalogue type"
    )
    # ast-grep-ignore: no-tool-name-check, reason: a part of the path of the catalogue's address
    _require("iceberg" in path_parts, "REST catalogue URI must target Nessie's /iceberg surface")
    _require(
        len(path_parts) > path_parts.index("iceberg") + 1,
        "PyIceberg REST catalogue refs must be encoded in the URI path",
    )
    _require(
        "prefix" not in config and "iceberg.rest-catalog.prefix" not in config,
        "PyIceberg REST catalogue refs must be encoded in the URI path, not prefix properties",
    )
    _require(bool(config.get("warehouse")), "Iceberg REST catalogue config must include warehouse")
    # Path-style requests suit MinIO and most S3-compatible services; Amazon S3
    # itself wants virtual-hosted ones. Either is valid, but it must be stated.
    _require(
        "s3.endpoint" not in config
        or str(config.get("s3.path-style-access", "")).lower() in {"true", "false"},
        "S3 Iceberg storage must say whether requests are path-style (true or false)",
    )

    return {
        "compatible": True,
        "target": COMPATIBILITY_TARGET,
        "checks": [
            "rest-catalog-type",
            "nessie-iceberg-rest-uri",
            "pyiceberg-ref-in-uri",
            "warehouse-configured",
            "s3-addressing-stated",
        ],
    }
