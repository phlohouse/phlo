"""Contracts for PostgreSQL WAL archiving and point-in-time recovery."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.backup import capabilities, engine, pitr, recovery
from phlo.backup.pitr import PitrError
from phlo.backup.stack import Mount, ServiceSpec, StackError, StackModel
from phlo.logging import LogRouterHandler

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

_WAL_1 = "000000010000000000000002"
_WAL_2 = "000000010000000000000005"
_WAL_T2 = "000000020000000000000005"


@pytest.fixture(autouse=True)
def _silence_log_router(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(LogRouterHandler, "emit", lambda _self, _record: None)


def _clock(monotonic: Callable[[], float] = time.monotonic) -> SimpleNamespace:
    """A clock for one module that never waits."""
    return SimpleNamespace(monotonic=monotonic, sleep=lambda _seconds: None)


def _base_tar_bytes(
    start_wal: str = _WAL_1, timeline: int = 1, *, include_label: bool = True
) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        if include_label:
            label = (
                f"START WAL LOCATION: 0/2000028 (file {start_wal})\nSTART TIMELINE: {timeline}\n"
            ).encode()
            info = tarfile.TarInfo("backup_label")
            info.size = len(label)
            tar.addfile(info, io.BytesIO(label))
        data = b"PG_VERSION\n18\n"
        info = tarfile.TarInfo("PG_VERSION")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _write_pitr_backup_set(
    project_dir: Path,
    backup_id: str,
    *,
    service: str = "postgres",
    finished_at: str,
    server_version: str = "18.1",
    data_directory: str = "/var/lib/postgresql/18/docker",
    owner: str = "999:999",
    start_wal: str = _WAL_1,
    archive: str = "/wal",
    tamper: bool = False,
) -> Path:
    set_dir = project_dir / engine.DEFAULT_DIR / backup_id
    set_dir.mkdir(parents=True)
    base_bytes = _base_tar_bytes(start_wal=start_wal)
    files_map = {
        "project/files.tar.gz": b"proj",
        "postgres/globals.sql": b"-- roles\n",
        "volumes/store.tar.gz": b"vol",
        f"pitr/{service}.base.tar.gz": base_bytes,
    }
    records = []
    for rel, content in files_map.items():
        path = set_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        records.append(
            {
                "path": rel,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    if tamper:
        (set_dir / f"pitr/{service}.base.tar.gz").write_bytes(b"corrupted")
    manifest = {
        "format": engine.FORMAT,
        "format_version": engine.FORMAT_VERSION,
        "backup_id": backup_id,
        "created_at": finished_at,
        "parts": {
            "project": {"file": "files.tar.gz", "paths": []},
            "postgres": {"globals": "globals.sql", "databases": {}},
            "volumes": {"volumes": {"store": {"present": True, "file": "store.tar.gz"}}},
            "pitr": {
                "services": {
                    service: {
                        "file": f"{service}.base.tar.gz",
                        "archive": archive,
                        "server_version": server_version,
                        "data_directory": data_directory,
                        "owner": owner,
                        "start_wal": start_wal,
                        "timeline": 1,
                        "finished_at": finished_at,
                    }
                }
            },
        },
        "files": records,
    }
    (set_dir / engine.MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return set_dir


class FakePitrStack:
    """In-memory ComposeStack double for PITR archiving and recovery contracts."""

    def __init__(
        self,
        project_dir: Path,
        *,
        services: dict[str, ServiceSpec] | None = None,
        volumes: dict[str, str] | None = None,
        running: Sequence[str] = ("postgres", "api"),
        archive_mode: str = "on",
        server_version: str = "18.1",
        data_directory: str = "/var/lib/postgresql/18/docker",
        owner: str = "999:999",
        base_tar: bytes | None = None,
    ) -> None:
        self.project_dir = project_dir
        self.project_name = "shop"
        self.engine = "docker"
        self._services = services or {
            "postgres": ServiceSpec(
                "postgres",
                "postgres:18.1-alpine",
                mounts=(
                    Mount("volume", "pgdata", "/var/lib/postgresql", False),
                    Mount("volume", "pgwal", "/wal", False),
                ),
                labels={
                    capabilities.PITR_LABEL: capabilities.PITR_POSTGRES_WAL,
                    capabilities.PITR_ARCHIVE_LABEL: "/wal",
                },
                environment={"POSTGRES_USER": "phlo_admin"},
            ),
            "api": ServiceSpec("api", "api:1"),
        }
        self._volumes = volumes or {"pgdata": "shop_pgdata", "pgwal": "shop_pgwal"}
        self.existing_volumes: set[str] = set(self._volumes.values())
        self.running: list[str] = list(running)
        self.archive_mode = archive_mode
        self.server_version = server_version
        self.data_directory = data_directory
        self.owner = owner
        self.base_tar = base_tar if base_tar is not None else _base_tar_bytes()
        self.finished_at = "2026-12-08T10:00:00+00:00"
        self.archive_files: list[str] = [
            f"{_WAL_1}.gz",
            f"{_WAL_2}.gz",
            "README.txt",
            "00000001.history",
        ]
        self.archive_size_kb = 420
        self.stat_archiver_row = f'{_WAL_2}\t"2026-12-08T10:05:00+00:00"\t1\t{_WAL_1}'
        self.switched_segment = _WAL_2
        self.last_archived_sequence: list[str] = [_WAL_2]
        self.recovery_responses: list[str | Exception] = ["f"]
        self.logs_sequence: list[str] = [
            "LOG:  last completed transaction was at log time 2026-12-08 10:29:59.123+00\n"
        ]
        self.databases = ["dagster", "nessie", "postgres"]
        self.timeline = 2
        self.volume_users: dict[str, list[str]] = {}
        self.events: list[tuple[Any, ...]] = []
        self.psql_statements: list[str] = []
        self.helper_calls: list[dict[str, Any]] = []
        self.commands: list[list[str]] = []

    def model(self) -> StackModel:
        return StackModel(self._services, self._volumes)

    def running_services(self) -> list[str]:
        return list(self.running)

    def volume_exists(self, name: str) -> bool:
        return name in self.existing_volumes

    def create_volume(self, key: str, name: str) -> None:
        self.existing_volumes.add(name)
        self.events.append(("create_volume", key, name))

    def compose_cmd(self, *args: str) -> list[str]:
        return [self.engine, "compose", "-p", self.project_name, *args]

    def helper_run_args(self) -> list[str]:
        return [self.engine, "run", "--rm", "--network", "none", "--user", "0:0"]

    def stop(self, services: Sequence[str]) -> None:
        names = list(services)
        self.events.append(("stop", names))
        self.running = [s for s in self.running if s not in names]

    def up(self, services: Sequence[str], *, wait: bool = True) -> None:
        names = list(services)
        self.events.append(("up", names, wait))
        for name in names:
            if name not in self.running:
                self.running.append(name)

    def run(self, cmd: Sequence[str], **_kw: Any) -> bytes:
        argv = list(cmd)
        self.commands.append(argv)
        if argv[1:3] == ["ps", "-aq"]:
            vol = argv[-1].removeprefix("volume=")
            return ("\n".join(self.volume_users.get(vol, [])) + "\n").encode()
        if argv[1] == "rm":
            self.events.append(("rm_containers", argv[3:]))
            return b""
        if argv[1:3] == ["volume", "rm"]:
            self.existing_volumes.discard(argv[3])
            self.events.append(("volume_rm", argv[3]))
            return b""
        if argv[1:3] == ["volume", "create"]:
            self.existing_volumes.add(argv[3])
            self.events.append(("volume_create", argv[3]))
            return b""
        if argv[1] == "run" and "cp -a /from/. /to/" in argv:
            self.events.append(
                ("copy_volume", argv[argv.index("-v") + 1], argv[argv.index("-v") + 3])
            )
            return b""
        if "logs" in argv:
            text = (
                self.logs_sequence[0] if len(self.logs_sequence) == 1 else self.logs_sequence.pop(0)
            )
            return text.encode()
        raise AssertionError(f"unexpected run command: {argv}")

    def helper(
        self,
        volume: str,
        script: str,
        *,
        image: str,
        read_only: bool,
        stdin: Any = None,
        **_kw: Any,
    ) -> bytes:
        payload = stdin.read() if hasattr(stdin, "read") else stdin
        self.helper_calls.append(
            {
                "volume": volume,
                "script": script,
                "image": image,
                "read_only": read_only,
                "stdin": payload,
            }
        )
        self.events.append(("helper", volume, read_only))
        return b""

    def exec(
        self, service: str, args: Sequence[str], *, stdin: bytes | None = None, stdout: Any = None
    ) -> bytes:
        argv = list(args)
        self.events.append(("exec", service, argv[0]))
        if argv[0] == "pg_basebackup":
            assert stdout is not None
            stdout.write(self.base_tar)
            return b""
        if argv[0] == "stat":
            return f"{self.owner}\n".encode()
        if argv[0] == "ls":
            return ("\n".join(self.archive_files) + "\n").encode()
        if argv[0] == "du":
            return f"{self.archive_size_kb}\t/wal\n".encode()
        if argv[0] == "pg_archivecleanup":
            self.events.append(("pg_archivecleanup", argv))
            return b""
        if argv[0] == "psql":
            sql = (stdin or b"").decode()
            self.psql_statements.append(sql)
            return self._handle_psql(sql).encode()
        raise AssertionError(f"unexpected exec: {argv}")

    def _handle_psql(self, sql: str) -> str:
        if "SHOW archive_mode;" in sql:
            return f"{self.archive_mode}\n"
        if "SHOW server_version;" in sql:
            return f"{self.server_version}\n"
        if "SHOW data_directory;" in sql:
            return f"{self.data_directory}\n"
        if "to_json(now())" in sql:
            return f'"{self.finished_at}"\n'
        if "pg_stat_archiver" in sql and "failed_count" in sql:
            return f"{self.stat_archiver_row}\n"
        if "pg_switch_wal()" in sql:
            return f"{self.switched_segment}\n"
        if "last_archived_wal" in sql:
            val = (
                self.last_archived_sequence[0]
                if len(self.last_archived_sequence) == 1
                else self.last_archived_sequence.pop(0)
            )
            return f"{val}\n"
        if "pg_is_in_recovery()" in sql:
            nxt = (
                self.recovery_responses[0]
                if len(self.recovery_responses) == 1
                else self.recovery_responses.pop(0)
            )
            if isinstance(nxt, Exception):
                raise nxt
            return f"{nxt}\n"
        if "pg_control_checkpoint()" in sql:
            return f"{self.timeline}\n"
        if "FROM pg_database" in sql:
            return "\n".join(self.databases) + "\n"
        if "ALTER SYSTEM RESET" in sql or "pg_reload_conf()" in sql:
            return ""
        raise AssertionError(f"unexpected SQL: {sql}")


# -- pitr.base_backups -----------------------------------------------------------------


def test_base_backups_returns_empty_when_no_service_declares_pitr(tmp_path: Path) -> None:
    stack = FakePitrStack(
        tmp_path,
        services={"postgres": ServiceSpec("postgres", "postgres:18")},
        volumes={},
    )
    assert pitr.base_backups(stack, tmp_path / "pitr", lambda _m: None) == {}


def test_base_backups_skips_stopped_service_and_reports_progress(tmp_path: Path) -> None:
    stack = FakePitrStack(tmp_path, running=["api"])
    msgs: list[str] = []
    assert pitr.base_backups(stack, tmp_path / "pitr", msgs.append) == {}
    assert any("Skipping" in m and "postgres" in m for m in msgs)
    assert not (tmp_path / "pitr").exists()


def test_base_backups_refuses_when_archive_mode_is_off(tmp_path: Path) -> None:
    stack = FakePitrStack(tmp_path, archive_mode="off")
    with pytest.raises(PitrError, match="does not archive yet"):
        pitr.base_backups(stack, tmp_path / "pitr", lambda _m: None)
    assert not (tmp_path / "pitr").exists()


@pytest.mark.parametrize("mode", ["on", "always"])
def test_base_backups_captures_label_metadata_and_archive(tmp_path: Path, mode: str) -> None:
    stack = FakePitrStack(
        tmp_path,
        archive_mode=mode,
        base_tar=_base_tar_bytes(start_wal=_WAL_2, timeline=3),
    )
    dest = tmp_path / "pitr"
    result = pitr.base_backups(stack, dest, lambda _m: None)
    rec = result["services"]["postgres"]
    assert (dest / "postgres.base.tar.gz").is_file()
    assert rec == {
        "file": "postgres.base.tar.gz",
        "archive": "/wal",
        "server_version": "18.1",
        "data_directory": "/var/lib/postgresql/18/docker",
        "owner": "999:999",
        "start_wal": _WAL_2,
        "timeline": 3,
        "finished_at": "2026-12-08T10:00:00+00:00",
    }


def test_base_backups_refuses_tarball_without_backup_label(tmp_path: Path) -> None:
    stack = FakePitrStack(tmp_path, base_tar=_base_tar_bytes(include_label=False))
    with pytest.raises(PitrError, match="holds no backup_label"):
        pitr.base_backups(stack, tmp_path / "pitr", lambda _m: None)


# -- pitr.archive_status / cleanup_archive / switch_and_wait ---------------------------


def test_archive_status_counts_only_gzipped_wal_segments_and_reads_archiver_stats(
    tmp_path: Path,
) -> None:
    stack = FakePitrStack(tmp_path)
    status = pitr.archive_status(stack, "postgres", "/wal")
    assert status == {
        "service": "postgres",
        "archive": "/wal",
        "archive_mode": "on",
        "segments": 2,
        "oldest_segment": _WAL_1,
        "newest_segment": _WAL_2,
        "size_kb": 420,
        "last_archived_wal": _WAL_2,
        "last_archived_time": "2026-12-08T10:05:00+00:00",
        "failed_count": 1,
        "last_failed_wal": _WAL_1,
    }


@pytest.mark.parametrize(
    "bad_wal", ["", "00000001000000000000000g", "abc", "../000000010000000000000001"]
)
def test_cleanup_archive_rejects_invalid_wal_segment_before_exec(
    tmp_path: Path, bad_wal: str
) -> None:
    stack = FakePitrStack(tmp_path)
    with pytest.raises(PitrError, match="not a WAL segment name"):
        pitr.cleanup_archive(stack, "postgres", "/wal", bad_wal, lambda _m: None)
    assert stack.events == []


def test_cleanup_archive_invokes_pg_archivecleanup_with_gz_suffix(tmp_path: Path) -> None:
    stack = FakePitrStack(tmp_path)
    pitr.cleanup_archive(stack, "postgres", "/wal", _WAL_2, lambda _m: None)
    assert ("pg_archivecleanup", ["pg_archivecleanup", "-x", ".gz", "/wal", _WAL_2]) in stack.events


def test_switch_and_wait_compares_timeline_independent_positions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = FakePitrStack(tmp_path)
    stack.switched_segment = _WAL_2
    # Timeline 2 at an earlier position (0004) must NOT satisfy position 0005;
    # timeline 2 at position 0005 MUST satisfy it.
    stack.last_archived_sequence = [_WAL_1, "000000020000000000000004", _WAL_T2]
    ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0])
    monkeypatch.setattr(pitr, "time", _clock(lambda: next(ticks)))

    assert pitr.switch_and_wait(stack, "postgres", timeout=10) == _WAL_2
    assert len([s for s in stack.psql_statements if "last_archived_wal" in s]) == 3


def test_switch_and_wait_raises_on_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stack = FakePitrStack(tmp_path)
    stack.switched_segment = _WAL_2
    stack.last_archived_sequence = [_WAL_1]
    ticks = iter([0.0, 5.0, 11.0])
    monkeypatch.setattr(pitr, "time", _clock(lambda: next(ticks)))

    with pytest.raises(PitrError, match=f"did not archive WAL segment {_WAL_2}"):
        pitr.switch_and_wait(stack, "postgres", timeout=10)


# -- recovery.plan_recovery ------------------------------------------------------------


def test_plan_recovery_picks_newest_valid_base_and_excludes_archive_mount(tmp_path: Path) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261207T100000Z-aaaaaa", finished_at="2026-12-07T10:00:00+00:00"
    )
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    _write_pitr_backup_set(
        tmp_path, "20261208T140000Z-cccccc", finished_at="2026-12-08T14:00:00+00:00"
    )
    stack = FakePitrStack(tmp_path)
    plan = recovery.plan_recovery(tmp_path, "2026-12-08T11:30:00Z", stack=stack)

    assert plan.backup_id == "20261208T100000Z-bbbbbb"
    assert plan.volume_key == "pgdata" and plan.volume == "shop_pgdata"
    assert plan.archive == "/wal"
    assert plan.relative_data_dir == "18/docker"
    assert plan.to_dict()["base_backup"] == "20261208T100000Z-bbbbbb"


def test_plan_recovery_refuses_future_time(tmp_path: Path) -> None:
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    with pytest.raises(PitrError, match="in the future"):
        recovery.plan_recovery(tmp_path, future, stack=FakePitrStack(tmp_path))


def test_plan_recovery_refuses_tampered_base_backup(tmp_path: Path) -> None:
    _write_pitr_backup_set(
        tmp_path,
        "20261208T100000Z-bbbbbb",
        finished_at="2026-12-08T10:00:00+00:00",
        tamper=True,
    )
    with pytest.raises(PitrError, match="failed verification"):
        recovery.plan_recovery(tmp_path, "2026-12-08T11:00:00Z", stack=FakePitrStack(tmp_path))


def test_plan_recovery_refuses_major_version_mismatch(tmp_path: Path) -> None:
    _write_pitr_backup_set(
        tmp_path,
        "20261208T100000Z-bbbbbb",
        finished_at="2026-12-08T10:00:00+00:00",
        server_version="17.4",
    )
    with pytest.raises(PitrError, match="PostgreSQL 17.*now runs 18"):
        recovery.plan_recovery(tmp_path, "2026-12-08T11:00:00Z", stack=FakePitrStack(tmp_path))


def test_plan_recovery_handles_multiple_or_unknown_archiving_services(tmp_path: Path) -> None:
    labels = {
        capabilities.PITR_LABEL: capabilities.PITR_POSTGRES_WAL,
        capabilities.PITR_ARCHIVE_LABEL: "/wal",
    }
    multi = FakePitrStack(
        tmp_path,
        services={
            "pg1": ServiceSpec("pg1", "postgres:18", labels=labels),
            "pg2": ServiceSpec("pg2", "postgres:18", labels=labels),
        },
    )
    with pytest.raises(PitrError, match="name the service"):
        recovery.plan_recovery(tmp_path, "2026-12-08T11:00:00Z", stack=multi)
    with pytest.raises(PitrError, match="does not archive WAL"):
        recovery.plan_recovery(tmp_path, "2026-12-08T11:00:00Z", service="api", stack=multi)


def test_plan_recovery_refuses_service_without_data_volume(tmp_path: Path) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    labels = {
        capabilities.PITR_LABEL: capabilities.PITR_POSTGRES_WAL,
        capabilities.PITR_ARCHIVE_LABEL: "/wal",
    }
    no_data = FakePitrStack(
        tmp_path,
        services={
            "postgres": ServiceSpec(
                "postgres",
                "postgres:18",
                mounts=(Mount("volume", "pgwal", "/wal", False),),
                labels=labels,
            )
        },
        volumes={"pgwal": "shop_pgwal"},
    )
    with pytest.raises(PitrError, match="mounts no data volume"):
        recovery.plan_recovery(tmp_path, "2026-12-08T11:00:00Z", stack=no_data)


# -- recovery.restore_to_time ----------------------------------------------------------


def test_restore_to_time_preserves_old_volume_replays_resets_and_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    stack = FakePitrStack(tmp_path, running=["postgres", "api"])
    stack.volume_users["shop_pgdata"] = ["cid-pg"]
    # First poll: still starting (StackError); second: still in recovery ('t'); third: promoted ('f').
    stack.recovery_responses = [StackError("starting"), "t", "f"]
    monkeypatch.setattr(recovery, "time", _clock())
    monkeypatch.setattr(pitr, "time", _clock())

    plan = recovery.plan_recovery(tmp_path, "2026-12-08T10:30:00Z", stack=stack)
    result = recovery.restore_to_time(tmp_path, plan, restart=True, stack=stack)

    # Safety copy of previous volume was created and kept.
    assert len(result.kept_volumes) == 1
    kept = result.kept_volumes[0]
    assert kept.startswith("shop_pgdata-before-pitr-") and kept in stack.existing_volumes

    # Order: stop running -> copy old volume -> rm containers & old volume -> create volume
    # -> unpack & write recovery settings -> up([postgres], wait=False) -> up([api], wait=True).
    stop_idx = stack.events.index(("stop", ["postgres", "api"]))
    copy_idx = stack.events.index(("volume_create", kept))
    rm_idx = stack.events.index(("volume_rm", "shop_pgdata"))
    up_pg_idx = stack.events.index(("up", ["postgres"], False))
    up_api_idx = stack.events.index(("up", ["api"], True))
    assert stop_idx < copy_idx < rm_idx < up_pg_idx < up_api_idx
    assert ("rm_containers", ["cid-pg"]) in stack.events

    # Helper received base tarball first, then recovery_settings with target time and promote.
    assert len(stack.helper_calls) == 2
    assert (
        stack.helper_calls[0]["stdin"] == (plan.set_dir / "pitr/postgres.base.tar.gz").read_bytes()
    )
    settings_text = stack.helper_calls[1]["stdin"].decode()
    assert "recovery_target_time = '2026-12-08T10:30:00+00:00'" in settings_text
    assert "recovery_target_action = 'promote'" in settings_text

    # Recovery keys were reset and config reloaded after promotion.
    assert any(
        all(f"ALTER SYSTEM RESET {k};" in s for k in pitr._RECOVERY_KEYS)
        for s in stack.psql_statements
    )
    assert any("pg_reload_conf()" in s for s in stack.psql_statements)

    assert result.restarted == ("postgres", "api")
    assert result.evidence == {
        "timeline": 2,
        "last_transaction": "2026-12-08 10:29:59.123+00",
        "databases": ["dagster", "nessie", "postgres"],
    }


@pytest.mark.parametrize("running", [[], ["postgres", "api"]])
def test_restore_to_time_without_restart_leaves_stack_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running: list[str]
) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    stack = FakePitrStack(tmp_path, running=running)
    monkeypatch.setattr(recovery, "time", _clock())

    plan = recovery.plan_recovery(tmp_path, "2026-12-08T10:30:00Z", stack=stack)
    result = recovery.restore_to_time(tmp_path, plan, restart=False, stack=stack)

    assert result.restarted == ()
    assert stack.running == []
    assert any("pg_switch_wal()" in s for s in stack.psql_statements) is ("postgres" in running)


def test_restore_to_time_stops_and_names_kept_volume_when_wal_ends_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    stack = FakePitrStack(tmp_path, running=["postgres", "api"])
    stack.logs_sequence = ["FATAL:  recovery ended before configured recovery target was reached\n"]
    monkeypatch.setattr(recovery, "time", _clock())
    monkeypatch.setattr(pitr, "time", _clock())

    plan = recovery.plan_recovery(tmp_path, "2026-12-08T10:30:00Z", stack=stack)
    with pytest.raises(PitrError) as exc:
        recovery.restore_to_time(tmp_path, plan, restart=True, stack=stack)

    msg = str(exc.value)
    assert "WAL archive ends before the requested time" in msg
    assert "shop_pgdata-before-pitr-" in msg
    assert stack.running == []
    # Neither other services were started nor recovery keys reset.
    assert ("up", ["api"], True) not in stack.events
    assert not any("ALTER SYSTEM RESET" in s for s in stack.psql_statements)


def test_restore_to_time_stops_and_names_kept_volume_on_promotion_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_pitr_backup_set(
        tmp_path, "20261208T100000Z-bbbbbb", finished_at="2026-12-08T10:00:00+00:00"
    )
    stack = FakePitrStack(tmp_path, running=[])
    stack.recovery_responses = ["t"]
    ticks = iter([0.0, 100.0, 901.0])
    monkeypatch.setattr(recovery, "time", _clock(lambda: next(ticks)))

    plan = recovery.plan_recovery(tmp_path, "2026-12-08T10:30:00Z", stack=stack)
    with pytest.raises(PitrError) as exc:
        recovery.restore_to_time(tmp_path, plan, restart=True, stack=stack)

    assert "did not finish recovery" in str(exc.value)
    assert "shop_pgdata-before-pitr-" in str(exc.value)
    assert stack.running == []
