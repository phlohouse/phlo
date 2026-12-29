"""Nessie as ``phlo connect`` endpoints: its Iceberg REST catalogues.

Engines outside the stack (DuckDB, PyIceberg, Spark, Snowflake, Databricks) read
the lakehouse's Iceberg tables through a catalogue. The table files stay in the
object store, which its own endpoint describes; a recipe combines the two.

There are two catalogues. The main one (``nessie``) is the stack's own: it can
change every table and gives clients the object store's internal address. The
opt-in read-only one (``nessie-reader``, ``phlo connect --catalog on``) allows
only reads and gives the address the object store publishes on the host, which
engines that follow the catalogue's storage address need.
"""

from __future__ import annotations

from collections.abc import Mapping

from phlo.config.project import configured_role_providers
from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint
from phlo.connect.context import expand

SERVICE = "nessie"
READER_SERVICE = "nessie-reader"
CONTAINER_PORT = 19120
WAREHOUSE = "warehouse"
_LOCATION = "nessie.catalog.warehouses.warehouse.location"

_OPEN = (
    "This catalogue has no sign-in: any tool that reaches it can create, change and drop "
    "tables. Tools also need the object store's keys to read table files."
)
_HOW_SIGN_IN = (
    "Nessie sign-in is opt-in: set NESSIE_OIDC_ENABLED, NESSIE_OIDC_SERVER_URL and "
    "NESSIE_OIDC_CLIENT_ID for your identity provider, and NESSIE_AUTHZ_ENABLED for rules."
)
_HOW_READER = (
    "For a read-only catalogue that also gives tools a storage address they can reach "
    "(Spark, Databricks and PyIceberg need one), run phlo connect --catalog on."
)
_READER_FILES = (
    "Tools cannot change tables through this catalogue, but they read table files with the "
    "object store's own keys, which can change files directly."
)


def _flag(env: Mapping[str, str], name: str) -> bool:
    return env.get(name, "false").strip().lower() == "true"


def _location(context: ConnectContext, service: str) -> str | None:
    """Where the warehouse keeps table files, as the generated stack sets it."""
    environment = context.services.get(service, {}).get("environment")
    value = environment.get(_LOCATION) if isinstance(environment, Mapping) else None
    return expand(value, context.env) if isinstance(value, str) and value else None


def _token_hint(context: ConnectContext) -> str:
    server = context.env.get("NESSIE_OIDC_SERVER_URL") or "your identity provider"
    return f"Get a bearer token for the catalogue from {server}."


def _endpoint(
    context: ConnectContext,
    *,
    service: str,
    title: str,
    credential: ConnectCredential,
    storage_address: str,
    warnings: tuple[str, ...],
    hints: tuple[str, ...],
) -> ConnectEndpoint | None:
    if not context.has_service(service):
        return None
    published = context.published_port(service, CONTAINER_PORT)
    if published is None:
        return None
    scheme = "https" if context.tls else "http"
    return ConnectEndpoint(
        name=service,
        protocol="iceberg_rest",
        title=title,
        url=f"{scheme}://{context.host}:{published.port}/iceberg/",
        credential=credential,
        host=context.host,
        port=published.port,
        tls=context.tls,
        properties={
            "warehouse": WAREHOUSE,
            **({"location": location} if (location := _location(context, service)) else {}),
            "storage_address": storage_address,
        },
        ca_file=context.ca_file,
        warnings=warnings,
        hints=hints,
    )


class NessieConnectEndpoint:
    """Describe the stack's own Iceberg REST catalogue for tools outside the stack."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        signed_in = _flag(context.env, "NESSIE_OIDC_ENABLED")
        if signed_in:
            access = "read" if _flag(context.env, "NESSIE_AUTHZ_ENABLED") else "write"
            credential = ConnectCredential(sign_in="token", access=access)
            warnings: tuple[str, ...] = ()
            hints: tuple[str, ...] = (_token_hint(context),)
        else:
            credential = ConnectCredential(sign_in="none", access="write")
            warnings = (_OPEN,)
            hints = (_HOW_SIGN_IN,)
        if not context.has_service(READER_SERVICE):
            hints += (_HOW_READER,)
        return _endpoint(
            context,
            service=SERVICE,
            title="Iceberg REST catalogue",
            credential=credential,
            storage_address="internal",
            warnings=warnings,
            hints=hints,
        )


class NessieReaderConnectEndpoint:
    """Describe the opt-in read-only Iceberg REST catalogue (``connect.catalog``)."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        signed_in = _flag(context.env, "NESSIE_OIDC_ENABLED")
        credential = ConnectCredential(sign_in="token" if signed_in else "none", access="read")
        warnings = [_READER_FILES]
        storage = context.env.get("NESSIE_READER_S3_ENDPOINT", "")
        # A store inside the stack (MinIO, RustFS) is published on this machine, so
        # tools elsewhere need an address on connect.host. A bucket outside the
        # stack (phlo.yaml object_store block) is reached at its own address.
        outside_store = "object_store" in configured_role_providers(context.config)
        if (
            not outside_store
            and context.host not in {"localhost", "127.0.0.1"}
            and context.host not in storage
        ):
            warnings.append(
                f"connect.host is {context.host}, but this catalogue gives tools the object "
                "store at localhost: set NESSIE_READER_S3_ENDPOINT in phlo.yaml env to the "
                "address they reach, then run phlo services init."
            )
        return _endpoint(
            context,
            service=READER_SERVICE,
            title="Read-only Iceberg REST catalogue",
            credential=credential,
            storage_address="published",
            warnings=tuple(warnings),
            hints=(_token_hint(context),) if signed_in else (),
        )
