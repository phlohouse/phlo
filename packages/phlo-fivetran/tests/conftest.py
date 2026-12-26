"""A fake Fivetran REST API, served over real HTTP, for phlo-fivetran's tests.

It follows Fivetran's v1 API reference: Basic auth with an API key and
secret, the ``{"code", "message", "data"}`` envelope, cursor paging with
``items`` and ``next_cursor``, connection details with ``status.sync_state``
and top-level ``succeeded_at``/``failed_at``, schema configs keyed by source
names with ``name_in_destination``, and ``POST /connections/{id}/sync`` with
``force``. A sync finishes after a set number of status reads, succeeding or
failing as the test asks.

Run it on its own to point a real project at it:
``python conftest.py --port 8765`` (key ``fake-key``, secret ``fake-secret``).
``POST /_fake/scheduled-sync/<id>`` (body ``{"failed": true}`` for a failure)
pretends Fivetran ran a scheduled sync; ``POST /_fake/outcome`` with
``{"outcome": "failure"}`` makes the next started sync fail.
"""

from __future__ import annotations

import base64
import copy
import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

API_KEY = "fake-key"
API_SECRET = "fake-secret"


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _schema_config(tables: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "enable_new_by_default": True,
        "schema_change_handling": "ALLOW_ALL",
        "schemas": tables,
    }


def default_connections() -> dict[str, dict[str, Any]]:
    """Return two connections: a Salesforce one and a paused Postgres one."""
    earlier = (datetime.now(UTC) - timedelta(days=1)).isoformat().replace("+00:00", "Z")
    return {
        "sf_conn": {
            "connection": {
                "id": "sf_conn",
                "service": "salesforce",
                "schema": "salesforce",
                "group_id": "grp_lake",
                "paused": False,
                "schedule_type": "manual",
                "sync_frequency": 360,
                "succeeded_at": earlier,
                "failed_at": None,
                "status": {
                    "setup_state": "connected",
                    "schema_status": "ready",
                    "sync_state": "scheduled",
                    "update_state": "on_schedule",
                    "is_historical_sync": False,
                    "tasks": [],
                    "warnings": [],
                },
            },
            "schemas": _schema_config(
                {
                    "salesforce": {
                        "name_in_destination": "salesforce",
                        "enabled": True,
                        "tables": {
                            "Account": {"name_in_destination": "account", "enabled": True},
                            "Opportunity": {
                                "name_in_destination": "opportunity",
                                "enabled": True,
                            },
                            "Task": {"name_in_destination": "task", "enabled": False},
                        },
                    }
                }
            ),
        },
        "pg_conn": {
            "connection": {
                "id": "pg_conn",
                "service": "postgres",
                "schema": "app",
                "group_id": "grp_lake",
                "paused": True,
                "schedule_type": "auto",
                "succeeded_at": None,
                "failed_at": None,
                "status": {
                    "setup_state": "connected",
                    "sync_state": "paused",
                    "update_state": "on_schedule",
                    "tasks": [],
                    "warnings": [],
                },
            },
            "schemas": _schema_config(
                {
                    "public": {
                        "name_in_destination": "app_public",
                        "enabled": True,
                        "tables": {"users": {"name_in_destination": "users", "enabled": True}},
                    },
                    "audit": {
                        "name_in_destination": "app_audit",
                        "enabled": False,
                        "tables": {"log": {"name_in_destination": "log", "enabled": True}},
                    },
                }
            ),
        },
    }


