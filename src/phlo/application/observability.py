"""Default observability provider composed from the project's monitoring sources.

Health, metrics and alerts come from the maintenance read model. Links to
dashboards, logs and metrics, and log reading, come from whichever monitoring
sources are installed; this module names none of them.

The capability package root preserves the public provider exports; defining
domain modules do not depend on this application composition.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from phlo.capabilities.interfaces import (
    AlertSummary,
    DashboardLink,
    LogReader,
    MonitoringLinks,
    PlatformHealthSummary,
    PlatformMetricsSummary,
    ServiceStatus,
    TraceSpan,
    TraceSpanFilter,
)
from phlo.capabilities.maintenance import DefaultMaintenanceReadModel
from phlo.capabilities.registry import (
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.specs import (
    MaintenanceReadModelSpec,
    MonitoringSourceSpec,
    ObservabilityBackendSpec,
)
from phlo.capabilities.support import CapabilitySupport
from phlo.config.process import get_process_settings

if TYPE_CHECKING:
    from pathlib import Path

_PUBLIC_HOST_ENV = "PHLO_OBSERVABILITY_PUBLIC_HOST"
_PUBLIC_SCHEME_ENV = "PHLO_OBSERVABILITY_PUBLIC_SCHEME"


@dataclass(frozen=True)
class ServiceWebAddress:
    """Where a person's browser reaches a bundled service.

    A monitoring source builds its links from this. The address comes from the
    service's public URL setting when one is set, else from its published
    port on the project's public host. A service that is not installed has no
    address, so its source offers no links.
    """

    service: str
    public_url_env: str
    port_env: str

    def setting(self, key: str) -> str | None:
        """Return one of the service's settings: the environment, else its manifest default."""
        env_value = os.environ.get(key)
        if env_value:
            return env_value
        definition = _discover_service(self.service)
        if definition is None:
            return None
        default = definition.env_vars.get(key, {}).get("default")
        if default in (None, ""):
            return None
        return str(default)

    def base_url(self) -> str | None:
        """Return the service's browser-facing base URL, or None when it has none."""
        public_url = self.setting(self.public_url_env)
        if public_url:
            return public_url.rstrip("/")
        port = self.setting(self.port_env)
        if port is None:
            return None
        host = get_process_settings().get(_PUBLIC_HOST_ENV, "localhost")
        scheme = get_process_settings().get(_PUBLIC_SCHEME_ENV, "http")
        return f"{scheme}://{host}:{port}"

    def url(self, path: str = "/", **params: str | None) -> str | None:
        """Return a link to ``path`` on the service, with the given query parameters."""
        base_url = self.base_url()
        if base_url is None:
            return None
        return _append_query_params(_join_url(base_url, path), **params)

    def source_path(self) -> Path | None:
        """Return the directory the service's packaged files live in, when installed."""
        definition = _discover_service(self.service)
        return None if definition is None else definition.source_path


def monitoring_sources() -> list[MonitoringSourceSpec]:
    """Return the project's monitoring sources in name order."""
    specs = get_capability_registry().list("monitoring_source")
    return sorted(specs, key=lambda spec: spec.name)


def resolve_log_reader(name: str | None = None) -> tuple[str, LogReader] | None:
    """Return the monitoring source that reads logs, as ``(name, reader)``.

    With no name, the project must have exactly one such source; with several
    the caller has to say which. Returns None when nothing matches, so the
    caller can say what is installed.
    """
    readers = [
        (spec.name, spec.provider)
        for spec in monitoring_sources()
        if isinstance(spec.provider, LogReader)
    ]
    if name is not None:
        return next((reader for reader in readers if reader[0] == name), None)
    return readers[0] if len(readers) == 1 else None


