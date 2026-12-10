"""Superset's capabilities: it takes the project's semantic models as datasets.

Loaded through the phlo plugin entry-point mechanism; registers a
``semantic_sink`` so ``phlo semantic publish`` reaches Superset without core
naming it.
"""

from __future__ import annotations

from phlo.capabilities import SemanticSinkSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin


class SupersetResourceProvider(ResourceProviderPlugin):
    """Expose Superset as a semantic sink."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="superset",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Publishes semantic models as Superset datasets",
            tags=["bi", "superset", "semantic"],
        )

    def get_resources(self) -> list:
        return []

    def get_semantic_sinks(self) -> list[SemanticSinkSpec]:
        from phlo_superset.semantic import SupersetSemanticSink

        return [SemanticSinkSpec(name="superset", provider=SupersetSemanticSink())]
