"""Registers Fly.io as a place for a project."""

from __future__ import annotations

from phlo.capabilities import ProjectHostSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin


class FlyResourceProvider(ResourceProviderPlugin):
    """What ``phlo host add fly`` makes a machine with."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="fly",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Runs a project on a machine at Fly.io that sleeps between its loads",
            tags=["hosting"],
        )

    def get_resources(self) -> list:
        return []

    def get_project_hosts(self) -> list[ProjectHostSpec]:
        from phlo_core.fly.host import FlyHost

        return [ProjectHostSpec(name="fly", provider=FlyHost())]
