"""Grafana as a monitoring source: links to its packaged dashboards."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from phlo.capabilities import MonitoringSourceSpec, ServiceWebAddress
from phlo.capabilities.interfaces import DashboardLink
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

if TYPE_CHECKING:
    from pathlib import Path

_WEB = ServiceWebAddress(
    service="grafana",
    public_url_env="GRAFANA_PUBLIC_URL",
    port_env="GRAFANA_PORT",
)
_DASHBOARD_PATH_TEMPLATE_ENV = "GRAFANA_DASHBOARD_PATH_TEMPLATE"


class GrafanaMonitoringSource:
    """Links to the dashboards Grafana is provisioned with."""

    def dashboard_links(self) -> list[DashboardLink]:
        """Return one link per packaged dashboard."""
        base_url = _WEB.base_url()
        if base_url is None:
            return []
        template = _WEB.setting(_DASHBOARD_PATH_TEMPLATE_ENV) or "/d/{uid}"
        return [
            DashboardLink(
                title=title,
                url=f"{base_url}{template.format(uid=uid)}",
                category=_dashboard_category(title),
            )
            for uid, title in _packaged_dashboards(_WEB.source_path())
        ]

    def logs_query_link(self, service: str | None = None) -> str | None:
        """Grafana offers no log link of its own here."""
        return None

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        """Grafana offers no metric link of its own here."""
        return None


class GrafanaResourceProvider(ResourceProviderPlugin):
    """Expose Grafana as a monitoring source."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return the Grafana provider metadata."""
        return PluginMetadata(
            name="grafana",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Grafana dashboard links",
            tags=["observability", "dashboards"],
        )

    def get_resources(self) -> list:
        """Report no standalone resources."""
        return []

    def get_monitoring_sources(self) -> list[MonitoringSourceSpec]:
        """Return Grafana as a monitoring source."""
        return [
            MonitoringSourceSpec(
                name="grafana",
                provider=GrafanaMonitoringSource(),
                metadata={"links": ["dashboards"]},
            )
        ]


def _packaged_dashboards(source_path: Path | None) -> list[tuple[str, str]]:
    if source_path is None:
        return []
    dashboards: list[tuple[str, str]] = []
    for path in sorted((source_path / "dashboards").glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        uid, title = payload.get("uid"), payload.get("title")
        if isinstance(uid, str) and isinstance(title, str):
            dashboards.append((uid, title))
    return dashboards


def _dashboard_category(title: str) -> str:
    lowered = title.lower()
    if "overview" in lowered:
        return "overview"
    if "infrastructure" in lowered:
        return "infrastructure"
    return "dashboard"
