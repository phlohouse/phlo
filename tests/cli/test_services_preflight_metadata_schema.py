"""The Observatory development wait gates only on schema steps stores cannot apply."""

from __future__ import annotations

import json
from pathlib import Path
from subprocess import CompletedProcess

import click
import pytest

from phlo.cli.commands.services import preflight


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


def test_a_slow_dashboard_gets_the_time_left_before_the_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that takes longer than one fixed attempt timeout still counts as ready."""
    monkeypatch.setattr(preflight, "compose_base_cmd", lambda **_kw: ["docker", "compose"])
    monkeypatch.setattr(preflight, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        preflight,
        "run_command",
        lambda cmd, **_kw: CompletedProcess(cmd, 0, stdout=json.dumps({"state": "current"})),
    )
    monkeypatch.setattr(preflight, "load_project_model", lambda _root: _NoAuth())
    monkeypatch.setattr(preflight, "is_local_sign_in", lambda _document: False)
    monkeypatch.setattr(preflight, "_project_document", lambda _root: {})
    monkeypatch.setattr(preflight, "project_env_values", lambda _root: {})
    monkeypatch.setattr(preflight, "_has_generated_preview", lambda _phlo_dir: False)
    monkeypatch.setattr(preflight, "write_sensitive_file", lambda *_args: None)
    monkeypatch.setattr(preflight, "monotonic", lambda: 100.0)

    timeouts: list[float | None] = []

    def observe(client, *_args, **_kwargs):
        timeouts.append(client.timeout.read)
        return {"orchestration": [{"state": "ready"}]}

    monkeypatch.setattr(preflight, "_observe_local_dashboard", observe)
    preflight.wait_observatory_development(
        tmp_path / ".phlo", "dev", "http://api", "http://ui", timeout=180
    )

    assert timeouts == [180.0]
