"""A stand-in for GitHub's REST API over HTTP, for phlo-github's tests.

It follows GitHub's reference for the calls that phlo makes: listing the repositories
of a token, and making, reading, closing and commenting on an issue. Run it on its own to point a real project at it:
``python conftest.py --port 8765`` (token ``fake-token``).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

import pytest

TOKEN = "fake-token"


def _repository(name: str, **more: Any) -> dict[str, Any]:
    return {"full_name": name, "has_issues": True, "archived": False, **more}


class FakeGitHub(ThreadingHTTPServer):
    """Keeps the issues that were made. ``refuse`` is the next answer to give instead."""

    daemon_threads = True

    def __init__(self, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.issues: list[dict[str, Any]] = []
        self.comments: list[tuple[str, str]] = []
        self.refuse: tuple[int, dict[str, str], Any] | None = None
        self.repositories = [
            _repository("acme/website"),
            _repository("acme/shop-data"),
            _repository("acme/old-things", archived=True),
            _repository("acme/no-issues", has_issues=False),
        ]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class _Handler(BaseHTTPRequestHandler):
    server: FakeGitHub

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
        if self.headers["Authorization"] != f"Bearer {TOKEN}":
            self._answer(401, {"message": "Bad credentials"})
            return True
        if self.server.refuse:
            status, headers, body = self.server.refuse
            self._answer(status, body, headers)
            return True
        return False

    def do_GET(self) -> None:
        if self._refused():
            return
        if (issue := self._issue()) is not None:
            self._answer(200, {"state": "open", **issue})
            return
        if urlsplit(self.path).path != "/user/repos":
            self._answer(404, {"message": "Not Found"})
            return
        self._answer(200, self.server.repositories)

    def _issue(self) -> dict[str, Any] | None:
        repository, _, number = self.path.removeprefix("/repos/").partition("/issues/")
        number = number.removesuffix("/comments")
        if not number.isdigit():
            return None
        found = self.server.issues[int(number) - 482 : int(number) - 481]
        return next((one for one in found if one["repository"] == repository), None)

    def do_PATCH(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self._refused():
            return
        if (issue := self._issue()) is None:
            self._answer(404, {"message": "Not Found"})
            return
        issue.update(body)
        self._answer(200, issue)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self._refused():
            return
        if self.path.endswith("/comments") and self._issue() is not None:
            self.server.comments.append((self.path, body["body"]))
            self._answer(201, {"id": 1})
            return
        names = {repo["full_name"] for repo in self.server.repositories}
        repository = self.path.removeprefix("/repos/").removesuffix("/issues")
        if repository not in names:
            self._answer(404, {"message": "Not Found"})
            return
        number = 482 + len(self.server.issues)
        self.server.issues.append({"repository": repository, **body})
        self._answer(
            201,
            {"number": number, "html_url": f"https://github.com/{repository}/issues/{number}"},
        )


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch):
    """Run the stand-in, and point phlo at it with a token."""
    server = FakeGitHub()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GITHUB_ISSUES_API_URL", server.url)
    monkeypatch.setenv("GITHUB_ISSUES_TOKEN", TOKEN)
    yield server
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    FakeGitHub(parser.parse_args().port).serve_forever()
