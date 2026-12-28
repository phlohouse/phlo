"""Registers Tailscale as a private network."""

from __future__ import annotations

from phlo.capabilities import PrivateNetworkSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin


class TailscaleResourceProvider(ResourceProviderPlugin):
    """What ``phlo share on tailscale`` uses."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="tailscale",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Opens Observatory to the people in your Tailscale network",
            tags=["security"],
        )

    def get_resources(self) -> list:
        return []

    def get_private_networks(self) -> list[PrivateNetworkSpec]:
        from phlo_core.tailscale.network import Tailscale

        return [PrivateNetworkSpec(name="tailscale", provider=Tailscale())]
