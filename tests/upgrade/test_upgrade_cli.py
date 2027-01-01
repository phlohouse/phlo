"""`phlo upgrade` hands itself to an isolated target release and reports failures."""

from __future__ import annotations

import json
import sys
from pathlib import Path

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
    assert "Not an upgradable phlo project" in result.output
    assert "phlo services init" in result.output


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
    assert "No upgrade has been planned" in result.output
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
    assert "is the newest already" in CliRunner().invoke(cli, ["upgrade", "plan"]).output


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
    monkeypatch.setattr("phlo.upgrade.packages.plan_packages", lambda _root, _report, **_: NEWER)
    said = CliRunner().invoke(cli, ["upgrade", "plan"]).output
    assert "\nmore         2\n" in said
    assert "  Fixed  30\n" in said
    assert "- phlo-api: Fix 9" in said
    assert "Fix 10" not in said
    assert "and 20 more" in said
    assert "Left out: 2" in said
    assert "compare/a...b" in said
    assert "phlo upgrade packages 0123456789abcdef" in said
    answer = json.loads(CliRunner().invoke(cli, ["upgrade", "plan", "--json"]).stdout)
    assert (answer["status"], answer["data"]) == ("planned", NEWER)


def test_a_plan_without_containers_and_nothing_newer(monkeypatch, puddle) -> None:
    monkeypatch.setattr("phlo.upgrade.packages.plan_packages", lambda _root, _report, **_: None)
    monkeypatch.setattr("phlo.upgrade.packages.installed_phlo", lambda _root: "0.21.0")
    result = CliRunner().invoke(cli, ["upgrade", "plan", "--json"])
    answer = json.loads(result.stdout)
    assert (answer["status"], answer["data"]) == ("up_to_date", {"release": "0.21.0"})
    refused = CliRunner().invoke(cli, ["upgrade", "plan", "--to", "0.20.0"])
    assert refused.exit_code == 1
    assert "pyproject.toml chooses the version" in refused.output


def test_a_plan_of_a_project_from_git_names_the_releases(monkeypatch, puddle) -> None:
    source = 'source = {git = "https://x/phlo#aaaaaaaaaa"}'
    Path("uv.lock").write_text(f'[[package]]\nname = "phlo"\nversion = "0.20.0"\n{source}\n')
    asked = []
    monkeypatch.setattr(
        "phlo.upgrade.packages.plan_packages",
        lambda _root, _report, released: asked.append(released),
    )
    said = CliRunner().invoke(cli, ["upgrade", "plan"]).output
    assert "from GitHub, at commit aaaaaaa" in " ".join(said.split())
    assert "phlo upgrade plan --released" in said
    CliRunner().invoke(cli, ["upgrade", "plan", "--released"])
    assert asked == [False, True]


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


def _plan(**changes) -> engine.UpgradePlan:
    known = {
        "token": "abc",
        "created_at": "2026-12-27T10:00:00+00:00",
        "project_root": ".",
        "current": {"phlo": "0.20.0", "phlo-dbt": "0.20.0", "same": "1", "gone": "1"},
        "target": {"phlo": "0.21.0", "phlo-dbt": "0.21.0", "same": "1", "more": "2"},
        "inputs": {},
        "candidate_lock_sha256": "",
        "stack_token": "",
        "stack_changes": [],
        "images": {"trino": ["trino:1", "trino:1"]},
        "running_services": [],
        "profiles": [],
        "migrations": [],
        "blockers": [],
    }
    return engine.UpgradePlan(**{**known, **changes})


