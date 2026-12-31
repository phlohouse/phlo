"""``phlo secrets``: each command's answer, for people and for programs, and what it refuses."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner, Result
from pyrage import x25519

from phlo import secret_rotation as rotation
from phlo.cli.commands import secrets as commands
from phlo.cli.main import cli
from phlo.config import age_keys
from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.secret_rotation import RotationPlan, SecretPlan


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "shop"
    phlo_dir = root / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    (root / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "home" / "keys.txt"))
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    monkeypatch.chdir(root)
    store.write_project_secrets(phlo_dir, {"TOKEN": "tok", "PASSWORD": "pw"}, encrypt=False)
    return root


def _phlo(*arguments: str, typed: str | None = None) -> Result:
    return CliRunner().invoke(cli, ["secrets", *arguments], input=typed)


def _data(*arguments: str) -> dict[str, Any]:
    result = _phlo(*arguments, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_programs_read_the_secrets_as_json(project: Path) -> None:
    assert _data("list")["names"] == ["PASSWORD", "TOKEN"]
    assert _data("get", "TOKEN") == {"name": "TOKEN", "value": "tok"}
    assert _data("export")["secrets"] == {"PASSWORD": "pw", "TOKEN": "tok"}
    status = _data("status")
    assert status["file"] == ".phlo/secrets/.env"
    assert "tok" not in json.dumps(status)


def test_programs_change_the_secrets_as_json(project: Path) -> None:
    assert _data("set", "NEW", "v") == {"set": "NEW", "file": ".phlo/secrets/.env"}
    assert _data("get", "NEW")["value"] == "v"
    assert _data("unset", "NEW", "--yes") == {"removed": "NEW", "file": ".phlo/secrets/.env"}
    assert "NEW" not in _data("list")["names"]


def test_encryption_goes_on_and_off_again(project: Path, tmp_path: Path) -> None:
    on = _data("encrypt")
    assert on == {
        "encrypted": ".phlo/secrets.sops.env",
        "created_age_key": str(tmp_path / "home" / "keys.txt"),
    }
    assert not (project / ".phlo/secrets/.env").exists()
    assert _data("key")["created_age_key"] is None
    assert _data("export")["secrets"] == {"PASSWORD": "pw", "TOKEN": "tok"}

    assert _data("decrypt") == {"decrypted_to": ".phlo/secrets/.env"}
    assert _data("encrypt")["created_age_key"] is None
    off = _phlo("decrypt")
    assert off.exit_code == 0
    assert "✓ The secrets are no longer encrypted" in off.output
    assert _data("get", "TOKEN")["value"] == "tok"


def test_a_teammate_is_let_in_and_out(project: Path) -> None:
    mate = str(x25519.Identity.generate().to_public())
    own = _data("key")["key"]
    assert _phlo("encrypt").exit_code == 0
    added = _phlo("recipients", "add", mate)
    assert added.exit_code == 0 and f"{mate} can read the secrets" in added.output
    assert {item["key"]: item["this_machine"] for item in _data("recipients")["recipients"]} == {
        own: True,
        mate: False,
    }
    listed = _phlo("recipients").output.splitlines()
    assert sorted(listed) == sorted([f"{own}  this machine", mate])

    kept = _phlo("recipients", "remove", mate)  # Nobody is there to say yes.
    assert kept.exit_code == 2 and mate in _phlo("recipients").output
    assert _data("recipients", "remove", mate, "--yes") == {
        "removed": mate,
        "rotate_credentials": True,
    }
    assert _data("recipients", "add", f" {mate} ") == {"added": mate}
    said = _phlo("recipients", "remove", mate, "--yes")
    assert "phlo secrets rotate" in said.output and mate not in _phlo("recipients").output


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        (("get", "NONE"), "NONE is not one of this project's secrets"),
        (("unset", "NONE", "--yes"), "NONE is not one of this project's secrets"),
        (("set", "A", "v", "--stdin"), "Give VALUE or --stdin, not both"),
        (("use", "file", "--set", "a=b"), "`file` takes no settings"),
        (("use", "vault", "--set", "ab"), "'ab' is not KEY=VALUE"),
        (("use", "vault", "--set", "=b"), "'=b' is not KEY=VALUE"),
        (("use", "vault", "--set", "provider=b"), "'provider=b' is not KEY=VALUE"),
        (("exec", "--", "no-such-program-here"), "no-such-program-here: command not found"),
        (("rotate", "--rollback", "TOKEN"), "--rollback takes no NAMES"),
        (("rotate", "--rollback", "--dry-run"), "--rollback takes no NAMES"),
        (("rotate", "--rollback"), "No unfinished rotation to roll back"),
    ],
)
def test_what_cannot_be_done_is_said(project: Path, arguments: tuple[str, ...], says: str) -> None:
    refused = _phlo(*arguments)
    assert refused.exit_code != 0
    assert says in " ".join(refused.output.split())
    assert store.read_project_secrets(project / ".phlo") == {"TOKEN": "tok", "PASSWORD": "pw"}


def test_exec_says_when_a_file_cannot_be_run(project: Path) -> None:
    (project / "notes.txt").write_text("not a program")
    refused = _phlo("exec", "--", "./notes.txt")
    assert refused.exit_code == 1 and "./notes.txt cannot be run: Permission denied" in (
        refused.output
    )


def test_outside_a_project_every_command_says_what_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    refused = _phlo("list")
    assert refused.exit_code == 1
    assert "No .phlo directory here" in refused.output and "phlo services init" in refused.output


def test_a_project_without_secrets_says_how_to_make_one(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".phlo/secrets/.env").unlink()
    assert "no secrets yet" in _phlo("status").output
    monkeypatch.setattr(commands, "runs_without_containers", lambda _root: True)
    assert "  phlo secrets set NAME   make the first" in _phlo("status").output


def test_an_old_compose_file_is_renewed_before_the_secrets_move(project: Path) -> None:
    compose = project / ".phlo/docker-compose.yml"
    compose.write_text("secrets: {env: {file: ./secrets/.env}}\n")
    for command in (["encrypt"], ["use", "vault"]):
        refused = _phlo(*command)
        assert refused.exit_code == 1 and "phlo services init --force" in refused.output
    assert (project / ".phlo/secrets/.env").exists()
    for harmless in ("[]\n", "secrets: []\n", "secrets: {pw: {environment: PW}, other: x}\n"):
        compose.write_text(harmless)
        assert not commands._compose_reads_plaintext_file(project / ".phlo")


def test_settings_keep_their_type() -> None:
    given = ("path=team/a", "port=8200", "tls=false", "empty=", "list=[1, 2]", "url=https://b?a=b")
    assert commands._parse_options(given) == {
        "path": "team/a",
        "port": 8200,
        "tls": False,
        "empty": "",
        "list": "[1, 2]",
        "url": "https://b?a=b",
    }


def test_a_key_that_cannot_be_read_is_nobodys(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails() -> list[str]:
        raise PermissionError("no")

    monkeypatch.setattr(age_keys, "local_recipients", fails)
    assert commands._local_recipients() == []


def test_a_change_that_is_applied_says_so(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    applied: list[tuple[str, str | None]] = []

    def apply(_root: Path, name: str, value: str | None, *, report: Any) -> list[str]:
        report("Restarting db")
        applied.append((name, value))
        return ["db"]

    monkeypatch.setattr("phlo.cli.commands.secret_change.apply_change", apply)
    assert (
        _phlo("set", "TOKEN", "new", "--apply").output
        == """\
