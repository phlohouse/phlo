"""Runs of a command go to the telemetry store that the project's services use."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from phlo.cli.commands.services import tool_containers
from phlo.config.settings import reload_settings

from phlo_dbos.project import _send_telemetry

if TYPE_CHECKING:
    from pathlib import Path

STORE = {
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:14317",
    "PHLO_LOG_EXPORT_LEVEL": "INFO",
}


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch):
    for name in STORE:
        # Set first, so that what the code sets is taken away again after the test.
        monkeypatch.setenv(name, "before")
        monkeypatch.delenv(name)
    yield
    monkeypatch.undo()
    reload_settings()


def test_a_command_takes_the_settings_of_the_running_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(tool_containers, "telemetry_environment", lambda root: dict(STORE))

    assert _send_telemetry(tmp_path)
    assert {name: os.environ[name] for name in STORE} == STORE


def test_what_the_person_set_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(tool_containers, "telemetry_environment", lambda root: dict(STORE))
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.example:4317")

    assert not _send_telemetry(tmp_path)
    assert os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://collector.example:4317"
    assert "PHLO_LOG_EXPORT_LEVEL" not in os.environ


def test_nothing_changes_without_a_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(tool_containers, "telemetry_environment", lambda root: {})

    assert not _send_telemetry(tmp_path)
    assert not set(STORE) & set(os.environ)
