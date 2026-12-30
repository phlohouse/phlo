"""Observatory extension for Nessie branches UI.

This module provides an Observatory UI extension that adds a "Branches" view
to the phlo observatory interface, allowing users to browse and manage Nessie
branches through a web UI.

The extension serves static assets from the package and registers navigation
items for the branches management page.

Example:
    >>> from phlo_nessie.observatory_plugin import NessieObservatoryExtension
    >>> plugin = NessieObservatoryExtension()
    >>> manifest = plugin.manifest

Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Contributes a branches UI extension to phlo.plugins.observatory.
"""

from __future__ import annotations

from importlib import resources
from typing import TYPE_CHECKING

from phlo.plugins import PluginMetadata
from phlo.plugins.observatory import (
    ObservatoryExtensionCompatibility,
    ObservatoryExtensionManifest,
    ObservatoryExtensionNavItem,
    ObservatoryExtensionPlugin,
    ObservatoryExtensionUI,
)

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

VERSION = "0.1.0"


class NessieObservatoryExtension(ObservatoryExtensionPlugin):
    """Observatory extension metadata for Nessie branches UI."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for Nessie observatory integration."""
        return PluginMetadata(
            name="nessie",
            version=VERSION,
            plugin_api=">=1.0,<2",
            description="Adds Nessie's branches to Observatory",
        )

    @property
    def manifest(self) -> ObservatoryExtensionManifest:
        """Return the observatory extension manifest for Nessie."""
        return ObservatoryExtensionManifest(
            name="nessie",
            version=VERSION,
            compat=ObservatoryExtensionCompatibility(observatory_min="0.1.0"),
            ui=ObservatoryExtensionUI(
                nav=[ObservatoryExtensionNavItem(title="Branches", to="/branches")]
            ),
        )

    @property
    def asset_root(self) -> Traversable:
        """Return the root directory containing extension frontend assets."""
        return resources.files("phlo_nessie").joinpath("observatory_assets")
