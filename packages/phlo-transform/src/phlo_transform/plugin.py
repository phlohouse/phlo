"""Plugins that expose Phlo Transform to the Phlo capability system."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from phlo.capabilities import AssetSpec
from phlo.config.env import resolve_project_root
from phlo.config.transformation import active_transformation_provider
from phlo.plugins.base import AssetProviderPlugin, PluginMetadata, TransformationProviderPlugin

from phlo_transform import __version__
from phlo_transform.assets import build_transform_asset_specs
from phlo_transform.binary import ENGINE_REVISION
from phlo_transform.settings import get_settings
from phlo_transform.workspace import discover_workspaces
from phlo_transform.cli_plugin import TransformCliPlugin


def _metadata() -> PluginMetadata:
    return PluginMetadata(
        name="transform",
        version=__version__,
        plugin_api=">=1.0,<2",
        description="SQL transforms from phlo.transform.sql and Phlo Transform workspaces",
        homepage="https://github.com/phlohouse/phlo-transform",
    )


class TransformAssetProvider(AssetProviderPlugin):
    """Expose transform declarations and compiled workspace models as assets."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

        return _metadata()

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return every transform-backed asset spec."""

        return build_transform_asset_specs()


class TransformProvider(TransformationProviderPlugin):
    """Supply the ``transform`` transformation provider contract."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

        return _metadata()

    def get_asset_retriever(self) -> Callable[[], list[AssetSpec]]:
        """Return the function that builds transform asset specs."""

        return build_transform_asset_specs

    def get_cli_plugin(self) -> type:
        """Return the ``phlo transform`` command plugin."""

        return TransformCliPlugin

    def get_image_build_args(self) -> dict[str, str]:
        """Compile the tested engine revision into the images of a project that uses it.

        A project uses the engine when it selects this provider or carries a
        workspace; merely having the package installed costs no engine build.
        """

        root = resolve_project_root(None)
        selected = active_transformation_provider(root) == "transform"
        if not selected and not get_settings(root).root and not discover_workspaces(root):
            return {}
        return {"PHLO_TRANSFORM_REF": ENGINE_REVISION}


__all__ = ["TransformAssetProvider", "TransformProvider"]
