"""Unit tests for ClickStack as a monitoring source.

Links point at the ClickStack UI and are absent when the service has no
address. Log reading builds one bounded ClickHouse statement from a query,
escapes every caller value, maps rows to records, and turns transport and
reply failures into the log store errors the API understands.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import requests

from phlo.capabilities import (
    LogQuery,
    LogReader,
    LogStoreResponseError,
    LogStoreUnavailableError,
    MonitoringLinks,
)
from phlo_clickstack import monitoring
from phlo_clickstack.monitoring import (
    ClickStackMonitoringSource,
    build_clickstack_monitoring_spec,
    build_logs_query,
)
from phlo_clickstack.resource_provider import ClickStackResourceProvider

START = datetime(2026, 1, 1, tzinfo=UTC)
END = datetime(2026, 1, 2, tzinfo=UTC)


def _service(**env_vars: object) -> SimpleNamespace:
    return SimpleNamespace(
        env_vars={key: {"default": value} for key, value in env_vars.items()}, source_path=None
    )


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("CLICKSTACK_PUBLIC_URL", "CLICKSTACK_PORT", "CLICKSTACK_LOGS_PATH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        "phlo.application.observability._discover_service",
        lambda name: _service(CLICKSTACK_PORT=18080, CLICKSTACK_LOGS_PATH="/search"),
    )


def test_source_implements_links_and_log_reading() -> None:
    spec = build_clickstack_monitoring_spec()

    assert spec.name == "clickstack"
    assert isinstance(spec.provider, MonitoringLinks)
    assert isinstance(spec.provider, LogReader)
    assert [s.name for s in ClickStackResourceProvider().get_monitoring_sources()] == ["clickstack"]


def test_links_point_at_the_clickstack_ui(installed: None) -> None:
    source = ClickStackMonitoringSource()

    assert [(link.title, link.url, link.category) for link in source.dashboard_links()] == [
        ("ClickStack", "http://localhost:18080", "overview")
    ]
    assert source.logs_query_link("dagster") == "http://localhost:18080/search?service=dagster"
    assert source.metrics_query_link("up") == "http://localhost:18080?metric=up"


def test_no_links_when_the_service_has_no_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLICKSTACK_PUBLIC_URL", raising=False)
    monkeypatch.delenv("CLICKSTACK_PORT", raising=False)
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: None)
    source = ClickStackMonitoringSource()

    assert source.dashboard_links() == []
    assert source.logs_query_link() is None
    assert source.metrics_query_link() is None


def test_logs_query_filters_the_window_and_correlation_values() -> None:
    sql = build_logs_query(
        LogQuery(
            start=START,
            end=END,
            run_id="run-1",
            asset_key="raw/events",
            service="dagster",
            level="error",
            limit=50,
        )
    )

    assert "FROM default.otel_logs" in sql
    assert "Timestamp >= fromUnixTimestamp64Micro(1767225600000000)" in sql
    assert "LogAttributes['run_id'] = 'run-1'" in sql
    assert "position(Body, 'run-1') > 0" in sql
    assert "LogAttributes['phlo.asset_key'] = 'raw/events'" in sql
    assert "positionCaseInsensitive(ServiceName, 'dagster') > 0" in sql
    assert "upper(SeverityText) IN ('ERROR', 'FATAL', 'CRITICAL')" in sql
    assert sql.endswith("ORDER BY Timestamp DESC LIMIT 50 FORMAT JSONEachRow")


def test_logs_query_escapes_caller_values_and_bounds_the_limit() -> None:
    sql = build_logs_query(LogQuery(start=START, end=END, run_id="x' OR 1=1 --", limit=10**9))

    assert "'x\\' OR 1=1 --'" in sql
    assert "LIMIT 5000 " in sql


def _reply(monkeypatch: pytest.MonkeyPatch, *, status: int = 200, text: str = "") -> list[str]:
    sent: list[str] = []

    def post(url: str, data: bytes, auth: object, timeout: int) -> SimpleNamespace:
        sent.append(data.decode("utf-8"))
        return SimpleNamespace(status_code=status, text=text)

    monkeypatch.setattr(monitoring.requests, "post", post)
    return sent


def test_read_logs_maps_rows_to_records(monkeypatch: pytest.MonkeyPatch) -> None:
    _reply(
        monkeypatch,
        text=(
            '{"timestamp": "2026-01-01T10:00:00.000000", "severity": "WARNING", "body": "slow",'
            ' "service": "phlo", "trace_id": "abc", "span_id": "",'
            ' "attributes": {"phlo.run_id": "run-1", "asset_key": "raw/events", "line": 7}}\n'
        ),
    )

    records = ClickStackMonitoringSource().read_logs(LogQuery(start=START, end=END))

    assert [(r.timestamp, r.level, r.message) for r in records] == [
        ("2026-01-01T10:00:00.000000", "warn", "slow")
    ]
    assert records[0].metadata == {
        "run_id": "run-1",
        "asset_key": "raw/events",
        "line": "7",
        "service": "phlo",
        "trace_id": "abc",
    }


def test_status_and_labels_come_from_clickstack(monkeypatch: pytest.MonkeyPatch) -> None:
    source = ClickStackMonitoringSource()

    _reply(monkeypatch, text='{"version": "25.6.1"}\n')
    status = source.log_store_status()
    assert (status.connected, status.version) == (True, "25.6.1")

    _reply(monkeypatch, text='{"label": "run_id"}\n{"label": "asset_key"}\n')
    assert source.log_labels() == ["service", "level", "run_id", "asset_key"]


def test_failures_become_log_store_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    source = ClickStackMonitoringSource()
    query = LogQuery(start=START, end=END)

    _reply(monkeypatch, status=403, text="denied: secret detail")
    with pytest.raises(LogStoreResponseError, match="answered 403") as denied:
        source.read_logs(query)
    assert "secret detail" not in str(denied.value)

    _reply(monkeypatch, text="not json")
    with pytest.raises(LogStoreResponseError, match="unreadable"):
        source.read_logs(query)

    def refuse(*args: object, **kwargs: object) -> None:
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(monitoring.requests, "post", refuse)
    with pytest.raises(LogStoreUnavailableError):
        source.read_logs(query)
