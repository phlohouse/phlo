"""Which assets write the tables a dbt project declares as sources."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.capabilities.registry import assets_read_through


def named_asset(source: Mapping[str, Any]) -> str | None:
    """Return the asset a source names in ``meta.phlo_asset_key``, if it names one."""
    meta = source.get("meta")
    if not isinstance(meta, Mapping):
        return None
    key = meta.get("phlo_asset_key") or meta.get("asset_key")
    return str(key) if key else None


def source_table(source: Mapping[str, Any]) -> str | None:
    """Return the ``schema.table`` a source reads."""
    schema = source.get("schema")
    table = source.get("identifier") or source.get("name")
    return f"{schema}.{table}" if schema and table else None


def source_asset_keys(source: Mapping[str, Any], key: str) -> list[str]:
    """Return the assets behind a source whose own asset key is ``key``.

    That is the asset it names, or else every asset that declares it writes the
    table. A table nothing in the project writes keeps ``key``.
    """
    table = source_table(source)
    if named_asset(source) or table is None:
        return [key]
    return assets_read_through(table, key)


__all__ = ["named_asset", "source_asset_keys", "source_table"]