class FakeFivetran:
    """State and behaviour of the fake API; ``url`` is its base URL once started."""

    def __init__(self) -> None:
        self.connections = default_connections()
        self.groups = [{"id": "grp_lake", "name": "lake", "created_at": _now()}]
        self.destinations = {
            "grp_lake": {"id": "grp_lake", "service": "managed_data_lake", "region": "GCP_US"}
        }
        self.requests: list[tuple[str, str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.sync_polls = 2
        self.next_outcome = "success"
        self.rate_limit_next = 0
        self.server_errors_next = 0
        self.page_size: int | None = None
        self._pending: dict[str, int] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self.url = ""

    # -- test helpers -------------------------------------------------------
    def connection(self, connection_id: str) -> dict[str, Any]:
        return self.connections[connection_id]["connection"]

    def finish_scheduled_sync(self, connection_id: str, *, failed: bool = False) -> None:
        """Pretend Fivetran ran a sync on its own schedule."""
        connection = self.connection(connection_id)
        connection["failed_at" if failed else "succeeded_at"] = _now()

    def posted(self, path_suffix: str) -> list[Any]:
        return [
            body
            for method, path, body in self.requests
            if method == "POST" and path.endswith(path_suffix)
        ]

    # -- API behaviour ------------------------------------------------------
    def handle(self, method: str, raw_path: str, headers: Any, body: Any) -> tuple[int, dict, dict]:
        parsed = urlparse(raw_path)
        path = parsed.path
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        with self._lock:
            if method == "POST" and path.startswith("/_fake/"):
                return self._control(path.split("/")[2:], body or {})
            self.requests.append((method, path, body))
            self.headers.append(dict(headers.items()))
            expected = "Basic " + base64.b64encode(f"{API_KEY}:{API_SECRET}".encode()).decode()
            if headers.get("Authorization") != expected:
                return 401, {}, {"code": "AuthFailed", "message": "Invalid API key or secret"}
            if self.rate_limit_next:
                self.rate_limit_next -= 1
                return (
                    429,
                    {"Retry-After": "0"},
                    {"code": "TooManyRequests", "message": "Rate limit"},
                )
            if self.server_errors_next:
                self.server_errors_next -= 1
                return 503, {}, {"code": "ServiceUnavailable", "message": "Try again"}
            parts = [part for part in path.split("/") if part]
            if parts[:1] != ["v1"]:
                return 404, {}, {"code": "NotFound", "message": "Unknown path"}
            parts = parts[1:]
            if method == "GET" and parts == ["groups"]:
                return 200, {}, self._page(self.groups, query)
            if method == "GET" and parts == ["connections"]:
                items = [copy.deepcopy(entry["connection"]) for entry in self.connections.values()]
                if query.get("group_id"):
                    items = [item for item in items if item["group_id"] == query["group_id"]]
                return 200, {}, self._page(items, query)
            if method == "GET" and len(parts) == 2 and parts[0] == "destinations":
                destination = self.destinations.get(parts[1])
                if destination is None:
                    return 404, {}, {"code": "NotFound_Destination", "message": "No destination"}
                return 200, {}, {"code": "Success", "data": destination}
            if len(parts) >= 2 and parts[0] == "connections":
                entry = self.connections.get(parts[1])
                if entry is None:
                    return (
                        404,
                        {},
                        {
                            "code": "NotFound_Connection",
                            "message": f"Connection with id '{parts[1]}' doesn't exist",
                        },
                    )
                if method == "GET" and len(parts) == 2:
                    self._advance(parts[1])
                    return 200, {}, {"code": "Success", "data": copy.deepcopy(entry["connection"])}
                if method == "GET" and parts[2:] == ["schemas"]:
                    return 200, {}, {"code": "Success", "data": copy.deepcopy(entry["schemas"])}
                if method == "POST" and parts[2:] == ["sync"]:
                    return self._sync(parts[1], bool((body or {}).get("force", False)))
            return 404, {}, {"code": "NotFound", "message": "Unknown path"}

    def _control(self, parts: list[str], body: dict[str, Any]) -> tuple[int, dict, dict]:
        """Drive the fake from outside, for runs against a real project."""
        if parts[:1] == ["scheduled-sync"] and len(parts) == 2:
            self.finish_scheduled_sync(parts[1], failed=bool(body.get("failed")))
        elif parts == ["outcome"]:
            self.next_outcome = str(body.get("outcome") or "success")
        else:
            return 404, {}, {"code": "NotFound", "message": "Unknown control"}
        return 200, {}, {"code": "Success"}

    def _page(self, items: list[dict], query: dict[str, str]) -> dict[str, Any]:
        limit = int(query.get("limit") or 100)
        if self.page_size:
            limit = min(limit, self.page_size)
        start = int(query.get("cursor") or 0)
        page = items[start : start + limit]
        next_cursor = str(start + limit) if start + limit < len(items) else None
        data: dict[str, Any] = {"items": page}
        if next_cursor:
            data["next_cursor"] = next_cursor
        return {"code": "Success", "data": data}

    def _sync(self, connection_id: str, force: bool) -> tuple[int, dict, dict]:
        connection = self.connection(connection_id)
        status = connection["status"]
        if connection["paused"]:
            return 400, {}, {"code": "InvalidState", "message": "Connection is paused"}
        if status["setup_state"] != "connected":
            return 400, {}, {"code": "InvalidState", "message": "Connection setup is incomplete"}
        if status["sync_state"] == "syncing" and not force:
            return 200, {}, {"code": "Success", "message": "Sync is already running"}
        status["sync_state"] = "syncing"
        self._pending[connection_id] = self.sync_polls
        return (
            200,
            {},
            {
                "code": "Success",
                "message": f"Sync has been successfully triggered for connection with id '{connection_id}'",
            },
        )

    def _advance(self, connection_id: str) -> None:
        if connection_id not in self._pending:
            return
        self._pending[connection_id] -= 1
        if self._pending[connection_id] > 0:
            return
        del self._pending[connection_id]
        connection = self.connection(connection_id)
        connection["status"]["sync_state"] = "scheduled"
        if self.next_outcome == "failure":
            connection["failed_at"] = _now()
            connection["status"]["tasks"] = [
                {"code": "reconnect", "message": "Salesforce token expired"}
            ]
        else:
            connection["succeeded_at"] = _now()

    # -- server -------------------------------------------------------------
    def start(self, port: int = 0, host: str = "127.0.0.1") -> FakeFivetran:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _respond(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                status, extra, payload = fake.handle(method, self.path, self.headers, body)
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in extra.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._respond("GET")

            def do_POST(self) -> None:
                self._respond("POST")

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer((host, port), Handler)
        threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.001}, daemon=True
        ).start()
        self.url = f"http://{host}:{self._server.server_address[1]}"
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


@pytest.fixture
def fake_fivetran(monkeypatch: pytest.MonkeyPatch, tmp_path: Any):
    """Serve real HTTP requests while polling advances a virtual clock."""
    from phlo_fivetran.client import FivetranClient
    from phlo_fivetran.settings import get_settings

    initialize = FivetranClient.__init__

    def initialize_without_waiting(self, *args, **kwargs):
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        kwargs.setdefault("sleep", advance)
        kwargs.setdefault("clock", lambda: elapsed)
        initialize(self, *args, **kwargs)

    monkeypatch.setattr(FivetranClient, "__init__", initialize_without_waiting)
    fake = FakeFivetran().start()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("FIVETRAN_API_URL", fake.url)
    monkeypatch.setenv("FIVETRAN_POLL_INTERVAL_SECONDS", "1")
    monkeypatch.setenv("FIVETRAN_API_KEY", API_KEY)
    monkeypatch.setenv("FIVETRAN_API_SECRET", API_SECRET)
    get_settings.cache_clear()
    yield fake
    fake.stop()
    get_settings.cache_clear()


@pytest.fixture
def fast_client(fake_fivetran: FakeFivetran):
    """Return a client against the fake API that never really sleeps."""
    from phlo_fivetran.client import FivetranClient
    from phlo_fivetran.settings import FivetranSettings

    def build(key: str = API_KEY, secret: str = API_SECRET, **kwargs: Any) -> FivetranClient:
        settings = FivetranSettings(
            fivetran_api_url=fake_fivetran.url, fivetran_poll_interval_seconds=1
        )
        return FivetranClient(key, secret, settings=settings, **kwargs)

    return build


if __name__ == "__main__":
    import argparse
    import time

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--sync-polls", type=int, default=3)
    arguments = parser.parse_args()
    server = FakeFivetran()
    server.sync_polls = arguments.sync_polls
    server.start(arguments.port, arguments.host)
    print(f"Fake Fivetran API on {server.url}", flush=True)
    while True:
        time.sleep(3600)
