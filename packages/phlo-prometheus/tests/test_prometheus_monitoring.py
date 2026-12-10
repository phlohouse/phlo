"""Unit tests for Prometheus as a monitoring source.

Prometheus offers a link to a metric in its query page and nothing else,
and no link at all when the service has no address.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo.capabilities import LogReader, MonitoringLinks
from phlo_prometheus.monitoring import PrometheusMonitoringSource, PrometheusResourceProvider


@pytest.fixture
def prometheus(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("PROMETHEUS_PUBLIC_URL", "PROMETHEUS_PORT", "PROMETHEUS_QUERY_PATH"):
        monkeypatch.delenv(key, raising=False)
    service = SimpleNamespace(
        env_vars={"PROMETHEUS_PORT": {"default": 9090}, "PROMETHEUS_QUERY_PATH": {"default": ""}},
        source_path=None,
    )
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: service)


def test_provider_registers_prometheus_as_a_link_source_only() -> None:
    (spec,) = PrometheusResourceProvider().get_monitoring_sources()

    assert spec.name == "prometheus"
    assert isinstance(spec.provider, MonitoringLinks)
    assert not isinstance(spec.provider, LogReader)
    assert PrometheusResourceProvider().get_resources() == []
    assert PrometheusResourceProvider().metadata.name == "prometheus"


def test_metric_link_opens_the_query_page(prometheus: None) -> None:
    source = PrometheusMonitoringSource()

    assert source.metrics_query_link("up") == "http://localhost:9090/graph?g0.expr=up"
    assert source.metrics_query_link() == "http://localhost:9090/graph"


def test_metric_expression_is_url_encoded(prometheus: None) -> None:
    link = PrometheusMonitoringSource().metrics_query_link('rate(http_requests{job="api"}[5m])')

    assert link == (
        "http://localhost:9090/graph?g0.expr=rate%28http_requests%7Bjob%3D%22api%22%7D%5B5m%5D%29"
    )


def test_query_path_setting_is_honoured(prometheus: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMETHEUS_QUERY_PATH", "/query")

    assert PrometheusMonitoringSource().metrics_query_link("up") == (
        "http://localhost:9090/query?g0.expr=up"
    )


def test_prometheus_offers_no_dashboards_or_log_link(prometheus: None) -> None:
    source = PrometheusMonitoringSource()

    assert source.dashboard_links() == []
    assert source.logs_query_link("dagster") is None


def test_no_link_when_the_service_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROMETHEUS_PUBLIC_URL", raising=False)
    monkeypatch.delenv("PROMETHEUS_PORT", raising=False)
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: None)

    assert PrometheusMonitoringSource().metrics_query_link("up") is None
