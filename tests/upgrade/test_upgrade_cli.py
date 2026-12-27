"""`phlo upgrade` hands itself to an isolated target release and reports failures."""

from __future__ import annotations

import json
import sys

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
        "--python",
        f"{sys.version_info.major}.{sys.version_info.minor}",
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

    answer = {"data": {"token": "abc"}, "errors": [], "warnings": [], "status": "planned"}
    _uv(monkeypatch, tmp_path, f"echo resolving >&2\necho '{json.dumps(answer)}'")
    monkeypatch.setattr(engine, "plan_upgrade", plan)

    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "planned"
    assert payload["data"] == {"token": "abc"}
    assert payload["warnings"] == ["resolving"]
    assert "--relaunched" in (tmp_path / "asked").read_text()


def test_a_relaunched_failure_is_the_command_failure(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(upgrade_cli.sys, "argv", ["phlo", "upgrade", "plan", "--json"])

    def plan(ctx, *, to, allow_untested_path=False):
        raise DriverMismatch(TARGET)

    answer = {"data": None, "errors": ["No room."], "warnings": [], "status": "error"}
    _uv(monkeypatch, tmp_path, f"echo '{json.dumps(answer)}' >&2\nexit 1")
    monkeypatch.setattr(engine, "plan_upgrade", plan)

    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])

    assert result.exit_code == 1
    assert json.loads(result.stderr)["errors"] == ["No room."]


def _uv(monkeypatch, folder, does: str) -> None:
    """Put a ``uv`` on the path that keeps what it was asked and does this."""
    script = folder / "bin" / "uv"
    script.parent.mkdir()
    script.write_text(f'#!/bin/sh\necho "$@" > {folder}/asked\n{does}\n')
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{script.parent}:/usr/bin:/bin")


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


def test_plan_says_so_when_there_is_nothing_newer(monkeypatch, tmp_path) -> None:
    def plan(ctx, *, to, allow_untested_path=False):
        raise engine.NothingNewer("0.20.0")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(engine, "plan_upgrade", plan)
    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout)
    assert (answer["status"], answer["data"]["release"]) == ("up_to_date", "0.20.0")
    looked = json.loads((tmp_path / ".phlo/upgrades/looked.json").read_text())
    assert looked["newest"] == "0.20.0"
    assert "nothing to upgrade" in CliRunner().invoke(cli, ["upgrade", "plan"]).output


NOTES = {
    "problem": None,
    "from_at": None,
    "to_at": None,
    "link": "https://github.com/phlohouse/phlo/compare/a...b",
    "sections": [
        {
            "name": "Fixed",
            "count": 30,
            "notes": [{"about": ["phlo-api"], "text": f"Fix {n}"} for n in range(12)],
        }
    ],
    "left_out": 2,
}
NEWER = {
    "token": "0123456789abcdef",
    "from": "0.20.0",
    "to": "0.21.0",
    "packages": [{"name": "more", "before": None, "after": "2"}],
    "whats_new": NOTES,
}


@pytest.fixture
def puddle(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.config.project.runs_without_containers", lambda _root: True)
    return tmp_path


def test_a_plan_without_containers_shows_what_is_new(monkeypatch, puddle) -> None:
    monkeypatch.setattr("phlo.upgrade.packages.plan_packages", lambda _root, _report: NEWER)
    said = CliRunner().invoke(cli, ["upgrade", "plan"]).output
    assert "more: - -> 2" in said
    assert "Fixed (30)" in said
    assert "- phlo-api: Fix 9" in said
    assert "Fix 10" not in said
    assert "and 20 more" in said
    assert "Left out: 2" in said
    assert "compare/a...b" in said
    assert "phlo upgrade packages 0123456789abcdef" in said
    answer = json.loads(CliRunner().invoke(cli, ["upgrade", "plan", "--json"]).stdout)
    assert (answer["status"], answer["data"]) == ("planned", NEWER)


def test_a_plan_without_containers_and_nothing_newer(monkeypatch, puddle) -> None:
    monkeypatch.setattr("phlo.upgrade.packages.plan_packages", lambda _root, _report: None)
    monkeypatch.setattr("phlo.upgrade.packages.installed_phlo", lambda _root: "0.21.0")
    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])
    answer = json.loads(result.stdout)
    assert (answer["status"], answer["data"]) == ("up_to_date", {"release": "0.21.0"})
    refused = CliRunner().invoke(cli, ["upgrade", "plan", "--to", "0.20.0"])
    assert refused.exit_code == 1
    assert "pyproject.toml chooses the version" in refused.output


def test_a_plan_with_containers_keeps_its_notes_for_the_page(monkeypatch, tmp_path) -> None:
    from phlo.upgrade import overview

    (tmp_path / "uv.lock").write_bytes(b"old")
    planned = tmp_path / engine.UPGRADES_DIR / "abc" / "project"
    planned.mkdir(parents=True)
    (planned / "uv.lock").write_bytes(b"new")
    asked = []
    monkeypatch.setattr(overview, "whats_new", lambda *locks: asked.append(locks) or NOTES)
    assert overview.keep_whats_new(tmp_path, "abc") == NOTES
    assert asked == [(b"old", b"new")]
    assert overview._whats_new(tmp_path, "abc") == NOTES
    assert overview._whats_new(tmp_path, "def") is None
