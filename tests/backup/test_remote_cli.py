"""`phlo backup` commands that use ``backup.remote`` (engine and store are faked)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.backup import engine
from phlo.backup.remote import RemoteError
from phlo.cli.commands.backup import backup_group

if TYPE_CHECKING:
    from pathlib import Path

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
    monkeypatch.setattr(engine, "verify_backup", _whole)
    return set_dir


def _whole(path: Path) -> engine.VerifyResult:
    return engine.VerifyResult(path.name, path, True)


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


KEYS = "the-access-key\nthe-secret-key\n"


@pytest.fixture()
def bucket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A project, and a bucket that says what it was tried with."""
    import phlo.backup.remote as remote

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: demo  # ours\n", encoding="utf-8")
    seen = SimpleNamespace(env=None, works=True, can_lock=True)

    def try_out(store) -> bool:
        if not seen.works:
            raise RemoteError("the key is wrong")
        return seen.can_lock and store.config.object_lock is not None

    def start(store, config, env, *, progress) -> None:
        seen.env = {name: env.get(name) for name in (remote.ACCESS_KEY_VAR, remote.SECRET_KEY_VAR)}
        store.config, store.warnings = config, []

    monkeypatch.setattr(remote.RemoteStore, "__init__", start)
    monkeypatch.setattr(remote.RemoteStore, "try_out", try_out)
    return seen


ON = ["remote", "on", "--endpoint", "https://s3.example.com", "--bucket", "mine", "--stdin"]


def test_a_bucket_that_works_is_kept_with_its_keys_out_of_services(bucket, tmp_path) -> None:
    from phlo.config.project import load_backup_config
    from phlo.config.project_secrets import read_project_secrets, service_secrets

    result = CliRunner().invoke(backup_group, [*ON, "--lock-days", "30"], input=KEYS)
    assert result.exit_code == 0, result.output
    assert "secret-key" not in result.output
    remote = load_backup_config(tmp_path).remote
    assert remote is not None and (remote.bucket, remote.object_lock.days) == ("mine", 30)
    text = (tmp_path / "phlo.yaml").read_text(encoding="utf-8")
    assert "# ours" in text and "key" not in text
    kept = read_project_secrets(tmp_path / ".phlo")
    assert kept == {
        "BACKUP_REMOTE_ACCESS_KEY": "the-access-key",
        "BACKUP_REMOTE_SECRET_KEY": "the-secret-key",
    }
    assert service_secrets(kept) == {}
    assert bucket.env == kept

    off = CliRunner().invoke(backup_group, ["remote", "off"])
    assert off.exit_code == 0, off.output
    assert read_project_secrets(tmp_path / ".phlo") == {}
    assert "backup" not in (tmp_path / "phlo.yaml").read_text(encoding="utf-8")


def test_a_bucket_that_does_not_work_changes_nothing(bucket, tmp_path) -> None:
    from phlo.config.project_secrets import read_project_secrets

    bucket.works = False
    result = CliRunner().invoke(backup_group, ON, input=KEYS)
    assert result.exit_code == 1
    assert "nothing changed: the key is wrong" in result.output
    assert read_project_secrets(tmp_path / ".phlo") == {}
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8") == "name: demo  # ours\n"


def test_a_bucket_without_a_lock_is_not_kept_as_a_locked_one(bucket, tmp_path) -> None:
    from phlo.config.project import load_backup_config

    bucket.can_lock = False
    result = CliRunner().invoke(backup_group, [*ON, "--lock-days", "30"], input=KEYS)
    assert result.exit_code == 1 and "has no lock, so nothing changed" in result.output
    assert load_backup_config(tmp_path).remote is None
    assert CliRunner().invoke(backup_group, ON, input=KEYS).exit_code == 0


def test_a_damaged_local_copy_is_downloaded_again(project: Path, monkeypatch) -> None:
    (project / "manifest.json").write_text("damaged")
    monkeypatch.setattr(
        engine,
        "verify_backup",
        lambda path: engine.VerifyResult(
            path.name, path, (path / "manifest.json").read_text() == "whole"
        ),
    )
    downloads: list[str] = []

    class Bucket(FakeStore):
        def download(self, backup_id: str, destination: Path) -> Path:
            if self.fail:
                raise RemoteError("boom")
            downloads.append(backup_id)
            (destination / backup_id).mkdir()
            (destination / backup_id / "manifest.json").write_text("whole")
            return destination / backup_id

    store = Bucket()
    _store(monkeypatch, store)
    store.fail = True
    failed = CliRunner().invoke(backup_group, ["verify", BACKUP_ID, "--remote"])
    assert failed.exit_code == 1 and (project / "manifest.json").read_text() == "damaged"

    store.fail = False
    for _ in range(2):  # The second time the local copy is whole.
        result = CliRunner().invoke(backup_group, ["verify", BACKUP_ID, "--remote"])
        assert result.exit_code == 0, result.output
    assert downloads == [BACKUP_ID]
    assert sorted(path.name for path in project.parent.iterdir()) == [BACKUP_ID, "checked.json"]
