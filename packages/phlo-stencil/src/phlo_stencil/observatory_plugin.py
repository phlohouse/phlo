"""What phlo-stencil adds to Observatory: the pages about Excel workbooks, and a tab on Sources.

The pages are written in ``packages/phlo-stencil/observatory_ui`` and built into
``observatory_assets/pages.js`` by ``npm run extensions``. Loaded through the entry point
group ``phlo.plugins.observatory``, so Observatory has them only while this package is there.
"""

from __future__ import annotations

from importlib import resources
from importlib.resources.abc import Traversable

from phlo.plugins import PluginMetadata
from phlo.plugins.observatory import (
    ObservatoryExtensionCompatibility,
    ObservatoryExtensionManifest,
    ObservatoryExtensionPlugin,
    ObservatoryExtensionRoute,
    ObservatoryExtensionSlot,
    ObservatoryExtensionTab,
    ObservatoryExtensionTabButton,
    ObservatoryExtensionUI,
)

_VERSION = "0.1.0"
_CODE = "/pages.js"


class StencilObservatoryExtension(ObservatoryExtensionPlugin):
    """The pages where people show phlo what to read in a workbook, and keep workbooks loaded."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return PluginMetadata(
            name="stencil",
            version=_VERSION,
            plugin_api=">=1.0,<2",
            description="Pages for Excel workbooks",
        )

    @property
    def manifest(self) -> ObservatoryExtensionManifest:
        """Return the pages below ``/workbooks``, which are reached from the Excel tab."""
        return ObservatoryExtensionManifest(
            name="stencil",
            version=_VERSION,
            compat=ObservatoryExtensionCompatibility(observatory_min="0.20.0"),
            ui=ObservatoryExtensionUI(
                routes=[
                    ObservatoryExtensionRoute(
                        path="/workbooks",
                        module=_CODE,
                        export="WorkbookPage",
                        whole_page=True,
                        title="Excel workbooks",
                        under="/sources",
                    ),
                    ObservatoryExtensionRoute(
                        path="/workbooks/new",
                        module=_CODE,
                        export="NewWorkbooks",
                        whole_page=True,
                        title="Tables from Excel workbooks",
                        under="/sources",
                    ),
                ],
                slots=[
                    ObservatoryExtensionSlot(
                        slot_id="sources.tabs",
                        module=_CODE,
                        export="WorkbookLayouts",
                        tab=ObservatoryExtensionTab(
                            name="workbooks",
                            title="Excel",
                            button=ObservatoryExtensionTabButton(
                                title="Choose a workbook", to="/workbooks/new"
                            ),
                        ),
                    )
                ],
                api=["/api/v1/workbooks", "/api/v1/workbook-editor"],
            ),
        )

    @property
    def asset_root(self) -> Traversable:
        """Return the folder with the built pages."""
        return resources.files("phlo_stencil").joinpath("observatory_assets")
