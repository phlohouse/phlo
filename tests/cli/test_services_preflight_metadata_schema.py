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
