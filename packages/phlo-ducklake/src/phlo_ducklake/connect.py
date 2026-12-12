"""DuckLake as a ``phlo connect`` endpoint: the catalogue DuckDB attaches.

A DuckLake is files (a catalogue database and Parquet data), so a tool on a
machine that can read them attaches the lake directly. Access is whatever the
file system allows; the recipes attach it read-only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import cast

from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint
from phlo_ducklake.settings import DuckLakeSettings

_FILES = (
    "Access to a DuckLake is access to its files: anyone who can read them can read every "
    "table, and READ_ONLY is the tool's own promise."
)
_SINGLE = "A duckdb catalogue file opens in one process at a time: stop the stack's writers first."
_PASSWORD = re.compile(r"(password=)\S+", re.IGNORECASE)


def _uses_ducklake(config: Mapping[str, object]) -> bool:
    capabilities = config.get("capabilities")
    if not isinstance(capabilities, Mapping):
        return False
    defaults = cast(Mapping[str, object], capabilities).get("defaults")
    if not isinstance(defaults, Mapping):
        return False
    return cast(Mapping[str, object], defaults).get("table_store") == "ducklake"


class DuckLakeConnectEndpoint:
    """Describe the project's DuckLake for tools outside the stack."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        if not _uses_ducklake(context.config):
            return None
        settings = DuckLakeSettings(
            ducklake_catalog=context.env.get("DUCKLAKE_CATALOG", ""),
            ducklake_data_path=context.env.get("DUCKLAKE_DATA_PATH", ""),
            ducklake_catalog_name=context.env.get("DUCKLAKE_CATALOG_NAME") or "lake",
        )
        settings._lake_root = context.project_root
        backend, location = settings.catalog()
        warnings = [_FILES]
        if backend in {"sqlite", "duckdb"}:
            location = context.display_path(location)
            if backend == "duckdb":
                warnings.append(_SINGLE)
        else:
            location = _PASSWORD.sub(r"\1***", location)
        data_path = settings.data_path()
        if "://" not in data_path:
            data_path = context.display_path(data_path.rstrip("/")) + "/"
        return ConnectEndpoint(
            name="ducklake",
            protocol="ducklake",
            title="DuckLake catalogue",
            url=f"ducklake:{backend}:{location}",
            credential=ConnectCredential(sign_in="file", access="read"),
            properties={
                "data_path": data_path,
                "catalog_name": settings.ducklake_catalog_name,
                "backend": backend,
            },
            warnings=tuple(warnings),
        )
