"""Which tables a dbt manifest is about.

Every package that reads a manifest asks here, so that they all name a model by
the table dbt makes of it: its alias, which for a versioned model holds the
version. An ephemeral model is no table; its SQL is part of the models that read it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def node_table(props: Mapping[str, Any]) -> str | None:
    """Return the ``schema.table`` of a model, seed, snapshot or source, or None without one."""
    config = props.get("config")
    if isinstance(config, Mapping) and config.get("materialized") == "ephemeral":
        return None
    schema = props.get("schema")
    # A source has an identifier, everything that dbt builds has an alias.
    table = props.get("identifier") or props.get("alias") or props.get("name")
    return f"{schema}.{table}" if schema and table else None


def tables_read(manifest: Mapping[str, Any], unique_id: str) -> list[str]:
    """Return the tables a node reads, also those it reads through ephemeral models."""
    entries = {**(manifest.get("sources") or {}), **(manifest.get("nodes") or {})}
    found: list[str] = []
    seen = {unique_id}
    pending = _parents(entries.get(unique_id))
    while pending:
        parent = pending.pop(0)
        if parent in seen or parent not in entries:
            continue
        seen.add(parent)
        if table := node_table(entries[parent]):
            found.append(table)
        else:
            pending.extend(_parents(entries[parent]))
    return list(dict.fromkeys(found))


def _parents(props: Mapping[str, Any] | None) -> list[str]:
    return list(((props or {}).get("depends_on") or {}).get("nodes") or ())