Setting TOKEN
✓ TOKEN has its new value

  Restarted   db
"""
    )
    assert _data("set", "TOKEN", "new", "--apply") == {"set": "TOKEN", "restarted": ["db"]}
    assert (
        _phlo("unset", "TOKEN", "--apply", "--yes").stdout
        == """\
Removing TOKEN

✓ TOKEN is gone

  Restarted   db
"""
    )
    assert _data("unset", "TOKEN", "--apply", "--yes") == {"removed": "TOKEN", "restarted": ["db"]}
    assert applied == [*[("TOKEN", "new")] * 2, *[("TOKEN", None)] * 2]


# --- rotate ------------------------------------------------------------------------------------


def _secret(name: str, action: str) -> SecretPlan:
    return SecretPlan(name, ("db",), action, "rows need it")


@pytest.fixture
def rotating(project: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A plan that a test may change, and what was carried out."""
    seen = SimpleNamespace(
        plan=RotationPlan((_secret("PASSWORD", "rotate"), _secret("HASH", "refuse")), ("db",)),
        rotated=[],
    )

    def rotate(_root: Path, plan: RotationPlan, **_more: Any) -> Any:
        seen.rotated.append([item.name for item in plan.rotating])
        return SimpleNamespace(rotated=["PASSWORD"], restarted=["db"], steps=["db"])

    monkeypatch.setattr(rotation, "plan_rotation", lambda *_a, **_k: seen.plan)
    monkeypatch.setattr(rotation, "rotate", rotate)
    return seen


