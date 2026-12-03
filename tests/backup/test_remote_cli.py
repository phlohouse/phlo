"""`phlo backup` commands that use ``backup.remote`` (engine and store are faked)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.backup import engine
from phlo.backup.remote import RemoteError
from phlo.cli.commands.backup import backup_group

BACKUP_ID = "20261203T120000Z-abcdef"


class FakeStore:
    def __init__(self) -> None:
        self.config = SimpleNamespace(endpoint="https://s3.x", bucket="b")
        self.prefix = "p"
        self.uploaded: list[Path] = []
        self.fail = False

    def upload(self, set_dir: Path) -> list[str]:
        if self.fail:
            raise RemoteError("boom")
        self.uploaded.append(set_dir)
        return ["careful"]

    def list_backups(self) -> list[dict]:
        return [{"backup_id": BACKUP_ID, "readable": True, "size_bytes": 1}]


@pytest.fixture()
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)
    set_dir = tmp_path / ".phlo" / "backups" / BACKUP_ID
    set_dir.mkdir(parents=True)
    monkeypatch.setattr(
        engine,
        "create_backup",
        lambda *a, **k: SimpleNamespace(backup_id=BACKUP_ID, path=set_dir, manifest={}),
    )
    return set_dir


def _store(monkeypatch: pytest.MonkeyPatch, store: FakeStore | None) -> None:
    import phlo.backup.remote as remote

    monkeypatch.setattr(remote, "configured_store", lambda *a, **k: store)
    monkeypatch.setattr(remote, "require_store", lambda *a, **k: store)


def test_create_without_remote_does_not_upload(project: Path, monkeypatch) -> None:
    _store(monkeypatch, None)
    result = CliRunner().invoke(backup_group, ["create"])
    assert result.exit_code == 0, result.output
    assert "Uploaded" not in result.output


def test_create_with_remote_uploads_and_no_upload_skips(project: Path, monkeypatch) -> None:
    store = FakeStore()
    _store(monkeypatch, store)
    result = CliRunner().invoke(backup_group, ["create"])
    assert result.exit_code == 0, result.output
    assert store.uploaded == [project]
    assert "Uploaded to https://s3.x/b/p/" in result.output
    skipped = CliRunner().invoke(backup_group, ["create", "--no-upload"])
    assert skipped.exit_code == 0 and len(store.uploaded) == 1


def test_failed_upload_keeps_local_set_and_names_retry(project: Path, monkeypatch) -> None:
    store = FakeStore()
    store.fail = True
    _store(monkeypatch, store)
    result = CliRunner().invoke(backup_group, ["create"])
    assert result.exit_code != 0
    assert "phlo backup push " + BACKUP_ID in result.output


def test_list_remote(project: Path, monkeypatch) -> None:
    _store(monkeypatch, FakeStore())
    result = CliRunner().invoke(backup_group, ["list", "--remote"])
    assert result.exit_code == 0 and BACKUP_ID in result.output


def test_remote_commands_need_configuration(project: Path, monkeypatch) -> None:
    import phlo.backup.remote as remote

    def refuse(*_a, **_k):
        raise RemoteError("no remote destination is configured")

    monkeypatch.setattr(remote, "require_store", refuse)
    result = CliRunner().invoke(backup_group, ["list", "--remote"])
    assert result.exit_code != 0 and "no remote destination" in result.output
