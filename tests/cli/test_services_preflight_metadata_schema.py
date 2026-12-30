"""The Observatory development wait gates only on schema steps stores cannot apply."""

from __future__ import annotations

import json
from subprocess import CompletedProcess
from typing import TYPE_CHECKING

import click
import pytest

from phlo.cli.commands.services import preflight

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("returncode", "state", "blocked"),
    [
        (0, "current", False),
        # Additive steps: each store applies its own when it first connects.
        (1, "pending", False),
        (1, "migration-required", True),
        (2, "error", True),
    ],
)
def test_metadata_schema_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, returncode: int, state: str, blocked: bool
) -> None:
    monkeypatch.setattr(preflight, "compose_base_cmd", lambda **_kw: ["docker", "compose"])
    monkeypatch.setattr(preflight, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        preflight,
        "run_command",
        lambda cmd, **_kw: CompletedProcess(cmd, returncode, stdout=json.dumps({"state": state})),
    )
    # Past the schema gate the wait gives up at once, with its own message.
    monkeypatch.setattr(preflight, "load_project_model", lambda _root: _NoAuth())
    clock = iter((0, 1000))
    monkeypatch.setattr(preflight, "monotonic", lambda: next(clock))

    with pytest.raises(click.ClickException) as raised:
        preflight.wait_observatory_development(
            tmp_path / ".phlo", "dev", "http://api", "http://ui", timeout=1
        )

    assert ("needs a migration with writers stopped" in raised.value.message) is blocked
    assert ("Observatory is not ready" in raised.value.message) is not blocked


class _NoAuth:
    authentication = None


def test_check_that_cannot_run_says_so_and_uses_the_api_process_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(preflight, "compose_base_cmd", lambda **_kw: ["docker", "compose"])
    monkeypatch.setattr(preflight, "get_project_name", lambda: "demo")

    def run(cmd, **_kw):
        seen.append(cmd)
        return CompletedProcess(
            cmd, 1, stdout="", stderr="/usr/local/bin/python: No module named phlo.metadata_schema"
        )

    monkeypatch.setattr(preflight, "run_command", run)
    with pytest.raises(click.ClickException) as raised:
        preflight.wait_observatory_development(
            tmp_path / ".phlo", "dev", "http://api", "http://ui", timeout=1
        )
    assert "needs a migration" not in raised.value.message
    assert "No module named phlo.metadata_schema" in raised.value.message
    # The check runs with PID 1's PYTHONPATH, so dev mode checks the mounted sources.
    exec_at = seen[0].index("phlo-api") + 1
    assert seen[0][exec_at : exec_at + 2] == ["sh", "-c"]
    assert "/proc/1/environ" in seen[0][exec_at + 2]


@pytest.mark.parametrize("title", ["Home · phlo", "Overview · phlo"])
def test_each_dashboard_request_gets_the_time_left_before_the_deadline(
    monkeypatch: pytest.MonkeyPatch, title: str
) -> None:
    """A slow page may use the time left, and no request runs past the deadline.

    The image can be older than the CLI, so its first page can have another name.
    """
    clock = iter([100.0, 160.0, 200.0, 279.5, 400.0])
    monkeypatch.setattr(preflight, "monotonic", lambda: next(clock))
    timeouts: list[float] = []

    class _Response:
        status_code = 200
        headers = {"content-type": "text/html"}
        text = f"<title>{title}</title>"

        def __init__(self, body: dict) -> None:
            self._body = body

        def json(self) -> dict:
            return self._body

    bodies = iter(
        [
            {"subject": "dev_user"},
            {"default_environment": "dev"},
            {
                "env": "dev",
                "capabilities": {
                    "orchestration": [{"state": "ready"}],
                    "incidents": [{"state": "ready"}],
                },
            },
            {"env": "dev"},
            {},
        ]
    )

    class _Client:
        def get(self, _url, *, params, timeout):
            timeouts.append(timeout)
            return _Response(next(bodies))

    checks = preflight._observe_local_dashboard(
        _Client(), "dev", "http://api", "http://ui", development=True, deadline=280.0
    )

    assert checks is not None
    assert timeouts == [180.0, 120.0, 80.0, 1.0, 1.0]