def test_a_rotation_is_shown_asked_for_and_reported(rotating: SimpleNamespace) -> None:
    dry = _phlo("rotate", "--dry-run")
    assert dry.exit_code == 0 and "Nothing changed: this only looked." in dry.output
    assert "These stay as they are" in dry.output
    assert "These start again afterwards: db." in dry.output
    assert _data("rotate", "--dry-run")["running_services"] == ["db"]
    assert _phlo("rotate").exit_code == 2  # Nobody is there to say yes.
    assert rotating.rotated == []

    assert (
        _phlo("rotate", "--yes").output
        == """\
Replacing credentials
These get a new value
  PASSWORD: services restarted with it
These stay as they are
  HASH: not rotated: rows need it

These start again afterwards: db.

✓ 1 credential replaced

  New         PASSWORD
  Restarted   db

  phlo secrets rotate --rollback   put the old ones back
"""
    )
    assert _data("rotate", "--yes") == {
        "rotated": ["PASSWORD"],
        "restarted": ["db"],
        "steps": ["db"],
    }
    assert rotating.rotated == [["PASSWORD"]] * 2


@pytest.mark.parametrize("as_json", [False, True])
def test_a_rotation_that_cannot_be_done_changes_nothing(
    rotating: SimpleNamespace, as_json: bool
) -> None:
    more = ["--json"] if as_json else []
    named = _phlo("rotate", "HASH", "--yes", *more)
    assert named.exit_code == 1 and "HASH" in named.output
    whole = rotating.plan
    rotating.plan = RotationPlan(whole.secrets, (), ("db is down",))
    blocked = _phlo("rotate", "--yes", *more)
    assert blocked.exit_code == 1 and "db is down" in blocked.output
    rotating.plan = RotationPlan(whole.refused, ())
    nothing = _phlo("rotate", "--yes", *more)
    assert nothing.exit_code == (0 if as_json else 1)
    assert as_json or "✗ Nothing to rotate" in nothing.output
    assert as_json or "The stack is not running" in nothing.output
    assert rotating.rotated == []


def test_a_rotation_that_fails_is_a_failure(
    rotating: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_a: Any, **_k: Any) -> Any:
        raise rotation.RotationError("db did not take it")

    monkeypatch.setattr(rotation, "rotate", fails)
    failed = _phlo("rotate", "--yes")
    assert failed.exit_code == 1 and "db did not take it" in failed.output
    monkeypatch.setattr(rotation, "plan_rotation", fails)
    assert "db did not take it" in _phlo("rotate", "--yes").output


def test_services_that_run_as_programs_are_stopped_first(
    rotating: SimpleNamespace, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    state = {
        "dagster": {"pid": os.getpid()},
        "gone": {"pid": ended.pid},
        "odd": {"pid": "x"},
        "older": "text",
    }
    monkeypatch.setattr("phlo.cli.commands.services.utils._load_native_state", lambda _root: state)
    refused = _phlo("rotate", "--yes")
    assert refused.exit_code == 1 and rotating.rotated == []
    assert "Native services are running (dagster)." in refused.output

    def not_ours(_pid: int, _signal: int) -> None:
        raise PermissionError

    monkeypatch.setattr(commands.os, "kill", not_ours)
    assert commands._running_native_services(project) == ["dagster", "gone"]


def test_a_rollback_puts_the_old_values_back(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks: list[tuple[str, list[str], Path]] = []

    def rollback(_root: Path, *, after_restart: Any, **_more: Any) -> list[str]:
        after_restart(("db",))
        return ["TOKEN", "PASSWORD"]

    monkeypatch.setattr(rotation, "rollback", rollback)
    monkeypatch.setattr(
        "phlo.cli.commands.services.utils._run_service_hooks",
        lambda when, services, _name, root: hooks.append((when, services, root)),
    )
    said = _phlo("rotate", "--rollback")
    assert (
        said.output
        == """\
Replacing credentials
✓ The old values are back

  Of   TOKEN, PASSWORD
"""
    )
    assert _data("rotate", "--rollback") == {"restored": ["TOKEN", "PASSWORD"]}
    assert hooks == [("post_start", ["db"], project)] * 2
