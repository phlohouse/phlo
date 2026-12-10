"""Unit tests for Loki as a monitoring source.

Covers run-id correlation on plain container logs, current and legacy
function metadata, LogQL escaping, server-configuration-only address
resolution, and the mapping of transport and reply failures to the log
store errors the API understands.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from phlo.capabilities import (
    LogQuery,
    LogReader,
    LogStoreResponseError,
    LogStoreUnavailableError,
    MonitoringLinks,
)
from phlo_loki import monitoring
from phlo_loki.monitoring import (
    LokiMonitoringSource,
    LokiResourceProvider,
    build_log_query,
    parse_loki_response,
    resolve_loki_url,
)

START = datetime(2026, 1, 1, tzinfo=UTC)
END = datetime(2026, 1, 2, tzinfo=UTC)


def _query(**filters: Any) -> LogQuery:
    return LogQuery(start=START, end=END, **filters)


def test_provider_registers_loki_as_links_and_log_reader() -> None:
    (spec,) = LokiResourceProvider().get_monitoring_sources()

    assert spec.name == "loki"
    assert isinstance(spec.provider, MonitoringLinks)
    assert isinstance(spec.provider, LogReader)
    assert LokiResourceProvider().get_resources() == []
    assert LokiResourceProvider().metadata.name == "loki"


def test_log_query_matches_run_id_in_plain_container_logs() -> None:
    """Run correlation must work before JSON parsing structured application logs."""
    assert build_log_query(_query(run_id="run-123")) == '{container=~".+"} |= "run-123" | json'


def test_log_query_applies_every_filter() -> None:
    logql = build_log_query(
        _query(
            asset_key="raw/events",
            job_name="daily",
            partition_key="2026-01-01",
            check_name="not_null",
            level="error",
            service="dagster",
        )
    )

    assert logql == (
        '{container=~".*dagster.*"} | json | asset_key="raw/events" | job_name="daily"'
        ' | partition_key="2026-01-01" | check_name="not_null" | level="error"'
    )


def test_log_query_escapes_caller_values() -> None:
    assert build_log_query(_query(run_id='a" } | drop')) == (
        '{container=~".+"} |= "a\\" } | drop" | json'
    )


@pytest.mark.parametrize(
    "log_payload",
    [
        {"level": "info", "message": "hello", "function": "run_step"},
        {"level": "info", "message": "hello", "fn": "run_step"},
    ],
    ids=["function", "legacy-fn"],
)
def test_parse_response_normalises_function_metadata(log_payload: dict[str, str]) -> None:
    response = {
        "data": {
            "result": [{"stream": {}, "values": [["1700000000000000000", json.dumps(log_payload)]]}]
        }
    }

    records = parse_loki_response(response)

    assert records[0].message == "hello"
    assert records[0].metadata["function"] == "run_step"
    assert records[0].metadata["fn"] == "run_step"


def test_parse_response_keeps_plain_lines_with_their_stream_labels_newest_first() -> None:
    response = {
        "data": {
            "result": [
                {
                    "stream": {"container": "dagster"},
                    "values": [
                        ["1700000000000000000", "plain older"],
                        ["1700000100000000000", '{"msg": "newer", "level": "warn", "line": 4}'],
                    ],
                }
            ]
        }
    }

    records = parse_loki_response(response)

    assert [(r.message, r.level) for r in records] == [("newer", "warn"), ("plain older", "info")]
    assert records[0].metadata == {"line": "4"}
    assert records[1].metadata == {"container": "dagster"}


def test_loki_address_comes_from_server_configuration_only(monkeypatch) -> None:
    monkeypatch.setattr(monitoring, "resolve_url", lambda url, *, port_env_var=None: url)
    monkeypatch.setattr(
        monitoring,
        "project_env_value",
        lambda key, default=None: "http://loki.internal:3100" if key == "LOKI_URL" else default,
    )

    assert resolve_loki_url() == "http://loki.internal:3100"
    with pytest.raises(TypeError):
        # reason: the call is wrong on purpose; the address cannot be passed in.
        resolve_loki_url("http://attacker.example")  # type: ignore[call-arg]


def test_unresolvable_loki_address_is_unavailable(monkeypatch) -> None:
    def fail(*args: object, **kwargs: object) -> str:
        raise RuntimeError("no such host")

    monkeypatch.setattr(monitoring, "resolve_url", fail)

    with pytest.raises(LogStoreUnavailableError, match="not configured"):
        resolve_loki_url()


class _Loki:
    """Stand-in for httpx.get that answers per path."""

    def __init__(self, replies: dict[str, object]) -> None:
        self.replies = replies
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    def __call__(self, url: str, params: dict[str, str] | None = None, timeout: float = 0):
        self.calls.append((url, params))
        reply = next(value for path, value in self.replies.items() if url.endswith(path))
        if isinstance(reply, Exception):
            raise reply
        return reply


def _response(status: int = 200, payload: object = None, *, undecodable: bool = False):
    def decode() -> object:
        if undecodable:
            raise ValueError("body is not JSON")
        return payload

    return SimpleNamespace(status_code=status, json=decode)


@pytest.fixture
def loki(monkeypatch) -> _Loki:
    fake = _Loki({})
    monkeypatch.setattr(monitoring, "resolve_loki_url", lambda: "http://configured-loki:3100")
    monkeypatch.setattr(monitoring.httpx, "get", fake)
    return fake


def test_read_logs_queries_the_configured_loki(loki: _Loki) -> None:
    loki.replies["/query_range"] = _response(
        payload={"data": {"result": [{"stream": {}, "values": [["1700000000000000000", "x"]]}]}}
    )

    records = LokiMonitoringSource().read_logs(_query(run_id="run-1", limit=25))

    assert [record.message for record in records] == ["x"]
    url, params = loki.calls[0]
    assert url == "http://configured-loki:3100/loki/api/v1/query_range"
    assert params is not None
    assert params["limit"] == "25"
    assert params["direction"] == "backward"
    assert params["start"] == str(int(START.timestamp()) * 1_000_000_000)


def test_status_reports_version_and_tolerates_missing_build_info(loki: _Loki) -> None:
    loki.replies.update(
        {"/ready": _response(), "/buildinfo": _response(payload={"version": "3.5"})}
    )
    assert LokiMonitoringSource().log_store_status().version == "3.5"

    loki.replies["/buildinfo"] = _response(status=404)
    status = LokiMonitoringSource().log_store_status()
    assert (status.connected, status.version) == (True, "unknown")


def test_labels_come_from_loki(loki: _Loki) -> None:
    loki.replies["/labels"] = _response(payload={"data": ["level", "job"]})

    assert LokiMonitoringSource().log_labels() == ["level", "job"]
    assert loki.calls == [("http://configured-loki:3100/loki/api/v1/labels", None)]


def test_failures_become_log_store_errors(loki: _Loki) -> None:
    source = LokiMonitoringSource()

    loki.replies["/query_range"] = _response(status=503)
    with pytest.raises(LogStoreResponseError, match="answered 503"):
        source.read_logs(_query())

    loki.replies["/query_range"] = _response(undecodable=True)
    with pytest.raises(LogStoreResponseError, match="unreadable"):
        source.read_logs(_query())

    loki.replies["/labels"] = _response(undecodable=True)
    with pytest.raises(LogStoreResponseError, match="unreadable"):
        source.log_labels()

    loki.replies["/ready"] = httpx.ConnectError("refused")
    with pytest.raises(LogStoreUnavailableError):
        source.log_store_status()


def test_links_point_at_loki_logs(monkeypatch) -> None:
    for key in ("LOKI_PUBLIC_URL", "LOKI_PORT", "LOKI_LOGS_PATH"):
        monkeypatch.delenv(key, raising=False)
    service = SimpleNamespace(
        env_vars={"LOKI_PORT": {"default": 3100}, "LOKI_LOGS_PATH": {"default": "/logs"}},
        source_path=None,
    )
    monkeypatch.setattr("phlo.application.observability._discover_service", lambda name: service)
    source = LokiMonitoringSource()

    assert source.logs_query_link("dagster") == "http://localhost:3100/logs?service=dagster"
    assert source.logs_query_link() == "http://localhost:3100/logs"
    assert source.dashboard_links() == []
    assert source.metrics_query_link("up") is None
