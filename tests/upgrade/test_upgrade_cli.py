"""`phlo upgrade` hands itself to an isolated target release and reports failures."""

from __future__ import annotations

import json
import subprocess

import pytest
from click.testing import CliRunner

from phlo.cli.commands import upgrade as upgrade_cli
from phlo.cli.main import cli
from phlo.upgrade import engine
from phlo.upgrade.engine import DriverMismatch, UpgradeError

TARGET = {"phlo": "0.20.0", "phlo-dagster": "0.20.0", "phlo-dlt": "0.19.1"}


def test_upgrade_is_a_registered_command() -> None:
    result = CliRunner().invoke(cli, ["upgrade", "--help"])
    assert result.exit_code == 0
    for command in ("plan", "apply", "rollback", "status"):
        assert command in result.output


def test_plan_relaunches_under_the_target_release(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / ".venv"))
    monkeypatch.setattr(upgrade_cli.sys, "argv", ["phlo", "upgrade", "plan", "--to", "0.20.0"])

    def plan(ctx, *, to, allow_untested_path=False):
        raise DriverMismatch(TARGET)

    calls = []

    def call(argv, env):
        calls.append((argv, env))
        return 0

    monkeypatch.setattr(engine, "plan_upgrade", plan)
    monkeypatch.setattr(upgrade_cli.subprocess, "call", call)

    result = CliRunner().invoke(cli, ["upgrade", "plan", "--to", "0.20.0"])

    assert result.exit_code == 0, result.output
    argv, env = calls[0]
    assert argv == [
        "uv",
        "tool",
        "run",
        "--from",
        "phlo[defaults]==0.20.0",
        "--with",
        "phlo-dagster==0.20.0",
        "--with",
        "phlo-dlt==0.19.1",
        "phlo",
        "upgrade",
        "--relaunched",
        "plan",
        "--to",
        "0.20.0",
    ]
    assert "VIRTUAL_ENV" not in env


def test_a_relaunched_json_result_is_the_command_result(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(upgrade_cli.sys, "argv", ["phlo", "upgrade", "plan", "--json"])

    def plan(ctx, *, to, allow_untested_path=False):
        raise DriverMismatch(TARGET)

    child = json.dumps(
        {"data": {"token": "abc"}, "errors": [], "warnings": [], "status": "planned"}
    )

    def run(argv, env, capture_output, text):
        assert "--relaunched" in argv
        return subprocess.CompletedProcess(argv, 0, stdout=child + "\n", stderr="")

    monkeypatch.setattr(engine, "plan_upgrade", plan)
    monkeypatch.setattr(upgrade_cli.subprocess, "run", run)

    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "planned"
    assert payload["data"] == {"token": "abc"}


def test_a_relaunched_driver_does_not_relaunch_again(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)

    def plan(ctx, *, to, allow_untested_path=False):
        raise DriverMismatch(TARGET)

    monkeypatch.setattr(engine, "plan_upgrade", plan)
    monkeypatch.setattr(
        upgrade_cli.subprocess, "call", lambda *a, **k: pytest.fail("relaunched twice")
    )
    result = CliRunner().invoke(cli, ["upgrade", "--relaunched", "plan", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["status"] == "failed"
    assert "does not match the target release" in payload["errors"][0]


def test_errors_carry_the_next_step(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["upgrade", "plan"])
    assert result.exit_code == 1
    assert "not an upgradable Phlo project" in result.output
    assert "Next:" in result.output


def test_status_lists_nothing_before_a_plan(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["upgrade", "status"])
    assert result.exit_code == 0
    assert "No upgrades planned" in result.output


def test_rollback_requires_confirmation(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["upgrade", "rollback", "abc123"])
    assert result.exit_code == 2
    assert "--confirm" in result.output


def test_apply_reports_a_missing_plan(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["upgrade", "apply"])
    assert result.exit_code == 1
    assert "no upgrade has been planned" in result.output
    with pytest.raises(UpgradeError):
        engine.load_plan(tmp_path, "nope")
