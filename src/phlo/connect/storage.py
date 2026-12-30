"""The ``s3`` endpoint an S3-compatible object store package registers.

Iceberg recipes need the object store as well as the catalogue, because the
engine reads table files itself. The keys are the store's own: they can write
and delete objects, so the endpoint says so.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.connect.model import ConnectCredential, ConnectEndpoint

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext

_KEYS = (
    "These are the object store's own keys: a tool holding them can change and delete "
    "every table file."
)


def object_store_endpoint(
    context: ConnectContext,
    *,
    service: str,
    container_port: int,
    access_key: str,
    secret: str,
    title: str,
    region: str = "us-east-1",
) -> ConnectEndpoint | None:
    """Describe ``service``'s S3 API for tools outside the stack, if it is published."""
    if not context.has_service(service):
        return None
    published = context.published_port(service, container_port)
    if published is None:
        return None
    scheme = "https" if context.tls else "http"
    return ConnectEndpoint(
        name=service,
        protocol="s3",
        title=title,
        url=f"{scheme}://{context.host}:{published.port}",
        credential=ConnectCredential(
            sign_in="access_key", access="write", user=access_key, secret=secret
        ),
        host=context.host,
        port=published.port,
        tls=context.tls,
        properties={"region": region, "path_style": "true"},
        ca_file=context.ca_file,
        warnings=(_KEYS,),
    )


def storage_host(storage: ConnectEndpoint) -> str:
    """The store's address without its scheme, as DuckDB and Snowflake want it."""
    return storage.url.split("://", 1)[-1].rstrip("/")
