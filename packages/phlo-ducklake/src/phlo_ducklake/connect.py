"""DuckLake as a ``phlo connect`` endpoint: the catalogue DuckDB attaches.

A DuckLake is files (a catalogue database and Parquet data), so a tool on a
machine that can read them attaches the lake directly. Access is whatever the
file system allows; the recipes attach it read-only. Data in an S3 bucket is
read with the project's keys, which the recipe names but never prints.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import cast
from urllib.parse import quote

from phlo.config.env import use_project_root
from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint, secret_ref

from phlo_ducklake.settings import DuckLakeSettings

_FILES = (
    "Access to a DuckLake is access to its files: anyone who can read them can read every "
    "table, and READ_ONLY is the tool's own promise."
)
_SINGLE = "A duckdb catalogue file opens in one process at a time: stop the stack's writers first."
_PASSWORD = re.compile(r"(password=|://[^/@:]+:)('[^']*'|[^\s@]+)", re.IGNORECASE)


_DATABASE_USER = (
    "The catalogue is opened as the stack's own PostgreSQL user, which can change it and "
    "everything else in that database."
)


def _uses_ducklake(config: Mapping[str, object]) -> bool:
    capabilities = config.get("capabilities")
    if not isinstance(capabilities, Mapping):
        return False
    defaults = cast(Mapping[str, object], capabilities).get("defaults")
    if not isinstance(defaults, Mapping):
        return False
    return cast(Mapping[str, object], defaults).get("table_store") == "ducklake"


def _stored_settings(context: ConnectContext) -> DuckLakeSettings:
    """The project's settings with its secrets, which ``context.env`` leaves out.

    A catalogue address with a password and a bucket's keys belong there. The
    recipe names them or hides the password; it never prints them.
    """
    with use_project_root(context.project_root):
        return DuckLakeSettings()


def _has_own_keys(context: ConnectContext, stored: DuckLakeSettings) -> bool:
    names = ("DUCKLAKE_S3_ACCESS_KEY_ID", "DUCKLAKE_S3_SECRET_ACCESS_KEY")
    return any(name in context.env for name in names) or bool(
        stored.ducklake_s3_access_key_id or stored.ducklake_s3_secret_access_key
    )


def _project_database(context: ConnectContext) -> str:
    """Where a tool outside the stack finds the project's PostgreSQL, its password by name."""
    host = context.env.get("POSTGRES_HOST") or "postgres"
    port = context.env.get("POSTGRES_PORT") or "5432"
    if context.has_service(host) and (published := context.published_port(host, 5432)):
        host, port = context.host, str(published.port)
    user = quote(context.env.get("POSTGRES_USER") or "phlo", safe="")
    database = quote(context.env.get("POSTGRES_DB") or "phlo", safe="")
    return f"postgresql://{user}:{secret_ref('POSTGRES_PASSWORD')}@{host}:{port}/{database}"


class DuckLakeConnectEndpoint:
    """Describe the project's DuckLake for tools outside the stack."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        if not _uses_ducklake(context.config):
            return None
        stored = _stored_settings(context)
        own_keys = _has_own_keys(context, stored)
        settings = DuckLakeSettings(
            ducklake_catalog=context.env.get("DUCKLAKE_CATALOG") or stored.ducklake_catalog,
            ducklake_data_path=context.env.get("DUCKLAKE_DATA_PATH", ""),
            ducklake_catalog_name=context.env.get("DUCKLAKE_CATALOG_NAME") or "lake",
            ducklake_metadata_schema=context.env.get("DUCKLAKE_METADATA_SCHEMA", ""),
            ducklake_s3_endpoint=context.env.get("DUCKLAKE_S3_ENDPOINT", ""),
            ducklake_s3_region=context.env.get("DUCKLAKE_S3_REGION", ""),
            ducklake_s3_url_style=context.env.get("DUCKLAKE_S3_URL_STYLE", ""),
            ducklake_s3_credential_chain=context.env.get("DUCKLAKE_S3_CREDENTIAL_CHAIN", "")
            .strip()
            .lower()
            in {"1", "true", "yes", "on"},
        )
        settings._lake_root = context.project_root
        warnings = [_FILES]
        if settings.in_project_database:
            backend, location = "postgres", _project_database(context)
            warnings.append(_DATABASE_USER)
        else:
            backend, location = settings.catalog()
            if backend in {"sqlite", "duckdb"}:
                location = context.display_path(location)
            else:
                location = _PASSWORD.sub(r"\1***", location)
            if backend == "duckdb":
                warnings.append(_SINGLE)
        data_path = settings.data_path()
        credential = ConnectCredential(sign_in="file", access="read")
        properties = {
            "data_path": data_path,
            "catalog_name": settings.ducklake_catalog_name,
            "backend": backend,
        }
        if metadata_schema := settings.metadata_schema():
            properties["metadata_schema"] = metadata_schema
        if "://" not in data_path:
            data_path = context.display_path(data_path.rstrip("/")) + "/"
            properties["data_path"] = data_path
        else:
            for key, value in settings.s3_addressing().items():
                properties[f"s3_{key}"] = str(value).lower() if isinstance(value, bool) else value
            if settings.ducklake_s3_credential_chain:
                properties["s3_provider"] = "credential_chain"
            elif not own_keys and (access := settings.bundled_access(data_path)):
                properties["storage_address"] = "stack"
                credential = ConnectCredential(
                    sign_in="access_key",
                    access="read",
                    user=access.access_key,
                    secret=access.secret_name,
                )
            else:
                prefix = "DUCKLAKE_S3_" if own_keys else "S3_"
                secret = f"{prefix}SECRET_ACCESS_KEY"
                properties["s3_key_id_secret"] = f"{prefix}ACCESS_KEY_ID"
                credential = ConnectCredential(
                    sign_in="access_key",
                    access="read",
                    user=context.env.get("DUCKLAKE_S3_ACCESS_KEY_ID")
                    or context.env.get("S3_ACCESS_KEY_ID"),
                    secret=secret,
                )
        return ConnectEndpoint(
            name="ducklake",
            protocol="ducklake",
            title="DuckLake catalogue",
            url=f"ducklake:{backend}:{location}",
            credential=credential,
            properties=properties,
            warnings=tuple(warnings),
        )