@pytest.fixture
def lake(monkeypatch, tmp_path):
    """A lakehouse in containers, whose next plan a test chooses."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.upgrade.overview.keep_whats_new", lambda _root, _token: NOTES)

    def choose(**changes) -> None:
        monkeypatch.setattr(engine, "plan_upgrade", lambda *_a, **_k: _plan(**changes))

    choose()
    return choose


def test_a_plan_shows_only_what_changes(lake, tmp_path) -> None:
    result = CliRunner().invoke(cli, ["upgrade", "plan"])
    assert result.exit_code == 0, result.output
    said = result.output
    assert "phlo 0.20.0 to 0.21.0  abc\n" in said
    assert "phlo-dbt  0.20.0  0.21.0\n" in said
    assert "gone      1       -\n" in said and "more      -       2\n" in said
    assert "\nsame" not in said and "\nimage" not in said and "generated file" not in said
    assert "  Restarts   nothing" in said
    assert "  Fixed  30\n" in said and "phlo upgrade apply abc" in said
    for absent in ("Data migrations", "Warning", "Blocked", "phlo.yaml format"):
        assert absent not in said
    assert (tmp_path / ".phlo/upgrades/looked.json").exists()


def test_a_plan_shows_everything_that_changes(lake, tmp_path) -> None:
    lake(
        images={"trino": ["trino:1", "trino:2"], "minio": ["m:1", "m:1"]},
        stack_changes=[{"state": "changed", "path": ".phlo/docker-compose.yml"}],
        running_services=["dagster", "trino"],
        migrations=["catalogue"],
        major_changes={"postgres": {"from": 18, "to": 19}},
        untested_path="three lines at once",
        config={
            "from_version": 1,
            "to_version": 2,
            "steps": [{"summary": "stack is a list"}],
            "diff": "+format_version: 2\n",
        },
    )
    result = CliRunner().invoke(cli, ["upgrade", "plan", "--to", "0.21.0"])
    assert result.exit_code == 0, result.output
    said = result.output
    assert "trino  trino:1  trino:2" in said and "minio" not in said
    assert ".phlo/docker-compose.yml  changed" in said
    assert "  Restarts          dagster and trino" in said
    assert "  Data migrations   catalogue" in said
    assert "postgres 18 to 19" in said
    assert "--allow-untested-path: three lines at once" in said
    assert "phlo.yaml format 1 to 2" in said
    assert "  stack is a list\n" in said and "+format_version: 2" in said
    assert "no setting changes" not in said
    # Somebody who names a release did not ask which one is the newest.
    assert not (tmp_path / ".phlo/upgrades/looked.json").exists()


def test_a_new_format_without_other_changes_says_so(lake) -> None:
    lake(config={"from_version": 1, "to_version": 2, "steps": [], "diff": ""})
    said = CliRunner().invoke(cli, ["upgrade", "plan"]).output
    assert "No setting changes. Only format_version is added." in said


def test_a_blocked_plan_cannot_be_applied(lake) -> None:
    lake(blockers=["Not enough room."])
    result = CliRunner().invoke(cli, ["upgrade", "plan"])
    assert result.exit_code == 1
    assert (
        "  Resolve    Not enough room." in result.output
        and "phlo upgrade apply" not in result.output
    )
    answer = json.loads(CliRunner().invoke(cli, ["upgrade", "plan", "--json"]).stdout)
    assert (answer["status"], answer["data"]["blockers"]) == ("blocked", ["Not enough room."])
    lake()
    answer = json.loads(CliRunner().invoke(cli, ["upgrade", "plan", "--json"]).stdout)
    assert (answer["status"], answer["data"]["whats_new"]) == ("planned", NOTES)


@pytest.fixture
def journal(monkeypatch, tmp_path):
    """The record that apply and rollback return; ``asked`` holds what they were told."""
    monkeypatch.chdir(tmp_path)
    kept = engine.UpgradeJournal(token="abc", state="applied", backup_id="b-1")
    asked = []
    monkeypatch.setattr(engine, "load_plan", lambda _root, _token: _plan())

    def apply(_ctx, token, *, rollback_on_failure):
        asked.append((token, rollback_on_failure))
        return kept

    def rollback(_ctx, token, *, confirm):
        asked.append((token, confirm))
        return kept

    monkeypatch.setattr(engine, "apply_upgrade", apply)
    monkeypatch.setattr(engine, "rollback_upgrade", rollback)
    return kept, asked


def test_apply_and_rollback_say_what_they_did(journal) -> None:
    kept, asked = journal
    applied = CliRunner().invoke(cli, ["upgrade", "apply"])
    assert applied.exit_code == 0, applied.output
    assert "✓ Upgraded to phlo 0.21.0" in applied.output
    assert "\n\n  Backup   b-1, kept" in applied.output
    assert "phlo upgrade rollback abc --confirm abc" in applied.output
    answer = json.loads(
        CliRunner().invoke(cli, ["upgrade", "apply", "abc", "--no-rollback", "--json"]).stdout
    )
    assert (answer["status"], answer["data"]["backup_id"]) == ("applied", "b-1")

    back = CliRunner().invoke(cli, ["upgrade", "rollback", "abc", "--confirm", "abc"])
    assert back.exit_code == 0 and "phlo 0.20.0" in back.output
    kept.not_started = ["trino"]
    back = CliRunner().invoke(cli, ["upgrade", "rollback", "abc", "--confirm", "abc"])
    assert "Everything is back, but trino did not start." in back.output
    answer = json.loads(
        CliRunner().invoke(cli, ["upgrade", "rollback", "abc", "--confirm", "abc", "--json"]).stdout
    )
    assert (answer["status"], answer["data"]["not_started"]) == ("rolled_back", ["trino"])
    assert asked == [("abc", True), ("abc", False), *[("abc", "abc")] * 3]


@pytest.mark.parametrize(
    ("command", "does"),
    [
        (["apply"], "apply_upgrade"),
        (["rollback", "abc", "--confirm", "abc"], "rollback_upgrade"),
    ],
)
def test_the_other_release_does_the_work_or_says_why_not(
    journal, monkeypatch, command, does
) -> None:
    def other(*_a, **_k):
        raise DriverMismatch(TARGET)

    monkeypatch.setattr(engine, does, other)
    monkeypatch.setattr(upgrade_cli.sys, "argv", ["phlo", "upgrade", *command])
    started = []
    monkeypatch.setattr(upgrade_cli.subprocess, "call", lambda argv, env: started.append(argv) or 3)
    assert CliRunner().invoke(cli, ["upgrade", *command]).exit_code == 3
    assert started[0][-len(command) :] == command

    def no_uv(argv, env):
        raise FileNotFoundError("uv")

    monkeypatch.setattr(upgrade_cli.subprocess, "call", no_uv)
    refused = CliRunner().invoke(cli, ["upgrade", *command])
    assert refused.exit_code == 1
    assert "needs uv on PATH" in refused.output and "\n  install uv" in refused.output

    def fails(*_a, **_k):
        raise UpgradeError("No room.", hint="make some")

    monkeypatch.setattr(engine, does, fails)
    failed = CliRunner().invoke(cli, ["upgrade", *command, "--json"])
    assert failed.exit_code == 1
    assert json.loads(failed.output)["errors"] == ["No room.", "make some"]


@pytest.mark.parametrize(
    ("changed", "after", "says"),
    [
        (0, "0.20.0", "Every package is the newest already"),
        (2, "0.20.0", "Installed 2 newer packages. phlo itself stays at 0.20.0."),
        (2, "0.21.0", "Upgraded phlo from 0.20.0 to 0.21.0"),
    ],
)
def test_packages_say_what_was_installed(monkeypatch, puddle, changed, after, says) -> None:
    from phlo.upgrade import packages

    done = packages.PackageUpgrade("0.20.0", after, changed, None)
    monkeypatch.setattr(packages, "upgrade_packages", lambda _root, _report, _token, **_: done)
    result = CliRunner().invoke(cli, ["upgrade", "packages"])
    assert result.exit_code == 0, result.output
    assert says in result.output
    looked = json.loads((puddle / ".phlo/upgrades/looked.json").read_text())
    assert looked["newest"] == after


def test_packages_need_a_lakehouse_without_containers(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    refused = CliRunner().invoke(cli, ["upgrade", "packages"])
    assert refused.exit_code == 1 and "runs in containers" in refused.output

    def fails(*_a, **_k):
        raise UpgradeError("The backup failed.")

    monkeypatch.setattr("phlo.config.project.runs_without_containers", lambda _root: True)
    monkeypatch.setattr("phlo.upgrade.packages.upgrade_packages", fails)
    monkeypatch.setattr("phlo.upgrade.packages.plan_packages", fails)
    for command in ("packages", "plan"):
        failed = CliRunner().invoke(cli, ["upgrade", command])
        assert failed.exit_code == 1 and "✗ The backup failed" in failed.output


def test_status_lists_each_upgrade(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    item = {"token": "abc", "from": "1", "to": "2", "state": "applied", "created_at": "today"}
    monkeypatch.setattr(engine, "upgrade_history", lambda _root: [item])
    said = CliRunner().invoke(cli, ["upgrade", "status"]).output
    assert "abc       1   2  applied  today" in said
    monkeypatch.setattr("phlo.upgrade.overview.overview", lambda _root: {"installed": "1"})
    answer = json.loads(CliRunner().invoke(cli, ["upgrade", "status", "--json"]).stdout)
    assert answer["data"] == {"installed": "1"}
