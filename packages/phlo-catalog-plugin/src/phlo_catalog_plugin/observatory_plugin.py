"""Observatory UI extension plugin for phlo-catalog.

Registered under the ``phlo.plugins.observatory`` entry point so Observatory
discovers the ``Catalogue`` sidebar item and loads its UI module dynamically
only when ``phlo-catalog-plugin`` is installed.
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
    ObservatoryExtensionRoute,
    ObservatoryExtensionSettingsPanel,
    ObservatoryExtensionSlot,
    ObservatoryExtensionUI,
)

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable


class CatalogObservatoryExtension(ObservatoryExtensionPlugin):
    """Observatory UI extension plugging phlo-catalog into the sidebar and routes."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="catalog",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Adds phlo-catalog to Observatory",
        )

    @property
    def manifest(self) -> ObservatoryExtensionManifest:
        return ObservatoryExtensionManifest(
            name="catalog",
            version="0.1.0",
            compat=ObservatoryExtensionCompatibility(observatory_min="0.1.0"),
            ui=ObservatoryExtensionUI(
                routes=[
                    ObservatoryExtensionRoute(
                        path="/extensions/catalog",
                        module="/catalog.js",
                        export="CatalogExtensionPage",
                    )
                ],
                nav=[
                    ObservatoryExtensionNavItem(
                        title="Catalogue",
                        to="/extensions/catalog",
                    )
                ],
                slots=[
                    ObservatoryExtensionSlot(
                        slot_id="asset.detail.actions",
                        module="/catalog.js",
                        export="CatalogAssetActionSlot",
                    )
                ],
                settings=[
                    ObservatoryExtensionSettingsPanel(
                        module="/catalog.js",
                        export="CatalogSettingsPanel",
                    )
                ],
            ),
        )

    @property
    def asset_root(self) -> Traversable:
        return resources.files("phlo_catalog_plugin").joinpath("observatory_assets")
