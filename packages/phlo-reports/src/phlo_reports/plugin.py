"""The plugin that offers QueryMD as the project's report renderer."""

from __future__ import annotations

from phlo.capabilities import ReportRendererSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_reports.renderer import QueryMDRenderer


class ReportsProvider(ResourceProviderPlugin):
    """Registers the ``report_renderer`` that draws ``reports/*.md``."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return PluginMetadata(
            name="reports",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Pages of charts and tables from Markdown and SQL",
        )

    def get_resources(self) -> list:
        """Return no resources: reports need nothing that runs."""
        return []

    def get_report_renderers(self) -> list[ReportRendererSpec]:
        """Return the QueryMD renderer."""
        return [ReportRendererSpec(name="querymd", provider=QueryMDRenderer())]
