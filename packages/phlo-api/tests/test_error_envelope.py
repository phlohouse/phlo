"""Contract tests for typed phlo-api error reporting.

Mounted routers report failures through HTTP status codes and the shared
error envelope ({"error": {"code", "message"}}) instead of HTTP 200 error
payloads. These tests walk the mounted app for `| dict` response-model
unions and pin per-route failure behavior for the sites converted away from
`return {"error": ...}`.
"""

from __future__ import annotations

import json
import types
import typing

import pytest
from fastapi.routing import APIRoute
from phlo.capabilities import LogStoreResponseError, LogStoreUnavailableError, MonitoringSourceSpec
from security_test_support import authenticated_client

from phlo_api import main
from phlo_api.api import maintenance, observability
from phlo_api.errors import BackendUnavailableError
from phlo_api.main import app
from phlo_api.observatory_api import logs
from phlo_api.route_table import app_routes

_SECRET = "secret-internal-path-/srv/phlo"


def _raises_runtime(*args: object, **kwargs: object) -> typing.NoReturn:
    raise RuntimeError(_SECRET)


def _response_model_unions_in_bare_dict(model: object) -> bool:
    if typing.get_origin(model) not in (typing.Union, types.UnionType):
        return False
    return any(arg is dict or typing.get_origin(arg) is dict for arg in typing.get_args(model))


def test_no_mounted_route_response_model_unions_in_a_bare_dict() -> None:
    offenders = []
    for entry in app_routes(app):
        route = entry.route
        if not isinstance(route, APIRoute):
            continue
        model = route.response_model
        if model is not None and _response_model_unions_in_bare_dict(model):
            offenders.append(f"{sorted(route.methods)} {entry.path}")
    assert offenders == []


_OBSERVABILITY_PATHS = [
    "/api/v1/observability/health",
    "/api/v1/observability/services",
    "/api/v1/observability/metrics",
    "/api/v1/observability/alerts",
    "/api/v1/observability/dashboards",
    "/api/v1/observability/links/logs",
    "/api/v1/observability/links/metrics",
    "/api/v1/observability/traces/runs/run-1",
    "/api/v1/observability/traces",
]


@pytest.mark.parametrize("path", _OBSERVABILITY_PATHS)
def test_observability_backend_failure_returns_typed_503(path: str, monkeypatch) -> None:
    """A broken backend yields the 503 envelope without exception text."""
    monkeypatch.setattr(observability, "_resolve_observability_backend", _raises_runtime)

    response = authenticated_client("admin").get(path)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"
    assert _SECRET not in response.text


@pytest.mark.parametrize(
    "path",
    ["/api/v1/maintenance/status", "/api/v1/maintenance/metrics"],
)
def test_maintenance_backend_failure_returns_typed_503(path: str, monkeypatch) -> None:
    monkeypatch.setattr(maintenance, "_resolve_maintenance_read_model", _raises_runtime)

    response = authenticated_client("admin").get(path)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"
    assert _SECRET not in response.text


_LOKI_PATHS = [
    "/api/v1/logs/query?start=2024-01-01T00:00:00Z&end=2024-01-01T01:00:00Z",
    "/api/v1/logs/runs/run-1",
    "/api/v1/logs/assets/raw/orders",
    "/api/v1/logs/labels",
]


class _FailingLogReader:
    """A log reader whose every call fails with the given error."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def log_store_status(self) -> typing.NoReturn:
        raise self._error

    def read_logs(self, query: object) -> typing.NoReturn:
        raise self._error

    def log_labels(self) -> typing.NoReturn:
        raise self._error


def _install_log_reader(monkeypatch, error: Exception) -> None:
    specs = [MonitoringSourceSpec(name="tool", provider=_FailingLogReader(error))]
    monkeypatch.setattr("phlo.application.observability.monitoring_sources", lambda: specs)


@pytest.mark.parametrize("path", _LOKI_PATHS)
def test_log_store_failure_returns_typed_503(path: str, monkeypatch) -> None:
    """A log store that cannot be reached yields the 503 envelope, not internals."""
    _install_log_reader(monkeypatch, LogStoreUnavailableError(_SECRET))

    response = authenticated_client("admin").get(path)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"
    assert _SECRET not in response.text


def test_no_log_store_returns_typed_503(monkeypatch) -> None:
    monkeypatch.setattr("phlo.application.observability.monitoring_sources", list)
    monkeypatch.setattr(logs, "monitoring_sources", list)

    response = authenticated_client("admin").get("/api/v1/logs/connection")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"


def test_log_store_connection_failure_returns_typed_503(monkeypatch) -> None:
    _install_log_reader(monkeypatch, RuntimeError(_SECRET))

    response = authenticated_client("admin").get("/api/v1/logs/connection")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"
    assert _SECRET not in response.text


def test_log_store_upstream_error_returns_typed_502(monkeypatch) -> None:
    _install_log_reader(monkeypatch, LogStoreResponseError(_SECRET))

    response = authenticated_client("admin").get("/api/v1/logs/connection")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "bad_gateway"
    assert _SECRET not in response.text


def test_log_stream_initial_failure_returns_typed_503(monkeypatch) -> None:
    async def fail_query(**kwargs: object) -> typing.NoReturn:
        raise BackendUnavailableError("The log store is unavailable.")

    monkeypatch.setattr(logs, "fetch_run_log_entries", fail_query)

    response = authenticated_client("admin").get("/api/v1/logs/runs/run-1/stream")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"


def test_a_backend_failure_leaves_its_cause_in_the_log_only(monkeypatch) -> None:
    async def fail_query(**kwargs: object) -> typing.NoReturn:
        raise BackendUnavailableError("The log store is unavailable.") from OSError("refused")

    seen: list[dict[str, object]] = []
    monkeypatch.setattr(logs, "fetch_run_log_entries", fail_query)
    monkeypatch.setattr(main.logger, "warning", lambda event, **fields: seen.append(fields))

    response = authenticated_client("admin").get("/api/v1/logs/runs/run-1/stream")

    assert "refused" not in response.text
    assert [fields["error"] for fields in seen] == ["OSError: refused"]


def test_log_stream_later_failure_uses_safe_sse_error(monkeypatch) -> None:
    calls = 0

    async def query(**kwargs: object) -> logs.LogQueryResult:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise BackendUnavailableError("The log store is unavailable.") from RuntimeError(
                _SECRET
            )
        return logs.LogQueryResult(
            entries=[logs.LogEntry(timestamp="1", level="info", message="first", metadata={})],
            has_more=False,
        )

    monkeypatch.setattr(logs, "fetch_run_log_entries", query)

    response = authenticated_client("admin").get(
        "/api/v1/logs/runs/run-1/stream", params={"interval_seconds": "0.25"}
    )

    assert response.status_code == 200
    assert calls == 2
    assert "event: log\n" in response.text
    assert "event: error\n" in response.text
    error_event = response.text.split("event: error\ndata: ", 1)[1].split("\n", 1)[0]
    assert json.loads(error_event)["error"]["code"] == "backend_unavailable"
    assert _SECRET not in response.text


def test_phlo_api_error_maps_status_code_and_message() -> None:
    exc = BackendUnavailableError("Observability backend is unavailable.")

    assert exc.status_code == 503
    assert exc.code == "backend_unavailable"
    from phlo_api.errors import error_envelope

    assert error_envelope(exc) == {
        "error": {"code": "backend_unavailable", "message": "Observability backend is unavailable."}
    }
