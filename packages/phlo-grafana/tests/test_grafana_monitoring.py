"""Unit tests for Grafana as a monitoring source.

Grafana offers one link per packaged dashboard, built from its address and
path template, and nothing when the service has no address. Unreadable
dashboard files are skipped.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from phlo.capabilities import LogReader, MonitoringLinks

from phlo_grafana.monitoring import GrafanaMonitoringSource, GrafanaResourceProvider

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def grafana(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for key in ("GRAFANA_PUBLIC_URL", "GRAFANA_PORT", "GRAFANA_DASHBOARD_PATH_TEMPLATE"):
        monkeypatch.delenv(key, raising=False)
    dashboards = tmp_path / "dashboards"
    dashboards.mkdir()
    (dashboards / "a-overview.json").write_text('{"uid": "ov", "title": "Lakehouse Overview"}')
    (dashboards / "b-infra.json").write_text('{"uid": "infra", "title": "Infrastructure"}')
    (dashboards / "c-other.json").write_text('{"uid": "other", "title": "Queries"}')
    (dashboards / "d-broken.json").write_text("{not json")
    (dashboards / "e-list.json").write_text("[]")
    (dashboards / "f-untitled.json").write_text('{"uid": "x"}')
    service = SimpleNamespace(env_vars={"GRAFANA_PORT": {"default": 3003}}, source_path=tmp_path)
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: service)
    return tmp_path


def test_provider_registers_grafana_as_a_link_source_only() -> None:
    (spec,) = GrafanaResourceProvider().get_monitoring_sources()

    assert spec.name == "grafana"
    assert isinstance(spec.provider, MonitoringLinks)
    assert not isinstance(spec.provider, LogReader)
    assert GrafanaResourceProvider().get_resources() == []
    assert GrafanaResourceProvider().metadata.name == "grafana"


def test_one_link_per_packaged_dashboard(grafana: Path) -> None:
    links = GrafanaMonitoringSource().dashboard_links()

    assert [(link.title, link.url, link.category) for link in links] == [
        ("Lakehouse Overview", "http://localhost:3003/d/ov", "overview"),
        ("Infrastructure", "http://localhost:3003/d/infra", "infrastructure"),
        ("Queries", "http://localhost:3003/d/other", "dashboard"),
    ]


def test_public_url_and_path_template_settings_are_honoured(
    grafana: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GRAFANA_PUBLIC_URL", "https://grafana.example/")
    monkeypatch.setenv("GRAFANA_DASHBOARD_PATH_TEMPLATE", "/dashboards/{uid}/view")

    links = GrafanaMonitoringSource().dashboard_links()

    assert links[0].url == "https://grafana.example/dashboards/ov/view"


def test_grafana_offers_no_log_or_metric_link(grafana: Path) -> None:
    source = GrafanaMonitoringSource()

    assert source.logs_query_link("dagster") is None
    assert source.metrics_query_link("up") is None


def test_no_links_when_the_service_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GRAFANA_PUBLIC_URL", raising=False)
    monkeypatch.delenv("GRAFANA_PORT", raising=False)
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: None)

    assert GrafanaMonitoringSource().dashboard_links() == []


def test_no_links_when_the_package_ships_no_dashboards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GRAFANA_PUBLIC_URL", raising=False)
    service = SimpleNamespace(env_vars={"GRAFANA_PORT": {"default": 3003}}, source_path=None)
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: service)

    assert GrafanaMonitoringSource().dashboard_links() == []
