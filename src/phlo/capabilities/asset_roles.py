"""Roles and abilities that assets declare, read the same way for every engine.

Ingestion and transform plugins state what an asset is and what it can do
through its tags. Shared code (schema contracts, the API, the CLI) reads only
these declarations and never asks which engine or tool built the asset, so a
new ingestion or transform plugin works everywhere once it sets them.

Declarations:

- ``asset_type``: the asset's stage, ``"ingestion"`` or ``"transform"``
  (core also uses ``"publish"`` and ``"observe"``).
- ``phlo/full_refresh``: ``"supported"`` when the asset can replace its whole
  table on request (a ``phlo/full_refresh_asset`` run tag naming it).
- ``phlo/private_run``: ``"supported"`` when the asset reads and writes only the
  ref its run names, so it can run on a private copy of the lake.

An asset whose rows have a key lists its columns in
``metadata["phlo/unique_key"]``. One whose columns are promised to its readers has
them, each with its type, in ``metadata["phlo/contract"]``.

Ingestion assets name the tables they land in ``metadata["table_name"]`` (one
table) or ``metadata["output_tables"]`` (several).

An asset that writes a table names it, with its schema, in
``metadata["phlo/relation"]``, or in ``metadata["output_tables"]`` when it writes
several. Assets that read the table then run after it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

ASSET_TYPE_TAG = "asset_type"
INGESTION = "ingestion"
TRANSFORM = "transform"
FULL_REFRESH_TAG = "phlo/full_refresh"
PRIVATE_RUN_TAG = "phlo/private_run"
# Says that nobody wrote the asset's description: its package made one up.
DESCRIPTION_TAG = "phlo/description"
GENERATED = "generated"
UNIQUE_KEY_METADATA = "phlo/unique_key"
CONTRACT_METADATA = "phlo/contract"
SUPPORTED = "supported"
# Written by the registry: each table an asset reads, with the assets that write it.
READS_METADATA = "phlo/reads"
# Keys an asset depends on that its own package does not provide.
EXTERNAL_DEPS_METADATA_KEY = "phlo/external_deps"


def _declared(asset: Any, key: str) -> str | None:
    """Return a declaration from the asset's tags, falling back to its metadata."""
    for source in (getattr(asset, "tags", None), getattr(asset, "metadata", None)):
        if isinstance(source, Mapping):
            value = source.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def asset_type(asset: Any) -> str | None:
    """Return the stage an asset declares, or None when it declares none."""
    return _declared(asset, ASSET_TYPE_TAG)


def is_ingestion(asset: Any) -> bool:
    """Return whether the asset declares itself an ingestion asset."""
    return asset_type(asset) == INGESTION


def is_transform(asset: Any) -> bool:
    """Return whether the asset declares itself a transform asset."""
    return asset_type(asset) == TRANSFORM


def supports_full_refresh(asset: Any) -> bool:
    """Return whether the asset declares it can replace its whole table."""
    return _declared(asset, FULL_REFRESH_TAG) == SUPPORTED


def supports_private_run(asset: Any) -> bool:
    """Return whether the asset declares it reads and writes only its run's ref."""
    return _declared(asset, PRIVATE_RUN_TAG) == SUPPORTED


def unique_key(asset: Any) -> list[str]:
    """Return the columns that identify one row of the asset's table, when declared."""
    metadata = getattr(asset, "metadata", None)
    value = metadata.get(UNIQUE_KEY_METADATA) if isinstance(metadata, Mapping) else None
    if isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
        return list(value)
    return []


def promised_columns(asset: Any) -> dict[str, str | None] | None:
    """Return the columns that the asset's contract promises, or None without a contract.

    A type is None where the contract does not name one.
    """
    metadata = getattr(asset, "metadata", None)
    columns = metadata.get(CONTRACT_METADATA) if isinstance(metadata, Mapping) else None
    if not isinstance(columns, Mapping):
        return None
    return {str(name): str(kind) if kind else None for name, kind in columns.items()}


def landed_tables(asset: Any) -> list[str]:
    """Return the tables an ingestion asset declares it lands, in declared order."""
    metadata = getattr(asset, "metadata", None)
    if not isinstance(metadata, Mapping):
        return []
    tables: list[str] = []
    table_name = metadata.get("table_name")
    if isinstance(table_name, str) and table_name:
        tables.append(table_name)
    output_tables = metadata.get("output_tables")
    if isinstance(output_tables, (list, tuple)):
        tables.extend(table for table in output_tables if isinstance(table, str) and table)
    return list(dict.fromkeys(tables))


def written_tables(asset: Any) -> list[str]:
    """Return the tables an asset declares it writes, in declared order."""
    metadata = getattr(asset, "metadata", None)
    if not isinstance(metadata, Mapping):
        return []
    several = metadata.get("output_tables")
    names = [
        metadata.get("phlo/relation"),
        *(several if isinstance(several, (list, tuple)) else ()),
        metadata.get("rejected_rows_table"),
    ]
    return list(dict.fromkeys(name for name in names if isinstance(name, str) and name))


def tag_list_declares(tags: Iterable[Any] | None, key: str, value: str) -> bool:
    """Return whether a ``[{"key": ..., "value": ...}]`` tag list (as orchestrator
    APIs return it) carries ``key`` set to ``value``."""
    return any(
        isinstance(tag, Mapping) and tag.get("key") == key and tag.get("value") == value
        for tag in tags or ()
    )


__all__ = [
    "ASSET_TYPE_TAG",
    "CONTRACT_METADATA",
    "DESCRIPTION_TAG",
    "EXTERNAL_DEPS_METADATA_KEY",
    "FULL_REFRESH_TAG",
    "GENERATED",
    "INGESTION",
    "PRIVATE_RUN_TAG",
    "READS_METADATA",
    "SUPPORTED",
    "TRANSFORM",
    "UNIQUE_KEY_METADATA",
    "asset_type",
    "is_ingestion",
    "is_transform",
    "landed_tables",
    "promised_columns",
    "supports_full_refresh",
    "supports_private_run",
    "tag_list_declares",
    "unique_key",
    "written_tables",
]
