"""The opt-in query audit log renders only when phlo.yaml asks, and its sink keeps what Trino reports."""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from importlib.resources import files
from typing import TYPE_CHECKING

import pytest
import yaml
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.services import ServiceDiscovery

from phlo_trino.query_audit import parse_audit_log

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

BUNDLED_CONFIG = files("phlo_trino").joinpath("config.properties").read_text(encoding="utf-8")
SINK_SOURCE = files("phlo_trino").joinpath("audit/sink.py")


def _config(audit_log: object) -> dict:
    return {"name": "p", "trino": {"audit_log": audit_log}}


def _plan(project: Path, service: str, config: dict | None):
    if config is not None:
        (project / "phlo.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return prepare_service_files([ServiceDiscovery().discover()[service]], project / ".phlo")


def test_block_is_off_unless_set() -> None:
    assert parse_audit_log({}) is None
    assert parse_audit_log({"trino": {}}) is None
    assert parse_audit_log(_config(None)) is None
    assert parse_audit_log(_config(False)) is None
    assert parse_audit_log(_config(True)) is not None
    assert parse_audit_log(_config({})) is not None
    block = parse_audit_log(_config({"retention_days": 30}))
    assert block is not None
    assert block.retention_days == 30


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"retention_days": 0}, "trino.audit_log.retention_days"),
        ({"retention_days": "30"}, "trino.audit_log.retention_days"),
        ({"keep": 3}, "trino.audit_log.keep"),
        ("yes", "trino.audit_log: must be true or a mapping"),
    ],
)
def test_invalid_block_names_the_key(value: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_audit_log(_config(value))


def test_default_project_is_unchanged(tmp_path: Path) -> None:
    trino = _plan(tmp_path, "trino", None)
    assert all(content is None for _, content in trino.files.values())
    assert not trino.overridden
    preview = _plan(tmp_path, "trino-preview", None)
    assert all(content is None for _, content in preview.files.values())
    assert not preview.overridden


def test_audit_plan_registers_the_listener_on_both_trinos(tmp_path: Path) -> None:
    trino = _plan(tmp_path, "trino", _config({"retention_days": 7}))
    trino.write()
    state = tmp_path / ".phlo" / "trino"
    config = (state / "config.properties").read_text()
    assert config.startswith(BUNDLED_CONFIG.rstrip("\n"))
    assert "event-listener.config-files=/etc/trino/audit-listener.properties" in config
    listener = (state / "audit-listener.properties").read_text()
    assert "event-listener.name=http" in listener
    assert "http-event-listener.log-completed=true" in listener
    assert "http-event-listener.log-created=false" in listener
    assert "connect-ingest-uri=http://trino-audit:8080/events?engine=trino\n" in listener

    preview = _plan(tmp_path, "trino-preview", None)
    preview.write()
    preview_dir = tmp_path / ".phlo" / "trino-preview"
    assert "engine=trino-preview" in (preview_dir / "audit-listener.properties").read_text()
    template = (preview_dir / "config.properties.template").read_text()
    assert "event-listener.config-files=/etc/trino/audit-listener.properties" in template
    assert "query.max-run-time=20s" in template
    entrypoint = (preview_dir / "entrypoint.sh").read_text()
    assert 'cp "$templates/audit-listener.properties" "$config/"' in entrypoint

    # Turning it off again restores the bundled files and removes the listener files.
    _plan(tmp_path, "trino", {"name": "p"}).write()
    _plan(tmp_path, "trino-preview", None).write()
    assert (state / "config.properties").read_text() == BUNDLED_CONFIG
    assert not (state / "audit-listener.properties").exists()
    assert not (preview_dir / "audit-listener.properties").exists()
    assert "audit-listener" not in (preview_dir / "entrypoint.sh").read_text()


def test_sink_settings_carry_the_retention(tmp_path: Path) -> None:
    plan = _plan(tmp_path, "trino-audit", _config({"retention_days": 90}))
    plan.write()
    settings = json.loads((tmp_path / ".phlo" / "trino-audit" / "settings.json").read_text())
    assert settings == {"retention_days": 90}
    plan = _plan(tmp_path, "trino-audit", _config(True))
    plan.write()
    assert json.loads((tmp_path / ".phlo" / "trino-audit" / "settings.json").read_text()) == {}


def test_sink_joins_the_stack_only_when_enabled() -> None:
    discovery = ServiceDiscovery()
    known = discovery.discover()
    selected = [known["trino"]]
    available = list(known.values())

    def names(config: dict | None) -> set[str]:
        expanded = ServiceManifestResolver.expand_dependencies(
            selected, available_services=available, project_config=config
        )
        return {service.name for service in expanded}

    assert "trino-audit" not in names({"name": "p"})
    assert "trino-audit" not in names(_config(False))
    assert "trino-audit" in names(_config(True))
    assert "trino-audit" in names(_config({}))
    assert "trino-audit" in names(_config({"retention_days": 3}))
    # Callers with no project config (starting an already generated stack) are not gated.
    assert "trino-audit" in names(None)


# --- the sink itself -------------------------------------------------------------------


@pytest.fixture
def sink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("AUDIT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUDIT_SETTINGS", str(tmp_path / "settings.json"))
    spec = importlib.util.spec_from_file_location("trino_audit_sink", str(SINK_SOURCE))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "data").mkdir()
    return module


