"""A stand-in for Jira's REST API over HTTP, for phlo-jira's tests.

It follows version 2 of Jira's reference for the two calls that phlo makes: listing projects,
and making an issue. Run it on its own to point a real project at it:
``python conftest.py --port 8766`` (account ``ann@example.com``, token ``fake-token``).
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

EMAIL = "ann@example.com"
TOKEN = "fake-token"
CLOUD = f"Basic {base64.b64encode(f'{EMAIL}:{TOKEN}'.encode()).decode()}"


class FakeJira(ThreadingHTTPServer):
    """Keeps the issues that were made. ``refuse`` is the next answer to give instead."""

    daemon_threads = True

    def __init__(self, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.issues: list[dict[str, Any]] = []
        self.refuse: tuple[int, dict[str, str], Any] | None = None
        self.projects = [
            {"key": "DATA", "name": "Shop data"},
            {"key": "WEB", "name": "Website"},
            {"key": "OLD", "name": "Old things", "archived": True},
        ]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class _Handler(BaseHTTPRequestHandler):
    server: FakeJira

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the test output quiet."""

    def _answer(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        sent = json.dumps(body).encode()
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(sent)))
        self.end_headers()
        self.wfile.write(sent)

    def _refused(self) -> bool:
        if self.headers["Authorization"] not in {CLOUD, f"Bearer {TOKEN}"}:
            self._answer(401, {"errorMessages": ["You are not authenticated."]})
            return True
        if self.server.refuse:
            status, headers, body = self.server.refuse
            self._answer(status, body, headers)
            return True
        return False

    def do_GET(self) -> None:
        if self._refused():
            return
        if self.path != "/rest/api/2/project":
            self._answer(404, {"errorMessages": ["Not found"]})
            return
        self._answer(200, self.server.projects)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self._refused():
            return
        fields = body["fields"]
        if fields["issuetype"]["name"] not in {"Task", "Bug"}:
            self._answer(
                400, {"errorMessages": [], "errors": {"issuetype": "Specify a valid issue type"}}
            )
            return
        key = f"{fields['project']['key']}-{17 + len(self.server.issues)}"
        self.server.issues.append(fields)
        self._answer(201, {"id": "10000", "key": key, "self": f"{self.server.url}/x"})


@pytest.fixture
def jira(monkeypatch: pytest.MonkeyPatch):
    """Run the stand-in, and point phlo at it with a token."""
    server = FakeJira()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("JIRA_URL", server.url)
    monkeypatch.setenv("JIRA_EMAIL", EMAIL)
    monkeypatch.setenv("JIRA_API_TOKEN", TOKEN)
    yield server
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    FakeJira(parser.parse_args().port).serve_forever()
