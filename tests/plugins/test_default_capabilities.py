"""Tests for the core default observability capability provider.

Verifies that capability discovery registers the default providers, that the
default observability and authorization backends expose their contracts,
and deterministic service-status ordering with links resolved from service
configuration.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import (
    DefaultMaintenanceReadModel,
    DefaultObservabilityBackend,
    MonitoringSourceSpec,
    ServiceWebAddress,
    clear_all_capabilities,
    get_capability_registry,
    register_capability,
    resolve_log_reader,
)
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.capabilities.interfaces import DashboardLink, Principal, ResourceRef


@pytest.mark.parametrize("module", ["phlo.application.discovery", "phlo.application.observability"])
def test_application_first_import_preserves_public_provider_exports(module: str) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """import importlib, sys
importlib.import_module(sys.argv[1])
from phlo import capabilities
from phlo.application import observability
assert capabilities.DefaultObservabilityBackend is observability.DefaultObservabilityBackend
assert capabilities.register_default_capability_providers is observability.register_default_capability_providers
""",
            module,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


class _Operation:
    def __init__(self, operation: str, status: str, completed_at: datetime, job_name: str | None):
        self.operation = operation
        self.status = status
        self.completed_at = completed_at
        self.job_name = job_name


class _Snapshot:
    def __init__(self, operations: list[_Operation]):
        self.operations = operations


def test_discover_capabilities_registers_core_default_providers() -> None:
    clear_all_capabilities()
    discover_capabilities()
    registry = get_capability_registry()
    authorization_specs = registry.list("authorization_policy_backend")
    maintenance_specs = registry.list("maintenance_read_model")
    observability_specs = registry.list("observability_backend")
    assert [spec.name for spec in authorization_specs] == ["default"]
    assert isinstance(authorization_specs[0].provider, DefaultAuthorizationPolicyBackend)
    assert [spec.name for spec in maintenance_specs] == ["default"]
    assert isinstance(maintenance_specs[0].provider, DefaultMaintenanceReadModel)
    assert [spec.name for spec in observability_specs] == ["default"]
    assert isinstance(observability_specs[0].provider, DefaultObservabilityBackend)
    assert observability_specs[0].support.supports_metrics is True
    assert observability_specs[0].support.supports_logs is True
    assert observability_specs[0].support.supports_dashboards is True
    assert observability_specs[0].support.supports_alerts is True


def test_default_observability_backend_returns_expected_types() -> None:
    backend = DefaultObservabilityBackend()
    assert hasattr(backend.health_summary(), "overall_status")
    assert isinstance(backend.service_status(), list)
    assert hasattr(backend.platform_metrics("24h"), "period")
    assert isinstance(backend.recent_alerts(10), list)
    assert isinstance(backend.dashboard_links(), list)
    assert isinstance(backend.logs_query_link("test-service"), str) or (
        backend.logs_query_link("test-service") is None
    )
    assert isinstance(backend.metrics_query_link("test_metric"), str) or (
        backend.metrics_query_link("test_metric") is None
    )


def test_default_authorization_backend_matches_wildcard_resource_types() -> None:
    backend = DefaultAuthorizationPolicyBackend(
        policies=[
            {
                "policy_id": "table-reader",
                "effect": "allow",
                "principal": {"roles": ["analyst"]},
                "action": "dataset.read",
                "resource": {
                    "type": "table_*",
                    "id_pattern": "analytics.*",
                },
            }
        ]
    )

    allowed = backend.is_allowed(
        principal=Principal(subject="alice", principal_type="user", roles=("analyst",)),
        action="dataset.read",
        resource=ResourceRef(resource_type="table_view", resource_id="analytics.orders"),
    )

    assert allowed is True


def test_recent_alerts_limits_after_filtering_failures(monkeypatch) -> None:
    now = datetime.now(UTC)
    backend = DefaultObservabilityBackend()
    snapshot = _Snapshot(
        operations=[
            _Operation("compact", "completed", now, "dagster"),
            _Operation("expire", "completed", now - timedelta(minutes=1), "dagster"),
            _Operation("cleanup", "failed", now - timedelta(minutes=2), "dagster"),
            _Operation("vacuum", "failed", now - timedelta(minutes=3), "dagster"),
        ]
    )
    monkeypatch.setattr(backend._maintenance, "load_maintenance_status", lambda: snapshot)
    alerts = backend.recent_alerts(1)
    assert len(alerts) == 1
    assert alerts[0].title == "Maintenance operation cleanup failed"


def test_service_status_is_sorted_deterministically(monkeypatch) -> None:
    now = datetime.now(UTC)
    backend = DefaultObservabilityBackend()
    snapshot = _Snapshot(
        operations=[
            _Operation("compact", "completed", now, "zeta"),
            _Operation("expire", "completed", now - timedelta(minutes=1), "alpha"),
            _Operation("vacuum", "completed", now - timedelta(minutes=2), "alpha"),
        ]
    )
    monkeypatch.setattr(backend._maintenance, "load_maintenance_status", lambda: snapshot)
    services = backend.service_status()
    assert [service.name for service in services] == ["alpha", "zeta"]


class _Source:
    """A monitoring source offering whichever links it was given."""

    def __init__(self, *, dashboards=(), logs=None, metrics=None) -> None:
        self._dashboards = list(dashboards)
        self._logs = logs
        self._metrics = metrics

    def dashboard_links(self) -> list[DashboardLink]:
        return self._dashboards

    def logs_query_link(self, service: str | None = None) -> str | None:
        return None if self._logs is None else f"{self._logs}?service={service}"

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        return None if self._metrics is None else f"{self._metrics}?metric={metric}"


class _Reader:
    def log_store_status(self):
        return None

    def read_logs(self, query):
        return []

    def log_labels(self):
        return []


def _register_sources(**providers: object) -> None:
    clear_all_capabilities()
    for name, provider in providers.items():
        register_capability("monitoring_source", MonitoringSourceSpec(name=name, provider=provider))


def test_default_backend_offers_no_links_without_a_monitoring_source() -> None:
    _register_sources()
    backend = DefaultObservabilityBackend()

    assert backend.dashboard_links() == []
    assert backend.logs_query_link("dagster") is None
    assert backend.metrics_query_link("up") is None


def test_default_backend_gathers_links_from_every_monitoring_source() -> None:
    _register_sources(
        zeta=_Source(dashboards=[DashboardLink("Zeta", "http://zeta")], logs="http://zeta/logs"),
        alpha=_Source(dashboards=[DashboardLink("Alpha", "http://alpha")]),
        mid=_Source(logs="http://mid/logs", metrics="http://mid/metrics"),
        reader_only=_Reader(),
    )
    backend = DefaultObservabilityBackend()

    assert [link.title for link in backend.dashboard_links()] == ["Alpha", "Zeta"]
    # A single link comes from the first source, in name order, that offers one.
    assert backend.logs_query_link("dagster") == "http://mid/logs?service=dagster"
    assert backend.metrics_query_link("up") == "http://mid/metrics?metric=up"


def test_log_reader_resolution_needs_a_name_when_several_read_logs() -> None:
    _register_sources(links=_Source())
    assert resolve_log_reader() is None

    only = _Reader()
    _register_sources(links=_Source(), only=only)
    assert resolve_log_reader() == ("only", only)

    other = _Reader()
    _register_sources(only=only, other=other)
    assert resolve_log_reader() is None
    assert resolve_log_reader("other") == ("other", other)
    assert resolve_log_reader("missing") is None


def test_service_web_address_prefers_public_url_then_published_port(monkeypatch) -> None:
    address = ServiceWebAddress(service="tool", public_url_env="TOOL_URL", port_env="TOOL_PORT")
    services = {
        "tool": SimpleNamespace(env_vars={"TOOL_PORT": {"default": 9000}}, source_path=None)
    }
    monkeypatch.setattr("phlo.application.observability._discover_service", services.get)
    monkeypatch.delenv("TOOL_URL", raising=False)
    monkeypatch.delenv("TOOL_PORT", raising=False)

    assert address.url("/") == "http://localhost:9000"
    assert (
        address.url("/logs", service="api", other=None) == "http://localhost:9000/logs?service=api"
    )

    monkeypatch.setenv("TOOL_PORT", "9100")
    assert address.base_url() == "http://localhost:9100"
    monkeypatch.setenv("TOOL_URL", "https://tool.example/")
    assert address.url("d/1") == "https://tool.example/d/1"


def test_service_web_address_of_an_absent_service_is_none(monkeypatch) -> None:
    address = ServiceWebAddress(service="tool", public_url_env="TOOL_URL", port_env="TOOL_PORT")
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: None)
    monkeypatch.delenv("TOOL_URL", raising=False)
    monkeypatch.delenv("TOOL_PORT", raising=False)

    assert address.base_url() is None
    assert address.url("/logs") is None
    assert address.source_path() is None
