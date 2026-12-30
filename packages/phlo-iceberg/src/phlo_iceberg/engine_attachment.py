"""Let an embedded DuckDB read this store's Iceberg tables through the REST catalogue.

The attachment is built from the same catalogue configuration PyIceberg uses
(``IcebergSettings.get_pyiceberg_catalog_config``), so DuckDB reaches whichever
REST catalogue and object store the project is configured for, with the same
credentials, and nothing extra to set. DuckDB attaches the catalogue read only:
pipelines and dbt keep writing through PyIceberg and the stack's other engine.
Credentials are registered as temporary DuckDB secrets on each connection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

from phlo.capabilities.interfaces import EngineAttachment, EngineFilesystem, EngineSecret

if TYPE_CHECKING:
    from phlo_iceberg.settings import IcebergSettings

# The catalog name DuckDB tables live under, as Trino's catalog is named, so
# ``iceberg.raw.events`` reads the same table on both engines.
CATALOG_ALIAS = "iceberg"
DUCKDB_EXTENSIONS = ("httpfs", "avro", "iceberg")


def _s3_secret(config: dict[str, Any]) -> EngineSecret:
    endpoint = urlsplit(str(config["s3.endpoint"]))
    path_style = str(config.get("s3.path-style-access", "true")).lower() == "true"
    return EngineSecret(
        kind="s3",
        options={
            "key_id": config["s3.access-key-id"],
            "secret": config["s3.secret-access-key"],
            "region": config["s3.region"],
            # DuckDB takes host:port and the scheme as a separate switch.
            "endpoint": endpoint.netloc or endpoint.path,
            "use_ssl": endpoint.scheme == "https",
            "url_style": "path" if path_style else "vhost",
        },
    )


def duckdb_attachment(settings: IcebergSettings, *, ref: str) -> EngineAttachment:
    """Return how DuckDB attaches the Iceberg REST catalogue, read only.

    ``ref`` only locates the catalogue's base URI: DuckDB reads the branch the
    catalogue serves by default, which is the store's ``main``.
    """
    config = settings.get_pyiceberg_catalog_config(ref=ref)
    clients = settings.object_store_clients()
    secrets: tuple[EngineSecret, ...] = ()
    filesystems: tuple[EngineFilesystem, ...] = ()
    if clients is None:
        secrets = (_s3_secret(config),)
    else:
        # DuckDB speaks S3 itself; another store's files are read through the
        # fsspec filesystem its provider names.
        protocol, options = clients.filesystem_options()
        filesystems = (EngineFilesystem(protocol=protocol, options=options),)
    # PyIceberg addresses Nessie as ``<base>/<ref>``; DuckDB takes the base and
    # follows the catalog's own prefix (``<base>/v1/<prefix>/...``), so it reads
    # the catalog's default branch.
    catalog_base = str(config["uri"]).removesuffix(f"/{quote(ref, safe='')}").rstrip("/")
    return EngineAttachment(
        alias=CATALOG_ALIAS,
        path=str(config["warehouse"]),
        options={
            "type": "iceberg",
            "endpoint": catalog_base,
            # The catalog runs without auth in the stack, as PyIceberg uses it;
            # files are read with the project's own object-store credentials.
            "authorization_type": "none",
            "access_delegation_mode": "none",
            "read_only": True,
        },
        extensions=DUCKDB_EXTENSIONS,
        secrets=secrets,
        filesystems=filesystems,
        # The catalog has no ``main`` schema; unqualified names resolve here.
        schema=settings.iceberg_default_namespace,
        locations=(
            f"{catalog_base}/",
            f"{settings.get_iceberg_warehouse_for_branch(ref).rstrip('/')}/",
        ),
    )
