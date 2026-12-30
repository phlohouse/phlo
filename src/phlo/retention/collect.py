"""Gather the configured retention policies: asset declarations plus ``phlo.yaml``.

Ingestion decorators and dbt models record a ``phlo/retention`` entry in their
asset metadata; ``phlo.yaml`` can name tables phlo did not create. Nothing
configured means an empty list, and nothing is ever deleted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloConfigError
from phlo.retention.policy import RETENTION_METADATA_KEY, RetentionPolicy, normalize_retention

if TYPE_CHECKING:
    from pathlib import Path

PROJECT_SOURCE = "phlo.yaml"


@dataclass(frozen=True, slots=True)
class TablePolicy:
    """One table and the retention policy that applies to it."""

    table: str
    policy: RetentionPolicy
    source: str
    asset_key: str | None = None


def policies_from_assets(assets: Iterable[Any]) -> list[TablePolicy]:
    """Read the ``phlo/retention`` metadata entry of each asset spec."""
    found: list[TablePolicy] = []
    for asset in assets:
        metadata = getattr(asset, "metadata", None)
        entry = metadata.get(RETENTION_METADATA_KEY) if isinstance(metadata, Mapping) else None
        if not isinstance(entry, Mapping):
            continue
        policy = normalize_retention(
            {key: entry[key] for key in ("column", "keep", "snapshots", "store") if key in entry}
        )
        if policy is None:
            continue
        key = str(getattr(asset, "key", ""))
        for table in entry.get("tables") or ():
            found.append(TablePolicy(str(table), policy, key, key))
    return found


def policies_from_project(project_root: Path | None = None) -> list[TablePolicy]:
    """Read the ``retention:`` block of ``phlo.yaml`` (table name to policy)."""
    from phlo.config.project import _default_project_root, load_project_model

    model = load_project_model(project_root or _default_project_root())
    found: list[TablePolicy] = []
    for table, rule in model.retention.items():
        policy = normalize_retention(rule.model_dump(exclude_none=True))
        if policy is not None:
            found.append(TablePolicy(table, policy, PROJECT_SOURCE))
    return found


def merge_policies(*groups: Iterable[TablePolicy]) -> list[TablePolicy]:
    """Combine policy lists, keeping the first entry per table (and named store).

    Raises: PhloConfigError when one table has two different policies, rather
    than guessing which one is meant.
    """
    merged: dict[tuple[str | None, str], TablePolicy] = {}
    for group in groups:
        for item in group:
            key = (item.policy.store, item.table)
            existing = merged.get(key)
            if existing is not None and existing.policy != item.policy:
                raise PhloConfigError(
                    message=(
                        f"table {item.table} has two different retention policies "
                        f"({existing.source} and {item.source})"
                    ),
                    suggestions=["Keep a single retention policy per table"],
                )
            merged.setdefault(key, item)
    return list(merged.values())


def collect_policies(project_root: Path | None = None) -> list[TablePolicy]:
    """Return every configured policy; empty when retention is not configured."""
    from phlo.capabilities.registry import get_capability_registry

    return merge_policies(
        policies_from_assets(get_capability_registry().list("asset")),
        policies_from_project(project_root),
    )
