"""CLI tests for `phlo backup` and `phlo restore` (engine calls are faked)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.backup import BackupError
from phlo.cli.commands.backup import backup_group, restore_cmd

BACKUP_ID = "20261202T215903Z-5216c0"


def _manifest() -> dict:
    return {
        "backup_id": BACKUP_ID,
        "created_at": "2026-12-02T21:59:51+00:00",
        "parts": {
            "postgres": {"databases": {"phlo": {}, "postgres": {}}},
            "volumes": {"volumes": {"minio-data": {}}},
            "project": {"paths": [{"path": ".phlo/secrets", "kind": "dir"}]},
        },
    }


@pytest.fixture()
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    import phlo.backup.engine as backup

    calls = SimpleNamespace(restore=[], create=[])
    set_dir = tmp_path / ".phlo" / "backups" / BACKUP_ID
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(backup, "resolve_backup", lambda _project, _backup: set_dir)
    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: SimpleNamespace(
            ok=True, backup_id=BACKUP_ID, path=path, problems=(), manifest=_manifest()
        ),
    )

    def restore(project, path, *, confirm, restart, progress):
        calls.restore.append({"confirm": confirm, "restart": restart})
        return SimpleNamespace(backup_id=BACKUP_ID, restarted=(), evidence={})

    def create(project, *, reason, target, progress):
        calls.create.append({"reason": reason, "target": target})
        return SimpleNamespace(backup_id=BACKUP_ID, path=set_dir)

    monkeypatch.setattr(backup, "restore_backup", restore)
    monkeypatch.setattr(backup, "create_backup", create)
    return calls


def test_restore_without_confirm_only_describes_what_would_be_replaced(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID])

    assert result.exit_code == 0, result.output
    assert "databases: phlo, postgres" in result.output
    assert "volumes: minio-data" in result.output
    assert f"phlo restore {BACKUP_ID} --confirm {BACKUP_ID}" in result.output
    assert engine.restore == []


def test_restore_plan_as_json(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--json"])

    payload = json.loads(result.output)
    assert payload["status"] == "planned"
    assert payload["data"]["databases"] == ["phlo", "postgres"]
    assert engine.restore == []


def test_restore_with_confirm_runs_and_reports_stopped_stack(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--confirm", BACKUP_ID, "--no-restart"])

    assert result.exit_code == 0, result.output
    assert engine.restore == [{"confirm": BACKUP_ID, "restart": False}]
    assert "phlo services start" in result.output


def test_restore_errors_become_cli_errors(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    def refuse(*_args, **_kwargs):
        raise BackupError("confirm with the backup id")

    monkeypatch.setattr(backup, "restore_backup", refuse)

    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--confirm", "nope"])

    assert result.exit_code != 0
    assert "confirm with the backup id" in result.output


def test_backup_create_reports_how_to_restore(engine) -> None:
    result = CliRunner().invoke(backup_group, ["create", "--reason", "nightly"])

    assert result.exit_code == 0, result.output
    assert engine.create == [{"reason": "nightly", "target": None}]
    assert f"phlo restore {BACKUP_ID}" in result.output


def test_backup_list_says_how_to_start(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(backup_group, ["list"])

    assert result.exit_code == 0
    assert "phlo backup create" in result.output


def test_backup_verify_fails_with_problems(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: SimpleNamespace(
            ok=False, backup_id=BACKUP_ID, path=path, problems=("x is missing",), manifest=None
        ),
    )

    result = CliRunner().invoke(backup_group, ["verify", BACKUP_ID])

    assert result.exit_code == 1
    assert "x is missing" in result.output


def test_sizes_scale_up_to_terabytes() -> None:
    from phlo.cli.commands.backup import _size

    assert _size(512) == "512 B"
    assert _size(3 * 1024**3) == "3.0 GB"
    assert _size(2 * 1024**4) == "2.0 TB"
