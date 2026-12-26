"""The optional S3 destination for backup sets (``backup.remote``), against a fake client."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from minio.error import S3Error
from pydantic import ValidationError

from phlo.backup.prune import prune
from phlo.backup.remote import (
    RemoteError,
    RemoteStore,
    configured_store,
    parse_endpoint,
    resolve_credentials,
    same_host_warning,
)
from phlo.backup.stack import StackModel
from phlo.config_schema import BackupConfig, BackupRemoteConfig, BackupRetentionConfig

BACKUP_ID = "20261203T120000Z-abcdef"


def _s3_error(code: str) -> S3Error:
    return S3Error(code, code, "/", "req", "host", None)


class _Body(io.BytesIO):
    def release_conn(self) -> None:
        return None


class FakeS3:
    def __init__(self, *, bucket_exists: bool = False, lock: bool = False) -> None:
        self.buckets: dict[str, dict[str, Any]] = {}
        if bucket_exists:
            self.buckets["b"] = {"lock": lock, "objects": {}}
        self.puts: list[dict[str, Any]] = []
        self.lock_config: Any = None
        self.encrypted = True
        self.read_only = False

    def bucket_exists(self, name: str) -> bool:
        return name in self.buckets

    def make_bucket(self, name: str, location: Any = None, object_lock: bool = False) -> None:
        self.buckets[name] = {"lock": object_lock, "objects": {}}

    def set_object_lock_config(self, name: str, config: Any) -> None:
        self.lock_config = config

    def get_object_lock_config(self, name: str) -> Any:
        if not self.buckets[name]["lock"]:
            raise _s3_error("ObjectLockConfigurationNotFoundError")
        return SimpleNamespace(mode=None)

    def fput_object(self, bucket: str, key: str, path: str, sse=None, retention=None) -> None:
        self.buckets[bucket]["objects"][key] = Path(path).read_bytes()
        self.puts.append({"key": key, "sse": sse, "retention": retention})

    def put_object(self, bucket: str, key: str, data: Any, length: int) -> None:
        if self.read_only:
            raise _s3_error("AccessDenied")
        self.buckets[bucket]["objects"][key] = data.read()

    def stat_object(self, bucket: str, key: str) -> Any:
        meta = {"x-amz-server-side-encryption": "AES256"} if self.encrypted else {}
        return SimpleNamespace(metadata=meta)

    def get_object(self, bucket: str, key: str) -> Any:
        objects = self.buckets[bucket]["objects"]
        if key not in objects:
            raise _s3_error("NoSuchKey")
        return _Body(objects[key])

    def remove_object(self, bucket: str, key: str) -> None:
        if self.buckets[bucket].get("locked"):
            raise _s3_error("AccessDenied")
        self.buckets[bucket]["objects"].pop(key, None)

    def fget_object(self, bucket: str, key: str, path: str) -> None:
        Path(path).write_bytes(self.buckets[bucket]["objects"][key])

    def list_objects(self, bucket: str, prefix: str = "", recursive: bool = False):
        if recursive:
            return [
                SimpleNamespace(object_name=key, size=len(value))
                for key, value in self.buckets[bucket]["objects"].items()
                if key.startswith(prefix)
            ]
        names = {k[: len(prefix) + len(BACKUP_ID) + 1] for k in self.buckets[bucket]["objects"]}
        return [SimpleNamespace(object_name=n) for n in sorted(names)]


def _set(tmp_path: Path) -> Path:
    set_dir = tmp_path / BACKUP_ID
    (set_dir / "postgres").mkdir(parents=True)
    (set_dir / "postgres" / "globals.sql").write_text("roles")
    manifest = {
        "backup_id": BACKUP_ID,
        "project": "shop",
        "created_at": "2026-12-03T12:00:00+00:00",
        "files": [{"path": "postgres/globals.sql", "size": 5, "sha256": "x"}],
    }
    (set_dir / "manifest.json").write_text(json.dumps(manifest))
    return set_dir


def _config(**extra: Any) -> BackupRemoteConfig:
    return BackupRemoteConfig.model_validate(
        {"endpoint": "https://s3.example.com", "bucket": "b", **extra}
    )


def test_default_project_has_no_remote() -> None:
    assert BackupConfig().remote is None


def test_config_shorthand_and_validation() -> None:
    assert _config(encryption="sse-s3").encryption.mode == "sse-s3"
    with pytest.raises(ValidationError):
        _config(encryption={"mode": "sse-kms"})
    with pytest.raises(ValidationError):
        _config(object_lock={"mode": "governance", "days": 0})
    with pytest.raises(ValidationError):
        BackupRemoteConfig.model_validate({"bucket": "b"})
    with pytest.raises(ValidationError):
        _config(access_key="nope")


def test_parse_endpoint() -> None:
    assert parse_endpoint("s3.example.com").secure
    plain = parse_endpoint("http://127.0.0.1:9100")
    assert (plain.host, plain.secure, plain.port) == ("127.0.0.1:9100", False, 9100)
    with pytest.raises(RemoteError):
        parse_endpoint("ftp://x")


def test_credentials_from_env_file_and_missing(tmp_path: Path) -> None:
    key_file = tmp_path / "secret"
    key_file.write_text("sekrit\n")
    env = {"BACKUP_REMOTE_ACCESS_KEY": "ak", "BACKUP_REMOTE_SECRET_KEY_FILE": str(key_file)}
    assert resolve_credentials(env) == ("ak", "sekrit")
    assert resolve_credentials({"AWS_ACCESS_KEY_ID": "a", "AWS_SECRET_ACCESS_KEY": "s"}) == (
        "a",
        "s",
    )
    with pytest.raises(RemoteError, match="never read from phlo.yaml"):
        resolve_credentials({})


def test_same_host_warning() -> None:
    for service, port in {"minio": 9000, "rustfs": 9000, "seaweedfs": 8333}.items():
        own = _config(endpoint=f"http://{service}:{port}")
        assert f"own object store ({service})" in (same_host_warning(own, {}) or "")
    loop = _config(endpoint="http://127.0.0.1:9100")
    assert "this host" in (same_host_warning(loop, {}) or "")
    assert "(rustfs)" in (same_host_warning(loop, {"RUSTFS_API_PORT": "9100"}) or "")
    assert same_host_warning(_config(), {}) is None


def test_upload_default_is_plain(tmp_path: Path) -> None:
    client = FakeS3()
    store = RemoteStore(_config(), {}, client=client)
    store.upload(_set(tmp_path))
    assert all(p["sse"] is None and p["retention"] is None for p in client.puts)
    assert client.buckets["b"]["lock"] is False
    assert client.puts[-1]["key"].endswith("manifest.json")


def test_upload_encrypted_locked_creates_bucket_with_lock(tmp_path: Path) -> None:
    client = FakeS3()
    config = _config(encryption="sse-s3", object_lock={"mode": "compliance", "days": 7})
    store = RemoteStore(config, {}, client=client)
    store.upload(_set(tmp_path))
    assert client.buckets["b"]["lock"] is True
    assert client.lock_config is not None
    assert all(p["sse"] is not None and p["retention"] is not None for p in client.puts)
    assert client.puts[0]["retention"].mode == "COMPLIANCE"
    assert store.warnings == []


def test_existing_bucket_without_lock_warns_and_continues(tmp_path: Path) -> None:
    client = FakeS3(bucket_exists=True, lock=False)
    config = _config(object_lock={"mode": "governance", "days": 7})
    store = RemoteStore(config, {}, client=client)
    warnings = store.upload(_set(tmp_path))
    assert any("without object lock" in w and "new bucket" in w for w in warnings)
    assert all(p["retention"] is None for p in client.puts)
    assert len(client.puts) == 2


def test_unreported_encryption_warns(tmp_path: Path) -> None:
    client = FakeS3()
    client.encrypted = False
    warnings = RemoteStore(_config(encryption="sse-s3"), {}, client=client).upload(_set(tmp_path))
    assert any("did not report server-side encryption" in w for w in warnings)


def test_kms_needs_tls() -> None:
    config = _config(
        endpoint="http://s3.example.com", encryption={"mode": "sse-kms", "key_id": "k"}
    )
    with pytest.raises(RemoteError, match="TLS"):
        RemoteStore(config, {}, client=FakeS3())


def test_list_and_download_round_trip(tmp_path: Path) -> None:
    client = FakeS3()
    store = RemoteStore(_config(), {}, client=client)
    store.upload(_set(tmp_path / "src"))
    rows = store.list_backups()
    assert [r["backup_id"] for r in rows] == [BACKUP_ID]
    out = store.download(BACKUP_ID, tmp_path / "dl")
    assert (out / "postgres" / "globals.sql").read_text() == "roles"
    with pytest.raises(RemoteError, match="no complete backup"):
        store.download("20261203T120001Z-aaaaaa", tmp_path / "dl")


def test_configured_store_off_by_default(tmp_path: Path) -> None:
    assert configured_store(tmp_path) is None


def test_configured_store_reads_phlo_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "backup:\n  remote:\n    endpoint: https://s3.example.com\n    bucket: b\n"
    )
    monkeypatch.setenv("BACKUP_REMOTE_ACCESS_KEY", "a")
    monkeypatch.setenv("BACKUP_REMOTE_SECRET_KEY", "s")
    store = configured_store(tmp_path)
    assert store is not None and store.config.bucket == "b"


def test_unreachable_endpoint_is_a_clear_error(tmp_path: Path) -> None:
    store = RemoteStore(
        _config(endpoint="http://127.0.0.1:1"),
        {"BACKUP_REMOTE_ACCESS_KEY": "a", "BACKUP_REMOTE_SECRET_KEY": "s"},
    )
    with pytest.raises(RemoteError, match="cannot use backup.remote at http://127.0.0.1:1"):
        store.upload(_set(tmp_path))
    with pytest.raises(RemoteError):
        store.list_backups()


@pytest.mark.parametrize("bad", ["../../etc", "/abs", "20261203T120000Z-abcdef/../x", ""])
def test_download_rejects_unsafe_backup_ids(tmp_path: Path, bad: str) -> None:
    store = RemoteStore(_config(), {}, client=FakeS3())
    with pytest.raises(RemoteError, match="not a backup id"):
        store.download(bad, tmp_path)
    assert not list(tmp_path.iterdir())


def test_delete_removes_manifest_first_and_reports_a_locked_set(tmp_path: Path) -> None:
    client = FakeS3()
    store = RemoteStore(_config(), {}, project="shop", client=client)
    store.upload(_set(tmp_path))
    assert store.list_backups()
    client.buckets["b"]["locked"] = True
    assert "AccessDenied" in (store.delete(BACKUP_ID) or "")
    client.buckets["b"]["locked"] = False
    assert store.delete(BACKUP_ID) is None
    assert client.buckets["b"]["objects"] == {}
    with pytest.raises(RemoteError):
        store.delete("not-an-id")


def test_sets_of_another_project_are_shown_and_never_deleted(tmp_path: Path) -> None:
    client = FakeS3()
    RemoteStore(_config(), {}, project="shop", client=client).upload(_set(tmp_path))
    billing = RemoteStore(_config(), {}, project="billing", client=client)

    [row] = billing.list_backups()
    assert (row["project"], row["own"]) == ("shop", False)
    policy = BackupRetentionConfig(keep_days=1)
    pruned = prune(tmp_path, policy, apply=True, store=billing, stack=_NoArchive())
    assert pruned["remote"]["delete"] == []
    with pytest.raises(RemoteError, match="'shop'"):
        billing.delete(BACKUP_ID)
    assert len(client.buckets["b"]["objects"]) == 2


def test_an_incomplete_remote_set_does_not_cost_the_whole_one_before_it(tmp_path: Path) -> None:
    client = FakeS3()
    store = RemoteStore(_config(), {}, project="shop", client=client)
    store.upload(_set(tmp_path))
    objects = client.buckets["b"]["objects"]
    newer = "20261204T120000Z-abcdef"
    manifest = f"{store._key(BACKUP_ID)}/manifest.json"
    objects[manifest.replace(BACKUP_ID, newer)] = objects[manifest]
    policy = BackupRetentionConfig(keep_last=1)

    assert store.missing_files(BACKUP_ID) == []
    assert store.missing_files(newer) == ["postgres/globals.sql"]
    pruned = prune(tmp_path / "project", policy, apply=True, store=store, stack=_NoArchive())

    assert pruned["remote"]["deleted"] == [newer]
    assert store.missing_files(BACKUP_ID) == []


def test_a_set_whose_manifest_cannot_be_read_now_is_not_half_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeS3()
    store = RemoteStore(_config(), {}, project="shop", client=client)
    store.upload(_set(tmp_path))

    def busy(*_args: Any) -> None:
        raise _s3_error("SlowDown")

    monkeypatch.setattr(client, "get_object", busy)
    with pytest.raises(RemoteError):
        store.delete(BACKUP_ID)
    assert len(client.buckets["b"]["objects"]) == 2


class _NoArchive:
    def model(self) -> StackModel:
        return StackModel({}, {})


def test_a_bucket_is_tried_by_writing_to_it_and_nothing_stays() -> None:
    s3 = FakeS3(bucket_exists=True)
    assert RemoteStore(_config(), {}, client=s3).try_out() is False
    assert s3.buckets["b"]["objects"] == {}
    s3.read_only = True
    with pytest.raises(RemoteError, match="cannot write to bucket 'b'"):
        RemoteStore(_config(), {}, client=s3).try_out()
