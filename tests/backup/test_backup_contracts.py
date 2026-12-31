"""Contracts and properties for volume archives, project-file swaps, online backups, pruning, and overview."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from phlo.backup import capabilities, engine, overview, project_files, prune, schedule, volumes
from phlo.backup.errors import BackupError
from phlo.backup.stack import Mount, ServiceSpec, StackError, StackModel
from phlo.config import age_keys, project_secrets, sops_dotenv
from phlo.config_schema import BackupRetentionConfig
from phlo.logging import LogRouterHandler

_NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _silence_log_router(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(LogRouterHandler, "emit", lambda _self, _record: None)


def _write(path: Path, data: str | bytes = "v") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data) if isinstance(data, bytes) else path.write_text(data, encoding="utf-8")
    return path


def _tree_snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def _make_tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, data in sorted(files.items()):
            info = tarfile.TarInfo(f"./{rel}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


# -- volumes.backup / restore / archive_digest -----------------------------------------


class FakeVolumeStack:
    """In-memory named-volume engine that stores real tar.gz bytes per volume."""

    def __init__(
        self,
        volumes_map: dict[str, str],
        *,
        initial: dict[str, dict[str, bytes]] | None = None,
        services: dict[str, ServiceSpec] | None = None,
    ) -> None:
        self._volumes = dict(volumes_map)
        self._services = services or {
            "postgres": ServiceSpec(
                "postgres", "postgres:18", (Mount("volume", "pgdata", "/pg", False),)
            ),
            "store": ServiceSpec(
                "store",
                "minio:1",
                tuple(Mount("volume", k, f"/{k}", False) for k in volumes_map if k != "pgdata"),
            ),
        }
        self.data: dict[str, dict[str, bytes]] = {
            name: dict(files) for name, files in (initial or {}).items()
        }
        self.events: list[tuple[Any, ...]] = []

    def model(self) -> StackModel:
        return StackModel(self._services, self._volumes)

    def volume_exists(self, name: str) -> bool:
        return name in self.data

    def create_volume(self, key: str, name: str) -> None:
        self.data.setdefault(name, {})
        self.events.append(("create_volume", key, name))

    def helper(
        self,
        name: str,
        script: str,
        *,
        image: str,
        read_only: bool,
        stdin: Any = None,
        stdout: Any = None,
    ) -> bytes:
        self.events.append(("helper", name, read_only, script))
        if script == volumes._TREE_DIGEST:
            files = self.data[name]
            listing = "".join(
                f"{hashlib.sha256(files[rel]).hexdigest()}  ./{rel}\n"
                for rel in sorted(files, key=lambda item: f"./{item}".encode())
            )
            digest = hashlib.sha256(listing.encode()).hexdigest()
            return f"{digest}\n{len(files)}\n".encode()
        if script in (volumes._ARCHIVE, volumes._LIVE_ARCHIVE):
            assert stdout is not None
            stdout.write(_make_tar_gz(self.data[name]))
            return b""
        if script == volumes._EXTRACT:
            assert stdin is not None
            raw = stdin.read()
            restored: dict[str, bytes] = {}
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
                for member in tar:
                    if member.isreg():
                        handle = tar.extractfile(member)
                        assert handle is not None
                        restored[member.name.removeprefix("./")] = handle.read()
            self.data[name] = restored
            return b""
        if script == "find /volume -mindepth 1 -delete":
            self.data[name] = {}
            return b""
        raise AssertionError(f"unexpected volume helper script: {script}")


def test_volumes_backup_and_restore_round_trip_offline_live_and_absent(tmp_path: Path) -> None:
    stack = FakeVolumeStack(
        {
            "pgdata": "shop_pgdata",
            "phlo-tls": "shop_tls",
            "lake": "shop_lake",
            "cache": "shop_cache",
            "absent": "shop_absent",
        },
        initial={
            "shop_pgdata": {"PG_VERSION": b"18"},
            "shop_tls": {"key.pem": b"private"},
            "shop_lake": {"orders/part-0.parquet": b"PAR1data", "meta/v1.json": b"{}"},
            "shop_cache": {"idx/a.bin": b"abc"},
        },
    )
    ev = volumes.backup(stack, tmp_path / "vols", lambda _m: None, live=frozenset({"lake"}))

    assert set(ev["volumes"]) == {"absent", "cache", "lake"}
    assert "pgdata" not in ev["volumes"] and "phlo-tls" not in ev["volumes"]
    assert ev["volumes"]["absent"] == {"name": "shop_absent", "present": False}
    assert ev["volumes"]["lake"]["online"] is True
    assert ev["volumes"]["cache"]["online"] is False
    assert ev["volumes"]["lake"]["files"] == 2
    assert any(
        e[0] == "helper" and e[1] == "shop_lake" and e[3] == volumes._LIVE_ARCHIVE
        for e in stack.events
    )
    assert any(
        e[0] == "helper" and e[1] == "shop_cache" and e[3] == volumes._ARCHIVE for e in stack.events
    )

    # Mutate engine state: drop lake volume, corrupt cache, populate previously-absent volume.
    del stack.data["shop_lake"]
    stack.data["shop_cache"] = {"stale.bin": b"wrong"}
    stack.data["shop_absent"] = {"added-later.txt": b"must-go"}

    restored = volumes.restore(stack, tmp_path / "vols", ev, lambda _m: None)

    assert ("create_volume", "lake", "shop_lake") in stack.events
    assert stack.data["shop_lake"] == {"orders/part-0.parquet": b"PAR1data", "meta/v1.json": b"{}"}
    assert stack.data["shop_cache"] == {"idx/a.bin": b"abc"}
    assert stack.data["shop_absent"] == {}
    assert volumes.reconcile(ev, restored) == []

    del restored["volumes"]["lake"]
    restored["volumes"]["cache"]["tree_sha256"] = "0" * 64
    assert volumes.reconcile(ev, restored) == [
        "volume cache content differs from the backup",
        "volume lake was not restored",
    ]


_SAFE_NAME = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,8}", fullmatch=True).filter(
    lambda s: s.strip() == s and s not in {".", ".."}
)


@pytest.mark.skipif(os.name == "nt", reason="compares with the POSIX userland digest")
@settings(max_examples=20, deadline=None)
@given(
    files=st.dictionaries(
        st.lists(_SAFE_NAME, min_size=1, max_size=3).map("/".join),
        st.binary(max_size=64),
        min_size=0,
        max_size=8,
    )
)
def test_archive_digest_matches_shell_digest_for_arbitrary_trees(
    tmp_path_factory: pytest.TempPathFactory, files: dict[str, bytes]
) -> None:
    root = tmp_path_factory.mktemp("vol")
    # Avoid file/dir prefix collisions (e.g. "a" and "a/b").
    paths = sorted(files)
    kept: dict[str, bytes] = {}
    for rel in paths:
        if any(other.startswith(rel + "/") for other in paths):
            continue
        _write(root / rel, files[rel])
        kept[rel] = files[rel]
    archive = root.parent / f"{root.name}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root, arcname=".")
    shell_out = subprocess.run(
        ["sh", "-c", volumes._TREE_DIGEST.replace("/volume", str(root))],
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert volumes.archive_digest(archive) == (shell_out[0], int(shell_out[1]))


# -- project_files round-trip, atomic rollback, and secret guards ----------------------


_REL_FILE = st.lists(
    st.sampled_from(["a", "b", "c", "sub", "f.txt", "g.bin"]), min_size=1, max_size=3
).map("/".join)


@settings(max_examples=25, deadline=None)
@given(
    before_files=st.dictionaries(_REL_FILE, st.binary(max_size=32), max_size=6),
    after_files=st.dictionaries(_REL_FILE, st.binary(max_size=32), max_size=6),
)
def test_project_files_backup_restore_round_trip_preserves_caches_and_untracked(
    tmp_path_factory: pytest.TempPathFactory,
    before_files: dict[str, bytes],
    after_files: dict[str, bytes],
) -> None:
    proj = tmp_path_factory.mktemp("proj")
    state_dir = proj / "state"
    state_dir.mkdir()
    _write(proj / "untracked.txt", b"leave-alone")
    _write(state_dir / ".cache" / "uv.bin", b"cached-tool")

    def populate(spec: dict[str, bytes]) -> dict[str, bytes]:
        paths = sorted(spec)
        written: dict[str, bytes] = {}
        for rel in paths:
            if any(other.startswith(rel + "/") for other in paths):
                continue
            _write(state_dir / rel, spec[rel])
            written[rel] = spec[rel]
        return written

    expected = populate(before_files)
    bk = tmp_path_factory.mktemp("bk")
    ev = project_files.backup(proj, [Path("state")], bk)

    # Wipe state (except .cache) and write completely different files.
    for child in list(state_dir.iterdir()):
        if child.name != ".cache":
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    populate(after_files)

    project_files.check_restorable(proj, bk, ev)
    project_files.restore(proj, bk, ev)

    got = {k: v for k, v in _tree_snapshot(state_dir).items() if not k.startswith(".cache/")}
    assert got == expected
    assert (state_dir / ".cache" / "uv.bin").read_bytes() == b"cached-tool"
    assert (proj / "untracked.txt").read_bytes() == b"leave-alone"
    assert project_files.reconcile(proj, ev) == []


@pytest.mark.parametrize("fail_at", [0, 1, 2])
def test_project_files_restore_rolls_back_all_swaps_on_midway_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    proj = tmp_path / "shop"
    _write(proj / "a.txt", "before-a")
    _write(proj / "b.txt", "before-b")
    _write(proj / "dir/c.txt", "before-c")
    bk = tmp_path / "bk"
    ev = project_files.backup(proj, [Path("a.txt"), Path("b.txt"), Path("dir")], bk)

    _write(proj / "a.txt", "live-a")
    _write(proj / "b.txt", "live-b")
    _write(proj / "dir/c.txt", "live-c")
    _write(proj / "dir/extra.txt", "live-extra")
    live_before = _tree_snapshot(proj)

    real_move = shutil.move
    calls = 0

    def flaky_move(src: Any, dst: Any) -> Any:
        nonlocal calls
        if calls == fail_at:
            raise OSError("simulated disk error")
        calls += 1
        return real_move(src, dst)

    monkeypatch.setattr(project_files.shutil, "move", flaky_move)

    with pytest.raises(BackupError, match="as they were before the restore"):
        project_files.restore(proj, bk, ev)

    assert _tree_snapshot(proj) == live_before
    assert not (proj / ".phlo/restore.tmp").exists()


def test_project_files_check_restorable_rejects_unlisted_member_traversal_and_low_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "shop"
    _write(proj / "phlo.yaml", "name: shop\n")
    bk = tmp_path / "bk"
    bk.mkdir()

    # 1. Archive holds a file not listed in evidence["paths"].
    with tarfile.open(bk / project_files.ARCHIVE_NAME, "w:gz") as tar:
        data = b"sneaky"
        info = tarfile.TarInfo("sneaky.txt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    ev_listed = {
        "file": project_files.ARCHIVE_NAME,
        "paths": [{"path": "phlo.yaml", "kind": "file"}],
    }
    with pytest.raises(BackupError, match="does not list"):
        project_files.check_restorable(proj, bk, ev_listed)

    # 2. Archive contains a path escaping the staging directory.
    with tarfile.open(bk / project_files.ARCHIVE_NAME, "w:gz") as tar:
        info = tarfile.TarInfo("phlo.yaml")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(BackupError, match="cannot be put back"):
        project_files.check_restorable(proj, bk, ev_listed)

    # 3. Evidence path escapes project_dir.
    ev_escape = {
        "file": project_files.ARCHIVE_NAME,
        "paths": [{"path": "../outside", "kind": "file"}],
    }
    with pytest.raises(BackupError, match="outside the project"):
        project_files.check_restorable(proj, bk, ev_escape)

    # 4. Corrupt gzip archive.
    (bk / project_files.ARCHIVE_NAME).write_bytes(b"not-a-tar-gz")
    with pytest.raises(BackupError, match="cannot be read"):
        project_files.check_restorable(proj, bk, ev_listed)

    # 5. Insufficient free disk space.
    ev_ok = project_files.backup(proj, [Path("phlo.yaml")], bk)
    monkeypatch.setattr(
        project_files.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(100, 99, 1)
    )
    with pytest.raises(BackupError, match="not enough free space"):
        project_files.check_restorable(proj, bk, ev_ok)


def test_project_files_restore_removes_stale_encrypted_secrets_for_pre_encryption_backup(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "shop"
    _write(proj / ".phlo/secrets/.env", "POSTGRES_PASSWORD=plain-old\n")
    bk = tmp_path / "bk"
    ev = project_files.backup(proj, [Path(".phlo/secrets")], bk)

    # Later the project adopts encrypted secrets.
    _write(proj / ".phlo/secrets.sops.env", "POSTGRES_PASSWORD=ENC[AES256_GCM,data:x]\n")
    _write(proj / ".phlo/secrets/.env", "POSTGRES_PASSWORD=newer\n")

    project_files.restore(proj, bk, ev)

    assert not (proj / ".phlo/secrets.sops.env").exists()
    assert (proj / ".phlo/secrets/.env").read_text() == "POSTGRES_PASSWORD=plain-old\n"


def test_unopenable_secrets_catches_wrong_age_key_and_provider_mismatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "shop"
    proj.mkdir()
    bk = tmp_path / "bk"

    # 1. Encrypted secrets with wrong age key.
    good_key_file = tmp_path / "good.txt"
    other_key_file = tmp_path / "other.txt"
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(good_key_file))
    id_backup, _ = age_keys.ensure_identity()
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(other_key_file))
    age_keys.ensure_identity()
    encrypted = sops_dotenv.encrypt({"KEY": "secret"}, [age_keys.public_key(id_backup)])
    _write(proj / ".phlo/secrets.sops.env", encrypted)
    ev_enc = project_files.backup(proj, [Path(".phlo/secrets.sops.env")], bk)

    problem = project_files.unopenable_secrets(bk, ev_enc, proj)
    assert problem is not None and "cannot be opened here" in problem

    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(good_key_file))
    assert project_files.unopenable_secrets(bk, ev_enc, proj) is None

    # 2. Backup has local secrets, but phlo.yaml now uses a secret manager.
    (proj / ".phlo/secrets.sops.env").unlink()
    _write(proj / ".phlo/secrets/.env", "KEY=val\n")
    ev_local = project_files.backup(proj, [Path(".phlo/secrets")], bk)
    monkeypatch.setattr(project_secrets, "provider_settings", lambda _p: ("aws", {}))
    mismatch = project_files.unopenable_secrets(bk, ev_local, proj)
    assert mismatch is not None and "phlo secrets use" in mismatch

    # 3. Backup uses secret manager revision that is no longer available.
    ev_mgr = {**ev_local, "secrets_provider": {"provider": "aws", "version": "v7"}}
    monkeypatch.setattr(
        project_secrets, "check_secrets_revision", lambda _p, _h: "version v7 was deleted"
    )
    missing = project_files.unopenable_secrets(bk, ev_mgr, proj)
    assert missing is not None and "version v7 was deleted" in missing

    # 4. If restoring secret manager revision fails, project files roll back cleanly.
    _write(proj / ".phlo/secrets/.env", "KEY=live\n")
    monkeypatch.setattr(
        project_secrets,
        "restore_secrets_revision",
        lambda _p, _h: (_ for _ in ()).throw(RuntimeError("vault sealed")),
    )
    with pytest.raises(BackupError, match="vault sealed"):
        project_files.restore(proj, bk, ev_mgr)
    assert (proj / ".phlo/secrets/.env").read_text() == "KEY=live\n"


# -- engine online backup, verification, and restore edge cases ------------------------


class _OnlineStack:
    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir
        self.phlo_dir = project_dir / ".phlo"
        self.project_name = "shop"
        self.engine = "docker"
        self.running = ["postgres", "minio", "trino", "api", "ui"]
        self.events: list[tuple[Any, ...]] = []
        self._model = StackModel(
            services={
                "postgres": ServiceSpec(
                    "postgres", "postgres:18", (Mount("volume", "pgdata", "/pg", False),)
                ),
                "minio": ServiceSpec(
                    "minio",
                    "minio:1",
                    (Mount("volume", "lake", "/data", False),),
                    labels={capabilities.ONLINE_LABEL: "true"},
                ),
                "trino": ServiceSpec("trino", "trino:1", depends_on=("minio",)),
                "api": ServiceSpec(
                    "api",
                    "api:1",
                    (
                        Mount("volume", "api-state", "/var/lib/api", False),
                        Mount("bind", str(project_dir / ".phlo/state"), "/state", False),
                    ),
                ),
                "ui": ServiceSpec("ui", "ui:1", depends_on=("api",)),
            },
            volumes={"pgdata": "shop_pgdata", "lake": "shop_lake", "api-state": "shop_api"},
        )

    def model(self) -> StackModel:
        return self._model

    def running_services(self) -> list[str]:
        return list(self.running)

    def stop(self, services: Sequence[str]) -> None:
        names = list(services)
        self.events.append(("stop", names))
        self.running = [s for s in self.running if s not in names]

    def start(self, services: Sequence[str]) -> None:
        names = list(services)
        self.events.append(("start", names))
        for s in names:
            if s not in self.running:
                self.running.append(s)

    def up(self, services: Sequence[str], *, wait: bool = True) -> None:
        names = list(services)
        self.events.append(("up", names, wait))
        for s in names:
            if s not in self.running:
                self.running.append(s)

    def reload(self) -> None:
        self.events.append(("reload",))

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        self.events.append(("wait_healthy", list(services), timeout))
        return []

    def run(self, cmd: Sequence[str], **_kw: Any) -> bytes:
        return b""


@pytest.mark.parametrize("running", [True, False])
@pytest.mark.parametrize("restart", [True, False])
def test_a_backup_does_the_steps_that_an_upgrade_says_it_will(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running: bool, restart: bool
) -> None:
    _write(tmp_path / "phlo.yaml", "name: shop\n")
    stack = _OnlineStack(tmp_path)
    if not running:
        stack.running = []
    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(engine.postgres, "dump", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.pitr, "base_backups", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.volumes, "backup", lambda *_a, **_k: {})
    done: list[str] = []
    monkeypatch.setattr(engine.steps, "step", done.append)
    engine.create_backup(tmp_path, stack=stack, space_check=False, restart=restart)
    assert done == engine.steps_of_backup(running=running, restart=restart)
    assert any(event[0] == "start" for event in stack.events) == (running and restart)


def test_a_stack_starts_again_when_the_backup_cannot_be_written_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_args: object) -> None:
        raise OSError("disk full")

    _write(tmp_path / "phlo.yaml", "name: shop\n")
    stack = _OnlineStack(tmp_path)
    before = set(stack.running)
    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(engine.postgres, "dump", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.pitr, "base_backups", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.volumes, "backup", lambda *_a, **_k: {})
    monkeypatch.setattr(engine, "_finish_set", full)
    with pytest.raises(OSError, match="disk full"):
        engine.create_backup(tmp_path, stack=stack, space_check=False, restart=False)
    assert set(stack.running) == before


@pytest.mark.parametrize("online", [True, False])
def test_what_was_stopped_starts_again_when_someone_ends_a_backup_half_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, online: bool
) -> None:
    _write(tmp_path / "phlo.yaml", "name: shop\n")
    stack = _OnlineStack(tmp_path)
    stop = stack.stop

    def ended_after_the_first(services: Sequence[str]) -> None:
        stop(list(services)[:1])
        raise KeyboardInterrupt

    monkeypatch.setattr(stack, "stop", ended_after_the_first)
    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(engine.postgres, "dump", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.pitr, "base_backups", lambda *_a, **_k: {})
    before = set(stack.running)
    with pytest.raises(KeyboardInterrupt):
        engine.create_backup(tmp_path, stack=stack, online=online, space_check=False)
    assert set(stack.running) == before


def test_online_backup_dumps_postgres_first_pauses_only_non_online_writers_and_copies_live_volumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "phlo.yaml", "name: shop\n")
    _write(tmp_path / ".phlo/state/app.db", b"db")
    stack = _OnlineStack(tmp_path)
    seen_live: list[frozenset[str]] = []

    def fake_pg_dump(s: Any, dest: Path, _prog: Any) -> dict[str, Any]:
        stack.events.append(("pg.dump", list(stack.running)))
        _write(dest / "globals.sql", "-- roles\n")
        _write(dest / "app.dump", b"dump")
        return {"globals": "globals.sql", "databases": {"app": {"file": "app.dump", "rows": {}}}}

    def fake_vol_backup(
        s: Any, dest: Path, _prog: Any, *, live: frozenset[str] = frozenset()
    ) -> dict[str, Any]:
        seen_live.append(live)
        stack.events.append(("vol.backup", sorted(live), list(stack.running)))
        _write(dest / "lake.tar.gz", b"lake")
        _write(dest / "api-state.tar.gz", b"api")
        return {
            "volumes": {
                "lake": {
                    "name": "shop_lake",
                    "present": True,
                    "file": "lake.tar.gz",
                    "tree_sha256": "a",
                },
                "api-state": {
                    "name": "shop_api",
                    "present": True,
                    "file": "api-state.tar.gz",
                    "tree_sha256": "b",
                },
            }
        }

    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(engine.postgres, "dump", fake_pg_dump)
    monkeypatch.setattr(engine.pitr, "base_backups", lambda *_a, **_k: {})
    monkeypatch.setattr(engine.volumes, "backup", fake_vol_backup)

    result = engine.create_backup(tmp_path, stack=stack, online=True, space_check=False)

    assert result.manifest["mode"] == "online"
    assert result.manifest["paused_services"] == ["api", "ui"]
    # Postgres was dumped BEFORE api/ui were paused; minio and trino stayed running throughout.
    pg_idx = stack.events.index(("pg.dump", ["postgres", "minio", "trino", "api", "ui"]))
    stop_idx = stack.events.index(("stop", ["api", "ui"]))
    vol_idx = stack.events.index(("vol.backup", ["lake"], ["postgres", "minio", "trino"]))
    start_idx = stack.events.index(("start", ["api", "ui"]))
    assert pg_idx < stop_idx < vol_idx < start_idx
    assert seen_live == [frozenset({"lake"})]
    assert engine.verify_backup(result.path).ok


def test_verify_backup_catches_symlink_missing_parts_and_unlisted_referenced_files(
    tmp_path: Path,
) -> None:
    set_dir = tmp_path / "20261208T100000Z-abcdef"
    set_dir.mkdir()
    outside = _write(tmp_path / "outside.bin", b"secret")
    _write(set_dir / "project/files.tar.gz", b"proj")
    (set_dir / "project/link.bin").symlink_to(outside)

    manifest = {
        "format": engine.FORMAT,
        "format_version": engine.FORMAT_VERSION,
        "backup_id": set_dir.name,
        "parts": {
            "project": {"file": "files.tar.gz"},
            # Missing postgres and volumes parts; pitr refers to an unlisted file.
            "pitr": {"services": {"postgres": {"file": "postgres.base.tar.gz"}}},
        },
        "files": [
            {
                "path": "project/files.tar.gz",
                "size": 4,
                "sha256": hashlib.sha256(b"proj").hexdigest(),
            },
            {
                "path": "project/link.bin",
                "size": 6,
                "sha256": hashlib.sha256(b"secret").hexdigest(),
            },
        ],
    }
    _write(set_dir / engine.MANIFEST_NAME, json.dumps(manifest))

    ver = engine.verify_backup(set_dir)
    assert not ver.ok
    joined = "\n".join(ver.problems)
    assert "no postgres part" in joined
    assert "no volumes part" in joined
    assert "not a plain file inside the backup" in joined
    assert "pitr/postgres.base.tar.gz" in joined


def test_restore_backup_warns_when_settings_changed_and_reports_failed_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "phlo.yaml", "name: shop\n")
    stack = _OnlineStack(tmp_path)
    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(
        engine.postgres,
        "dump",
        lambda s, d, p: (
            _write(d / "globals.sql", "--\n"),
            {"globals": "globals.sql", "databases": {}},
        )[1],
    )
    monkeypatch.setattr(engine.pitr, "base_backups", lambda *_a, **_k: {})
    monkeypatch.setattr(
        engine.volumes,
        "backup",
        lambda s, d, p, **kw: {"volumes": {}},
    )
    made = engine.create_backup(tmp_path, stack=stack, space_check=False)

    # Change phlo.yaml after the backup so restoring it changes settings.
    _write(tmp_path / "phlo.yaml", "name: shop\nbackup:\n  online: true\n")
    monkeypatch.setattr(engine.volumes, "restore", lambda *_a, **_k: {"volumes": {}})
    monkeypatch.setattr(engine.postgres, "restore", lambda *_a, **_k: {"databases": {}})

    res = engine.restore_backup(tmp_path, made.backup_id, confirm=made.backup_id, stack=stack)
    assert any("settings are back" in w for w in res.warnings)

    # When stack.up(running) fails after restore succeeded, raise a clear BackupError.
    real_up = stack.up

    def fail_on_all(services: Sequence[str], *, wait: bool = True) -> None:
        if len(services) > 1:
            raise StackError("port 8080 busy")
        real_up(services, wait=wait)

    monkeypatch.setattr(stack, "up", fail_on_all)
    with pytest.raises(BackupError, match="not every service started: port 8080 busy"):
        engine.restore_backup(tmp_path, made.backup_id, confirm=made.backup_id, stack=stack)


# -- prune.plan Hypothesis invariants --------------------------------------------------


_ROW_SPEC = st.tuples(
    st.integers(min_value=0, max_value=120),  # age in days
    st.booleans(),  # readable
    st.booleans(),  # damaged
    st.booleans(),  # protected
)


@settings(max_examples=80, deadline=None)
@given(
    specs=st.lists(_ROW_SPEC, min_size=1, max_size=12),
    keep_last=st.one_of(st.none(), st.integers(min_value=1, max_value=6)),
    keep_days=st.one_of(st.none(), st.integers(min_value=1, max_value=60)),
)
def test_prune_plan_invariants_never_drop_newest_whole_unreadable_or_protected(
    specs: list[tuple[int, bool, bool, bool]],
    keep_last: int | None,
    keep_days: int | None,
) -> None:
    if keep_last is None and keep_days is None:
        keep_last = 1
    policy = BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days)
    rows: list[dict[str, Any]] = []
    protected: dict[str, str] = {}
    for idx, (age_days, readable, damaged, is_prot) in enumerate(specs):
        created = _NOW - timedelta(days=age_days, minutes=idx)
        bid = created.strftime("%Y%m%dT%H%M%SZ") + f"-{idx:06x}"
        rows.append(
            {
                "backup_id": bid,
                "created_at": created.isoformat(),
                "readable": readable,
                "damaged": damaged,
            }
        )
        if is_prot:
            protected[bid] = "upgrade rollback"

    result = prune.plan(rows, policy, now=_NOW, protected=protected)
    kept, deleted = set(result.keep), set(result.delete)
    all_ids = {r["backup_id"] for r in rows}

    # Exact disjoint partition.
    assert kept.isdisjoint(deleted) and (kept | deleted) == all_ids

    # Unreadable and protected sets are NEVER deleted.
    for row in rows:
        if not row["readable"] or row["backup_id"] in protected:
            assert row["backup_id"] in kept

    # Whole readable sets, ordered newest-first by backup_id.
    ordered = sorted(rows, key=lambda r: r["backup_id"], reverse=True)
    whole = [r for r in ordered if r["readable"] and not r["damaged"]]

    if whole:
        # Newest whole set is ALWAYS kept.
        assert whole[0]["backup_id"] in kept
        # At least min(keep_last, len(whole)) newest whole sets are kept.
        if keep_last is not None:
            for row in whole[:keep_last]:
                assert row["backup_id"] in kept
    else:
        # When NO set is whole, no readable damaged set is deleted either.
        for row in ordered:
            if row["readable"]:
                assert row["backup_id"] in kept

    mandatory = set(protected) | {r["backup_id"] for r in rows if not r["readable"]}
    mandatory.update(r["backup_id"] for r in whole[: max(1, keep_last or 0)])
    if not whole:
        mandatory.update(r["backup_id"] for r in rows)
    if keep_days is not None:
        mandatory.update(
            r["backup_id"]
            for r in rows
            if _NOW - datetime.fromisoformat(r["created_at"]) < timedelta(days=keep_days)
        )
    assert kept == mandatory
    assert deleted == all_ids - mandatory

    # Every readable set strictly younger than keep_days is kept.
    if keep_days is not None:
        for row in rows:
            if row["readable"]:
                age = _NOW - datetime.fromisoformat(row["created_at"])
                if age < timedelta(days=keep_days):
                    assert row["backup_id"] in kept


# -- backup.overview -------------------------------------------------------------------


def test_overview_reports_checks_retention_remote_and_schedule_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(
        tmp_path / "phlo.yaml",
        (
            "name: shop\n"
            "infrastructure:\n  container_backend: none\n"
            "backup:\n"
            "  schedule: '0 2 * * *'\n"
            "  online: false\n"
            "  retention:\n    keep_days: 14\n    keep_last: 5\n"
            "  remote:\n"
            "    endpoint: 'https://s3.example.com'\n"
            "    bucket: backups\n"
            "    object_lock:\n      days: 7\n"
        ),
    )
    # Schedule configured in phlo.yaml but not installed.
    monkeypatch.setattr(schedule, "installed", lambda _r: schedule.Installed("cron", None, None))
    data = overview.overview(tmp_path)
    assert data["keep_days"] == 14 and data["keep_last"] == 5
    assert data["waits_for_runs"] is True
    assert data["remote"] == {
        "endpoint": "https://s3.example.com",
        "bucket": "backups",
        "locked_days": 7,
    }
    assert data["free_bytes"] > 0
    assert "does not run it" in data["schedule"]["problem"]

    # Installed cron expression differs from phlo.yaml.
    drifted = schedule.cron_line(tmp_path, "30 4 * * *")
    monkeypatch.setattr(schedule, "installed", lambda _r: schedule.Installed("cron", drifted, None))
    report = overview.schedule_report(tmp_path, overview.load_backup_config(tmp_path))
    assert "differs from backup.schedule" in report["problem"]

    # Matching schedule clears the problem.
    matching = schedule.cron_line(tmp_path, "0 2 * * *")
    monkeypatch.setattr(
        schedule, "installed", lambda _r: schedule.Installed("cron", matching, None)
    )
    ok_report = overview.schedule_report(tmp_path, overview.load_backup_config(tmp_path))
    assert "problem" not in ok_report
