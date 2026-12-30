"""Exercise the REST API source plugin against a real local HTTP server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from phlo_core.sources.rest_api import RestAPIPlugin

if TYPE_CHECKING:
    from collections.abc import Iterator


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, Any]] = {}
    seen: list[dict[str, Any]] = []

    # reason: http.server dispatches to do_GET by this exact name.
    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        self.seen.append(
            {"path": url.path, "query": parse_qs(url.query), "headers": dict(self.headers)}
        )
        status, payload = self.routes.get(url.path, (404, {"error": "not found"}))
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        return None


@pytest.fixture
def api() -> Iterator[tuple[str, type[_Handler]]]:
    handler = type("Handler", (_Handler,), {"routes": {}, "seen": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", handler
    finally:
        server.shutdown()
        server.server_close()


def test_sends_headers_and_params_and_follows_the_records_path(api) -> None:
    base, handler = api
    handler.routes["/v1/users"] = (200, {"data": {"users": [{"id": 1}, {"id": 2}]}})

    records = list(
        RestAPIPlugin().fetch_data(
            {
                "url": f"{base}/v1/users",
                "headers": {"Authorization": "Bearer token"},
                "params": {"page": 2},
                "records_path": "data.users",
            }
        )
    )

    assert records == [{"id": 1}, {"id": 2}]
    request = handler.seen[0]
    assert request["headers"]["Authorization"] == "Bearer token"
    assert request["query"] == {"page": ["2"]}


def test_wraps_a_single_object_response_as_one_record(api) -> None:
    base, handler = api
    handler.routes["/status"] = (200, {"ok": True})

    assert list(RestAPIPlugin().fetch_data({"url": f"{base}/status"})) == [{"ok": True}]


def test_http_errors_are_raised_not_swallowed(api) -> None:
    base, handler = api
    handler.routes["/broken"] = (503, {"error": "down"})

    with pytest.raises(requests.HTTPError):
        list(RestAPIPlugin().fetch_data({"url": f"{base}/broken"}))


def test_missing_records_path_is_an_error(api) -> None:
    base, handler = api
    handler.routes["/v1/users"] = (200, {"data": {}})

    with pytest.raises(ValueError, match="records_path 'data.users' not found"):
        list(RestAPIPlugin().fetch_data({"url": f"{base}/v1/users", "records_path": "data.users"}))


def test_scalar_payload_is_refused(api) -> None:
    base, handler = api
    handler.routes["/count"] = (200, 42)

    with pytest.raises(ValueError, match="Unsupported payload shape"):
        list(RestAPIPlugin().fetch_data({"url": f"{base}/count"}))


def test_schema_comes_from_config_only() -> None:
    plugin = RestAPIPlugin()

    assert plugin.get_schema({"url": "unused", "schema": {"id": "int"}}) == {"id": "int"}
    assert plugin.get_schema({"url": "unused"}) is None
