"""Prometheus as a monitoring source: links to its metric query page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities import MonitoringSourceSpec, ServiceWebAddress
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import DashboardLink

_WEB = ServiceWebAddress(
    service="prometheus",
    public_url_env="PROMETHEUS_PUBLIC_URL",
    port_env="PROMETHEUS_PORT",
)
_QUERY_PATH_ENV = "PROMETHEUS_QUERY_PATH"


class PrometheusMonitoringSource:
    """Links to a metric in Prometheus's query page."""

    def dashboard_links(self) -> list[DashboardLink]:
        """Prometheus has no dashboards."""
        return []

    def logs_query_link(self, service: str | None = None) -> str | None:
        """Prometheus holds no logs."""
        return None

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        """Return a link to the metric in the query page."""
        path = _WEB.setting(_QUERY_PATH_ENV) or "/graph"
        return _WEB.url(path, **{"g0.expr": metric})


class PrometheusResourceProvider(ResourceProviderPlugin):
    """Expose Prometheus as a monitoring source."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return the Prometheus provider metadata."""
        return PluginMetadata(
            name="prometheus",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Prometheus metric links",
            tags=["observability", "metrics"],
        )

    def get_resources(self) -> list:
        """Report no standalone resources."""
        return []

    def get_monitoring_sources(self) -> list[MonitoringSourceSpec]:
        """Return Prometheus as a monitoring source."""
        return [
            MonitoringSourceSpec(
                name="prometheus",
                provider=PrometheusMonitoringSource(),
                metadata={"links": ["metrics"]},
            )
        ]
