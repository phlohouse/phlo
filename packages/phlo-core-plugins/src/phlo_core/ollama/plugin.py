"""Registers Ollama as a service and as a model server."""

from __future__ import annotations

from phlo.capabilities import ModelServerSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

OllamaServicePlugin = service_plugin_class(
    "OllamaServicePlugin",
    name="ollama",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Runs a language model on this computer",
    author="Phlo Team",
    tags=["ai"],
    service_definition_package="phlo_core.ollama",
)


class OllamaResourceProvider(ResourceProviderPlugin):
    """What ``phlo assistant use here`` sets a model up with."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="ollama",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Gets and runs language models on this computer with Ollama",
            tags=["ai"],
        )

    def get_resources(self) -> list:
        return []

    def get_model_servers(self) -> list[ModelServerSpec]:
        from phlo_core.ollama.server import Ollama

        return [ModelServerSpec(name="ollama", provider=Ollama())]