def _event(*, user: str = "alice", failed: bool = False) -> dict:
    """A QueryCompletedEvent shaped like the ones Trino 484 posts."""
    event: dict = {
        "metadata": {
            "queryId": "20261203_101500_00001_abcde",
            "query": "SELECT * FROM iceberg.raw.t",
            "queryState": "FAILED" if failed else "FINISHED",
            "tables": [{"catalog": "iceberg", "schema": "raw", "table": "t"}],
        },
        "statistics": {
            "cpuTime": 0.25,
            "wallTime": 1.5,
            "processedInputRows": 42,
            "processedInputBytes": 2048,
            "outputRows": 1,
            "writtenRows": 0,
            "peakUserMemoryBytes": 1024,
        },
        "context": {
            "user": user,
            "principal": user,
            "source": "trino-cli",
            "queryType": "SELECT",
            "remoteClientAddress": "172.18.0.9",
        },
        "createTime": "2026-12-03T10:15:00.123456789Z",
        "endTime": "2026-12-03T10:17:03.623456789Z",
    }
    if failed:
        event["failureInfo"] = {
            "errorCode": {"code": 47, "name": "TABLE_NOT_FOUND", "type": "USER_ERROR"},
            "failureMessage": "Table 'iceberg.raw.nope' does not exist",
        }
    return event


def test_record_has_who_what_when_and_how_long(sink: ModuleType) -> None:
    record = sink.to_record(_event(), "trino")
    assert record["timestamp"] == "2026-12-03T10:17:03.623Z"
    assert record["user"] == "alice"
    assert record["sql"] == "SELECT * FROM iceberg.raw.t"
    assert record["tables"] == ["iceberg.raw.t"]
    assert record["query_type"] == "SELECT"
    assert record["status"] == "ok"
    assert record["duration_ms"] == 123500
    assert record["wall_ms"] == 1500
    assert record["cpu_ms"] == 250
    assert (record["rows"], record["bytes"], record["output_rows"]) == (42, 2048, 1)
    assert record["engine"] == "trino"
    assert record["error_name"] is None


def test_failed_query_keeps_the_error(sink: ModuleType) -> None:
    record = sink.to_record(_event(failed=True), "trino-preview")
    assert record["status"] == "error"
    assert record["error_name"] == "TABLE_NOT_FOUND"
    assert record["error_type"] == "USER_ERROR"
    assert "does not exist" in record["error_message"]
    assert record["engine"] == "trino-preview"


def test_durations_accept_numbers_and_iso_text(sink: ModuleType) -> None:
    assert sink.millis("PT0.5S") == 500
    assert sink.millis("PT1H2M3S") == 3723000
    assert sink.millis("P1DT1S") == 86401000
    assert sink.millis(2) == 2000
    assert sink.millis("soon") is None
    assert sink.millis(None) is None


def _post(port: int, path: str, body: bytes) -> int:
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code


def test_sink_stores_posted_events_and_rejects_bad_ones(sink: ModuleType, tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), sink.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        assert _post(port, "/events?engine=trino", json.dumps(_event()).encode()) == 204
        failed = json.dumps(_event(user="bob", failed=True)).encode()
        assert _post(port, "/events?engine=trino-preview", failed) == 204
        assert _post(port, "/events?engine=other", b"{}") == 404
        assert _post(port, "/elsewhere", b"{}") == 404
        assert _post(port, "/events", b"not json") == 400
        assert _post(port, "/events", b"[1]") == 400
        assert _post(port, "/events", b"") == 400
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            raw.sendall(b"POST /events HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n")
            assert raw.recv(64).startswith(b"HTTP/1.0 400")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as response:
            assert response.status == 200
    finally:
        server.shutdown()
        server.server_close()
    lines = (tmp_path / "data" / "queries-2026-12-03.jsonl").read_text().splitlines()
    records = [json.loads(line) for line in lines]
    assert [(r["user"], r["status"], r["engine"]) for r in records] == [
        ("alice", "ok", "trino"),
        ("bob", "error", "trino-preview"),
    ]


def test_retention_deletes_only_expired_days(sink: ModuleType, tmp_path: Path) -> None:
    data = tmp_path / "data"
    today = datetime.now(UTC).date()
    names = {
        "old": f"queries-{(today - timedelta(days=40)).isoformat()}.jsonl",
        "recent": f"queries-{(today - timedelta(days=3)).isoformat()}.jsonl",
        "today": f"queries-{today.isoformat()}.jsonl",
    }
    for name in names.values():
        (data / name).write_text("{}\n")
    (data / "notes.txt").write_text("keep")

    sink.prune()  # no setting: keep everything
    assert all((data / name).exists() for name in names.values())

    (tmp_path / "settings.json").write_text(json.dumps({"retention_days": 30}))
    sink.prune()
    assert not (data / names["old"]).exists()
    assert (data / names["recent"]).exists()
    assert (data / names["today"]).exists()
    assert (data / "notes.txt").exists()


def test_audit_listener_keeps_preview_guardrail_limits(tmp_path: Path) -> None:
    config = {
        "name": "p",
        "trino": {
            "audit_log": True,
            "guardrails": {"preview": {"query_max_run_time": "60s"}},
        },
    }
    _plan(tmp_path, "trino-preview", config).write()
    template = (tmp_path / ".phlo" / "trino-preview" / "config.properties.template").read_text()
    assert "query.max-run-time=60s" in template
    assert "event-listener.config-files=" in template
