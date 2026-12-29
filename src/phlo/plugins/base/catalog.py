"""Catalogue plugin classes.

This module defines plugin types for catalogue configuration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from phlo.plugins.base.plugin import Plugin


class CatalogPlugin(Plugin, ABC):
    """Base class for engine-agnostic catalogue plugins.

    Catalogue plugins define logical catalogue configuration that engine adapters
    serialize into their native formats (files or programmatic config).

    Example:
        ```python
        class ExampleCatalogPlugin(CatalogPlugin):
            @property
            def metadata(self) -> PluginMetadata:
                return PluginMetadata(
                    name="example",
                    version="1.0.0",
                    description="Example catalogue plugin",
                )

            @property
            def targets(self) -> list[str]:
                return ["engine-a", "engine-b"]

            @property
            def catalog_name(self) -> str:
                return "example"

            def get_properties(self) -> dict[str, str]:
                return {
                    "catalog.type": "example",
                    "catalog.uri": "http://catalog:1234",
                }
        ```

    """

    @property
    @abstractmethod
    def targets(self) -> list[str]:
        """Return engine identifiers that can consume this catalogue.

        Examples: ["trino"], ["spark"], ["trino", "spark"].
        """

    @property
    @abstractmethod
    def catalog_name(self) -> str:
        """Return the catalogue identifier used by the engine."""

    @abstractmethod
    def get_properties(self) -> dict[str, Any]:
        """Return catalogue configuration as a key-to-value dictionary."""

    def supports_target(self, target: str) -> bool:
        """Return True if the catalogue supports the requested engine target."""
        return target in self.targets
