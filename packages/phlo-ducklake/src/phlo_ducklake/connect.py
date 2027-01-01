"""DuckLake as a ``phlo connect`` endpoint: the catalogue DuckDB attaches.

A DuckLake is a catalogue database and Parquet files, so a tool that can read
them opens the lakehouse with a DuckDB of its own. Access is whatever the files, the
bucket's keys and the database allow; the recipes open it read-only. Data in an
S3 bucket is read with the project's keys, which the recipe names but never
prints.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

import duckdb
from phlo.config.env import use_project_root
from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint, secret_ref

from phlo_ducklake.settings import FILE_CATALOGUES, DuckLakeSettings

_FILES = (
    "Tools open the lakehouse's files themselves, so phlo's roles, hidden columns and row rules do "
    "not apply to them: whoever can read the files can read every table. That they only read "
    "is the tool's own promise."
)
_SAME_COMPUTER = (
    "This lakehouse is files in the project's folder, so a tool must run on the same computer."
)
_NOT_YET = "The lakehouse has no tables yet. Load something first: its catalogue appears then."
_SINGLE = "A duckdb catalogue file opens in one process at a time: stop the stack's writers first."
_PASSWORD = re.compile(r"(password=|://[^/@:]+:)('[^']*'|[^\s@]+)", re.IGNORECASE)
_MOTHERDUCK = (
    "The access token opens every database of its MotherDuck account, and can change them. Give "
    "each person a token of their own from MotherDuck."
)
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
    # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
    return cast(Mapping[str, object], defaults).get("table_store") == "ducklake"


_SECRET_FIELDS = frozenset(
    {"s3_access_key_id", "s3_secret_access_key", "ducklake_motherduck_token"}
)


def _settings(context: ConnectContext) -> DuckLakeSettings:
    """The settings the project's own processes use, its secrets included.

    A catalogue address with a password and a bucket's keys are secrets, which
    ``context.env`` leaves out. The recipe names them or hides the password; it
    never prints them. ``context.env`` fills in only what no project file sets.
    """
    with use_project_root(context.project_root):
        stored = DuckLakeSettings()
        given: dict[str, Any] = {
            field: context.env[field.upper()]
            for field in DuckLakeSettings.model_fields
            if field not in stored.model_fields_set | _SECRET_FIELDS
            and context.env.get(field.upper())
        }
        settings = DuckLakeSettings(**given)
    settings._lake_root = context.project_root
    return settings


def _project_database(context: ConnectContext) -> str:
    """Where a tool outside the stack finds the project's PostgreSQL, its password by name."""
    host = context.env.get("POSTGRES_HOST") or "postgres"
    port = context.env.get("POSTGRES_PORT") or "5432"
    if context.has_service(host) and (published := context.published_port(host, 5432)):
        host, port = context.host, str(published.port)
    user = quote(context.env.get("POSTGRES_USER") or "phlo", safe="")
    database = quote(context.env.get("POSTGRES_DB") or "phlo", safe="")
    return f"postgresql://{user}:{secret_ref('POSTGRES_PASSWORD')}@{host}:{port}/{database}"


def _connection_name(context: ConnectContext, *address: str) -> str:
    """The name DuckDB tools save this lakehouse under.

    A person's saved connections are shared by all their projects, so the name
    ends with a mark of this project's own name and its lake's address.
    """
    project = str(context.config.get("name") or "lake")
    readable = re.sub(r"\W+", "_", project, flags=re.ASCII).strip("_").lower() or "lake"
    mark = hashlib.sha256("\n".join((project, *address)).encode()).hexdigest()[:8]
    return f"phlo_{readable}_{mark}"


