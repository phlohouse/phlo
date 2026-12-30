"""Register the pack's report asset with phlo's asset discovery."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.plugins.base import AssetProviderPlugin, PluginMetadata

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.capabilities.specs import AssetSpec


class SourceToReportAssets(AssetProviderPlugin):
    """The preset's own asset provider: the report, after the dbt marts."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="source-to-report",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Reference lakehouse: the air quality and channel report assets",
        )

    def get_assets(self) -> Iterable[AssetSpec]:
        from domains.monitoring.ingest.analysis import ASSETS as AIR_ASSETS
        from domains.youtube.ingest.youtube_analysis import ASSETS as YOUTUBE_ASSETS

        return [*AIR_ASSETS, *YOUTUBE_ASSETS]
