"""Policies that an engine cannot follow when it writes to the destination by itself."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities.asset_roles import ASSET_TYPE_TAG
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from phlo.capabilities.specs import AssetSpec


def refuse_direct_writes(asset: AssetSpec, policy: str) -> None:
    """Refuse ``policy`` for an asset whose engine writes to the destination without phlo."""
    from phlo.plugins.base.ingestion_provider import IngestionProviderPlugin
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    if asset.tags.get(ASSET_TYPE_TAG) != "ingestion":
        return
    provider = asset.tags.get("provider", "")
    discover_plugins(plugin_type="ingestion_provider", auto_register=True)
    engine = get_global_registry().get("ingestion_provider", provider)
    if not isinstance(engine, IngestionProviderPlugin):
        return
    if engine.ingestion_support.can_apply_policies:
        return
    raise PhloConfigError(
        message=(
            f"{asset.key} cannot use {policy}: {provider} writes rows straight to the "
            "destination, so there is nothing to hold"
        ),
        suggestions=[f"Remove {policy} from the table that {asset.key} writes"],
    )