def _recorded_data_path(catalogue: Path) -> str | None:
    """Where a SQLite catalogue says the files are, or None when it does not say."""
    try:
        connection = sqlite3.connect(f"{catalogue.absolute().as_uri()}?mode=ro", uri=True)
        try:
            row = connection.execute(
                "SELECT value FROM ducklake_metadata WHERE key = 'data_path'"
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    return str(row[0]) if row else None


def _files_moved(catalogue: Path, settings: DuckLakeSettings) -> str | None:
    """What to know when the catalogue still names the files' old place."""
    recorded = _recorded_data_path(catalogue)
    if not recorded or recorded.rstrip("/") == settings.data_path().rstrip("/"):
        return None
    return (
        f"The lakehouse's files moved: its catalogue still names {recorded}. DuckDB, "
        "Python and Tableau find them here, but tools that take only an address "
        "(Power BI, Metabase, DBeaver, JDBC) look there."
    )


def _bucket_access(
    settings: DuckLakeSettings, context: ConnectContext, data_path: str, properties: dict[str, str]
) -> ConnectCredential:
    """How a tool opens the bucket's files; what it needs beside the keys goes in ``properties``."""
    for key, value in settings.s3_addressing().items():
        properties[f"s3_{key}"] = str(value).lower() if isinstance(value, bool) else value
    if settings.ducklake_s3_credential_chain:
        properties["s3_provider"] = "credential_chain"
        return ConnectCredential(sign_in="file", access="read")
    own_keys = bool(
        settings.ducklake_s3_access_key_id
        or settings.ducklake_s3_secret_access_key.get_secret_value()
    )
    if not own_keys and (access := settings.bundled_access(data_path)):
        properties["storage_address"] = "stack"
        return ConnectCredential(
            sign_in="access_key",
            access="write",
            user=access.access_key,
            secret=access.secret_name,
        )
    prefix = "DUCKLAKE_S3_" if own_keys else "S3_"
    properties["s3_key_id_secret"] = f"{prefix}ACCESS_KEY_ID"
    return ConnectCredential(
        sign_in="access_key",
        access="write",
        user=context.env.get("DUCKLAKE_S3_ACCESS_KEY_ID") or context.env.get("S3_ACCESS_KEY_ID"),
        secret=f"{prefix}SECRET_ACCESS_KEY",
    )


class DuckLakeConnectEndpoint:
    """Describe the project's DuckLake for tools outside the stack."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        if not _uses_ducklake(context.config):
            return None
        settings = _settings(context)
        warnings = [_FILES]
        hints: list[str] = []
        catalog_file = ""
        if settings.in_project_database:
            backend, location = "postgres", _project_database(context)
            warnings.append(_DATABASE_USER)
        else:
            backend, location = settings.catalog()
            if backend in FILE_CATALOGUES:
                catalogue = Path(location)
                location = catalog_file = context.display_path(location)
                if not catalogue.is_file():
                    hints.append(_NOT_YET)
                elif backend == "sqlite" and (moved := _files_moved(catalogue, settings)):
                    warnings.append(moved)
            elif backend == "motherduck":
                warnings.append(_MOTHERDUCK)
            else:
                location = _PASSWORD.sub(r"\1***", location)
            # ast-grep-ignore: no-tool-name-check, reason: a kind of catalogue, not the query engine
            if backend == "duckdb":
                warnings.append(_SINGLE)
        data_path = settings.data_path()
        credential = ConnectCredential(sign_in="file", access="read")
        properties = {
            "data_path": data_path,
            "catalog_name": settings.ducklake_catalog_name,
            "backend": backend,
            "connection_name": _connection_name(
                context, location, data_path, settings.metadata_schema() or ""
            ),
            # An older DuckDB refuses the catalogue that this one writes.
            "duckdb_version": ".".join(duckdb.__version__.split(".")[:2]),
        }
        url = f"ducklake:{backend}:{location}"
        if backend == "motherduck":
            url = settings.attach_path()
            properties["motherduck_database"] = location
            properties["motherduck_token_secret"] = "DUCKLAKE_MOTHERDUCK_TOKEN"
        if catalog_file:
            properties["catalog_file"] = catalog_file
        if metadata_schema := settings.metadata_schema():
            properties["metadata_schema"] = metadata_schema
        if "://" not in data_path:
            data_path = context.display_path(data_path.rstrip("/")) + "/"
            properties["data_path"] = data_path
        if catalog_file or "://" not in data_path:
            warnings.insert(0, _SAME_COMPUTER)
        if "://" in data_path:
            credential = _bucket_access(settings, context, data_path, properties)
        return ConnectEndpoint(
            name="ducklake",
            protocol="ducklake",
            title="DuckLake catalogue",
            url=url,
            credential=credential,
            properties=properties,
            warnings=tuple(warnings),
            hints=tuple(hints),
        )
