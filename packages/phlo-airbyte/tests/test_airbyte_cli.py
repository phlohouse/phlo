"""Tests for `phlo airbyte`: status, connections and sync against a stand-in client."""

from __future__ import annotations

from typing import Any

import pytest
from click.testing import CliRunner

from phlo_airbyte import assets
from phlo_airbyte.cli import airbyte_group
from phlo_airbyte.client import AirbyteAuthError, AirbyteError
from phlo_airbyte.settings import AirbyteSettings


class StandInClient:
    """Answers like AirbyteClient, with switches for each failure the CLI reports."""

    def __init__(self, *, healthy: bool = True, signs_in: bool = True, fails: bool = False):
        self.settings = AirbyteSettings(airbyte_api_url="https://airbyte.example/api/public/v1")
        self.healthy = healthy
        self.signs_in = signs_in
        self.fails = fails
        self.synced: list[str] = []

    def health_check(self) -> bool:
        return self.healthy

    def check_access(self) -> None:
        if not self.signs_in:
            raise AirbyteAuthError("Airbyte refused the client credentials")

    def list_connections(self) -> list[dict[str, Any]]:
        if self.fails:
            raise AirbyteError("Airbyte answered 500")
        return [{"connectionId": "c1", "name": "users", "status": "active"}, {}]

    def run_sync(self, connection_id: str) -> dict[str, Any]:
        if self.fails:
            raise AirbyteError("job 7 ended failed")
        self.synced.append(connection_id)
        return {"job_id": 7, "status": "succeeded", "rows_synced": 50}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> StandInClient:
    stand_in = StandInClient()
    monkeypatch.setattr(assets, "client_from_references", lambda: stand_in)
    return stand_in


def _run(*args: str):
    return CliRunner().invoke(airbyte_group, list(args))


@pytest.mark.parametrize("args", [(), ("--help",), ("help",)])
def test_help_lists_the_commands(args: tuple[str, ...]) -> None:
    result = _run(*args)
    assert result.exit_code == 0
    assert "phlo airbyte sync ID" in result.output


def test_unknown_command_exits_2() -> None:
    result = _run("delete")
    assert result.exit_code == 2
    assert "There is no command 'delete' here" in result.output


def test_status_reports_a_signed_in_airbyte(client: StandInClient) -> None:
    result = _run("status")
    assert result.exit_code == 0
    assert (
        "✓ Airbyte answers, and phlo can sign in\n\n  Address   https://airbyte.example/api/public/v1"
        in result.output
    )


def test_status_fails_when_airbyte_is_unreachable(client: StandInClient) -> None:
    client.healthy = False
    result = _run("status")
    assert result.exit_code == 1
    assert "is unreachable" in result.output


def test_status_fails_when_sign_in_is_refused(client: StandInClient) -> None:
    client.signs_in = False
    result = _run("status")
    assert result.exit_code == 1
    assert "refused to sign in" in result.output


def test_connections_lists_each_connection(client: StandInClient) -> None:
    result = _run("connections")
    assert result.exit_code == 0
    assert "c1          users  active" in result.output
    assert "?           -      unknown" in result.output


def test_connections_fails_on_an_api_error(client: StandInClient) -> None:
    client.fails = True
    result = _run("connections")
    assert result.exit_code == 1
    assert "Could not list Airbyte connections: Airbyte answered 500" in result.output


def test_sync_runs_one_connection(client: StandInClient) -> None:
    result = _run("sync", "c1")
    assert result.exit_code == 0
    assert client.synced == ["c1"]
    assert "✓ Synced c1\n\n  Rows    50\n  State   succeeded\n  Job     7" in result.output


def test_sync_needs_a_connection_id(client: StandInClient) -> None:
    result = _run("sync")
    assert result.exit_code == 1
    assert "sync requires a connection id" in result.output


def test_sync_fails_when_the_job_fails(client: StandInClient) -> None:
    client.fails = True
    result = _run("sync", "c1")
    assert result.exit_code == 1
    assert "Airbyte sync failed: job 7 ended failed" in result.output
