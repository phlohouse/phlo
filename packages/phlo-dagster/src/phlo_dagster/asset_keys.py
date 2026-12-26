"""How phlo's asset keys are written as Dagster's."""

from __future__ import annotations

import dagster as dg

# Metadata of an asset's definition that says by when it should load:
# its freshness_hours as a list, and its cron.
FRESHNESS_METADATA = "phlo/freshness_hours"
CRON_METADATA = "phlo/cron"


def asset_key_from_string(key: str) -> dg.AssetKey:
    """Convert a dotted asset key string into a Dagster asset key."""
    if "." in key:
        return dg.AssetKey(key.split("."))
    return dg.AssetKey([key])