class DefaultObservabilityBackend:
    """Default observability backend composing metrics, logs, and dashboards."""

    def __init__(self) -> None:
        self._maintenance = DefaultMaintenanceReadModel()

    def health_summary(self) -> PlatformHealthSummary:
        """Summarize overall and per-component health, degraded when maintenance failed."""
        try:
            maintenance = self._maintenance.load_maintenance_status()
            components = {
                "observability": "healthy",
                "maintenance": "healthy" if maintenance.operations else "no_data",
            }
            if maintenance.operations:
                failed = any(op.status == "failed" for op in maintenance.operations)
                overall = "degraded" if failed else "healthy"
            else:
                overall = "unknown"
        except Exception:
            overall = "unhealthy"
            components = {"observability": "unhealthy", "maintenance": "unhealthy"}

        return PlatformHealthSummary(
            overall_status=overall,
            components=components,
            timestamp=datetime.now(UTC).isoformat(),
        )

    def service_status(self) -> list[ServiceStatus]:
        """Report the latest status per service derived from maintenance operations."""
        try:
            maintenance = self._maintenance.load_maintenance_status()
            latest_by_service: dict[str, ServiceStatus] = {}
            for operation in maintenance.operations:
                service_name = operation.job_name or operation.operation
                if service_name in latest_by_service:
                    continue
                status = "healthy" if operation.status == "completed" else "unknown"
                latest_by_service[service_name] = ServiceStatus(
                    name=service_name,
                    status=status,
                    last_check=operation.completed_at.isoformat(),
                )
            return [latest_by_service[name] for name in sorted(latest_by_service)]
        except Exception:
            return [
                ServiceStatus(
                    name="observability",
                    status="unknown",
                    last_check=datetime.now(UTC).isoformat(),
                )
            ]

    def platform_metrics(self, period: str) -> PlatformMetricsSummary:
        """Aggregate maintenance operation counts for the requested period."""
        try:
            maintenance = self._maintenance.load_maintenance_status()
            total_ops = len(maintenance.operations)
            failed_ops = sum(1 for op in maintenance.operations if op.status == "failed")
            metrics = {
                "total_maintenance_operations": total_ops,
                "failed_operations": failed_ops,
                "successful_operations": total_ops - failed_ops,
            }
        except Exception:
            metrics = {"error": "failed_to_load_metrics"}

        return PlatformMetricsSummary(
            period=period,
            metrics=metrics,
            timestamp=datetime.now(UTC).isoformat(),
        )

    def recent_alerts(self, limit: int) -> list[AlertSummary]:
        """List recent failed maintenance operations as firing alerts, oldest trimmed to limit."""
        try:
            maintenance = self._maintenance.load_maintenance_status()
            failed_ops = [op for op in maintenance.operations if op.status == "failed"]
            return [
                AlertSummary(
                    title=f"Maintenance operation {op.operation} failed",
                    severity="error",
                    status="firing",
                    fired_at=op.completed_at.isoformat(),
                )
                for op in failed_ops[:limit]
            ]
        except Exception:
            return []

    def dashboard_links(self) -> list[DashboardLink]:
        """Return the dashboards of every monitoring source in the project."""
        links: list[DashboardLink] = []
        for source in _link_sources():
            links.extend(source.dashboard_links())
        return links

    def logs_query_link(self, service: str | None = None) -> str | None:
        """Return a link to the service's logs in the first source that shows logs."""
        for source in _link_sources():
            link = source.logs_query_link(service)
            if link is not None:
                return link
        return None

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        """Return a link to the metric in the first source that shows metrics."""
        for source in _link_sources():
            link = source.metrics_query_link(metric)
            if link is not None:
                return link
        return None

    def run_trace_spans(self, run_id: str, limit: int = 500) -> list[TraceSpan]:
        """Return no trace spans by default.

        Backend-specific packages such as phlo-clickstack can replace the default
        observability backend with one that supports span queries.
        """
        return []

    def trace_spans(self, filters: TraceSpanFilter) -> list[TraceSpan]:
        """Return no filtered trace spans by default."""
        if filters.run_id:
            return self.run_trace_spans(filters.run_id, limit=filters.limit)
        return []


def _link_sources() -> list[MonitoringLinks]:
    return [
        spec.provider for spec in monitoring_sources() if isinstance(spec.provider, MonitoringLinks)
    ]


def register_default_capability_providers() -> None:
    """Register core-owned default maintenance and observability providers."""
    register_capability(
        "maintenance_read_model",
        MaintenanceReadModelSpec(
            name="default",
            provider=DefaultMaintenanceReadModel(),
        ),
    )
    register_capability(
        "observability_backend",
        ObservabilityBackendSpec(
            name="default",
            provider=DefaultObservabilityBackend(),
            support=CapabilitySupport(
                supports_metrics=True,
                supports_logs=True,
                supports_dashboards=True,
                supports_alerts=True,
            ),
        ),
    )


def _discover_service(service_name: str):
    try:
        from phlo.plugins.discovery.services import ServiceDiscovery

        return ServiceDiscovery().get_service(service_name)
    except Exception:
        return None


def _join_url(base_url: str, path: str) -> str:
    normalized_path = path if path.startswith("/") else f"/{path}"
    if normalized_path == "/":
        return base_url.rstrip("/")
    return f"{base_url.rstrip('/')}{normalized_path}"


def _append_query_params(url: str, **params: str | None) -> str:
    split_result = urlsplit(url)
    query_params = dict(parse_qsl(split_result.query, keep_blank_values=True))
    query_params.update({key: value for key, value in params.items() if value is not None})
    return urlunsplit(
        (
            split_result.scheme,
            split_result.netloc,
            split_result.path,
            urlencode(query_params),
            split_result.fragment,
        )
    )
