"""What every command-line test needs."""

from __future__ import annotations

from subprocess import CompletedProcess

import pytest

from phlo.cli.commands.services import running
from phlo.hostjobs.helper import JOB_ENV


@pytest.fixture(autouse=True)
def no_helper_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting services starts the helper on the host, which would outlive the test."""
    monkeypatch.setenv(JOB_ENV, "a-test")


@pytest.fixture(autouse=True)
def compose_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Adding and removing services asks the container engine; here none of them answers."""
    calls: list[list[str]] = []

    def no_engine(cmd: list[str], **_kwargs: object) -> CompletedProcess[str]:
        calls.append(list(cmd))
        return CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(running, "run_compose", no_engine)
    return calls
