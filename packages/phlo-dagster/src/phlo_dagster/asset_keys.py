"""How phlo's asset keys are written as Dagster's."""

from __future__ import annotations

import dagster as dg


def asset_key_from_string(key: str) -> dg.AssetKey:
    """Convert a dotted asset key string into a Dagster asset key."""
    if "." in key:
        return dg.AssetKey(key.split("."))
    return dg.AssetKey([key])
