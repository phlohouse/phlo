"""Tests the mounted Observatory legacy APIs against stubbed dependencies."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from phlo.capabilities import LogStoreStatus, MonitoringSourceSpec
from security_test_support import authenticated_client

from phlo_api.observatory_api import (
    extension_settings,
    extensions,
)


class _Response:
    def __init__(self, status_code: int, payload: object, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.reason_phrase = "OK" if status_code < 400 else "Error"

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _AsyncClient:
    calls: list[tuple[str, str, object | None]] = []
    responses: list[_Response] = []

    def __init__(self, **_kwargs: object) -> None:
        pass

    async def __aenter__(self) -> _AsyncClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(
        self, url: str, params: object | None = None, timeout: float | None = None
    ) -> _Response:
        del timeout
        self.calls.append(("GET", url, params))
        return self.responses.pop(0)

    async def post(
        self, url: str, params: object | None = None, json: object | None = None
    ) -> _Response:
        self.calls.append(("POST", url, json if json is not None else params))
        return self.responses.pop(0)

    async def delete(self, url: str, params: object | None = None) -> _Response:
        self.calls.append(("DELETE", url, params))
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def clear_state() -> None:
    _AsyncClient.calls = []
    _AsyncClient.responses = []


def test_extension_handlers_list_details_and_reject_missing_assets(monkeypatch) -> None:
    manifest = SimpleNamespace(
        compat=SimpleNamespace(observatory_min="0.0.0"),
        model_dump=lambda: {"name": "demo"},
    )
    plugin = SimpleNamespace(
        metadata=SimpleNamespace(name="demo"),
        get_manifest=lambda: manifest,
        asset_root=SimpleNamespace(joinpath=lambda *_parts: SimpleNamespace(is_file=lambda: False)),
    )
    monkeypatch.setattr(extensions, "discover_observatory_extensions", lambda: [plugin])
    monkeypatch.setattr(extensions, "_get_observatory_version", lambda: "1.0.0")
    extensions._cached_extensions = None

    assert extensions.list_extensions()["extensions"][0]["manifest"] == {"name": "demo"}
    assert extensions.get_extension("demo")["assets_base_path"].endswith("/demo/assets")
    with pytest.raises(HTTPException) as exc:
        extensions.get_extension_asset(
            "demo", "../secret", SimpleNamespace(add_task=lambda *_: None)
        )
    assert exc.value.status_code == 400


def test_extension_settings_are_the_stored_ones_or_the_defaults(monkeypatch) -> None:
    manifest_settings = SimpleNamespace(scope="extension", defaults={"theme": "dark"})
    extension = SimpleNamespace(get_manifest=lambda: SimpleNamespace(settings=manifest_settings))
    stored: list[object] = []
    service = SimpleNamespace(get=lambda *_args: stored[0] if stored else None)
    monkeypatch.setattr(extension_settings, "get_observatory_extension", lambda _name: extension)
    monkeypatch.setattr(extension_settings, "get_settings_service", lambda: service)

    fetch = extension_settings.fetch_extension_settings
    assert fetch("demo").settings == {"theme": "dark"}
    stored.append(SimpleNamespace(settings={"theme": "light"}, updated_at="2026-06-26T00:00:00"))
    assert fetch("demo").settings == {"theme": "light"}


_SSRF_LOKI_OVERRIDE = "http://169.254.169.254/latest/meta-data/#"

_LOKI_OVERRIDE_ROUTES: tuple[tuple[str, dict[str, str]], ...] = (
    ("/api/v1/logs/connection", {}),
    (
        "/api/v1/logs/query",
        {"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"},
    ),
    ("/api/v1/logs/runs/run-1", {}),
    ("/api/v1/logs/runs/run-1/stream", {"timeout_seconds": "1", "interval_seconds": "0.25"}),
    ("/api/v1/logs/assets/demo/orders", {}),
    ("/api/v1/logs/labels", {}),
)


class _RecordingLogReader:
    """A log reader with a fixed address; nothing a caller sends can change it."""

    def __init__(self) -> None:
        self.calls = 0

    def log_store_status(self) -> LogStoreStatus:
        self.calls += 1
        return LogStoreStatus(connected=True)

    def read_logs(self, query: object) -> list:
        self.calls += 1
        return []

    def log_labels(self) -> list[str]:
        self.calls += 1
        return ["level", "job"]


def test_log_routes_never_take_a_store_address_from_the_caller(monkeypatch) -> None:
    """A caller-supplied address is not a parameter: no DNS, no outbound HTTP."""
    reader = _RecordingLogReader()
    specs = [MonitoringSourceSpec(name="tool", provider=reader)]
    monkeypatch.setattr("phlo.application.observability.monitoring_sources", lambda: specs)

    def fail_dns(_host: str) -> str:
        raise AssertionError("DNS resolution must not run for a request-controlled address")

    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", fail_dns)

    client = authenticated_client("viewer")
    for path, params in _LOKI_OVERRIDE_ROUTES:
        if path.endswith("/stream"):
            continue
        before = reader.calls
        response = client.get(path, params={**params, "loki_url": _SSRF_LOKI_OVERRIDE})
        assert response.status_code == 200, path
        assert reader.calls > before, path
        assert _SSRF_LOKI_OVERRIDE not in response.text


def test_log_labels_come_from_the_installed_log_reader(monkeypatch) -> None:
    specs = [MonitoringSourceSpec(name="tool", provider=_RecordingLogReader())]
    monkeypatch.setattr("phlo.application.observability.monitoring_sources", lambda: specs)

    response = authenticated_client("viewer").get("/api/v1/logs/labels")

    assert response.status_code == 200
    assert response.json() == {"labels": ["level", "job"]}


class _UndecodableResponse(_Response):
    def json(self) -> object:
        raise ValueError("body is not JSON")
