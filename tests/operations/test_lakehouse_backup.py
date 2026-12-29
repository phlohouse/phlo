"""Unit tests for whole-lakehouse backup and restore (phlo.backup).

A fake stack stands in for Docker; the live round trip is covered by
scripts/recovery_drill.py in integration CI and by the release golden path.
"""

from __future__ import annotations

import json
import tarfile
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.backup import (
    BackupError,
    create_backup,
    engine,
    list_backups,
    postgres,
    project_files,
    replace_postgres_data,
    resolve_backup,
    restore_backup,
    verify_backup,
    volumes,
)
from phlo.backup.stack import Mount, ServiceSpec, StackError, StackModel, parse_model


class FakeStack:
    """Records lifecycle calls; data parts are monkeypatched per test."""

    def __init__(self, project_dir: Path, *, running: list[str], model: StackModel) -> None:
        self.project_dir = project_dir.resolve()
        self.phlo_dir = self.project_dir / ".phlo"
        self.project_name = "demo"
        self.backend = None
        self._running = list(running)
        self._model = model
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.reloads = 0

    def model(self) -> StackModel:
        return self._model

    def reload(self) -> None:
        self.reloads += 1

    def running_services(self) -> list[str]:
        return sorted(self._running)

    def stop(self, services) -> None:
        names = tuple(services)
        self.calls.append(("stop", names))
        self._running = [name for name in self._running if name not in names]

    def start(self, services) -> None:
        names = tuple(services)
        self.calls.append(("start", names))
        self._running = sorted({*self._running, *names})

    #: Down once started again. Before that, everything that runs answers.
    unready: tuple[str, ...] = ()

    def wait_healthy(self, services, timeout: float) -> list[str]:
        self.calls.append(("wait", tuple(services)))
        return [name for name in services if timeout and name in self.unready]

    def up(self, services, *, wait: bool = True) -> None:
        names = tuple(services)
        self.calls.append(("up", names))
        self._running = sorted({*self._running, *names})

    # Engine plumbing used when PostgreSQL's data volume is replaced.
    engine = "docker"
    engine_volumes: set[str] = set()

    def compose_cmd(self, *args: str, all_profiles: bool = False) -> list[str]:
        return ["compose", *args]

    def volume_exists(self, name: str) -> bool:
        return name in self.engine_volumes

    def helper_run_args(self) -> list[str]:
        return [self.engine, "run", "--rm", "--log-driver", "none"]

    def run(self, cmd, *, stdin=None, stdout=None, timeout=None) -> bytes:
        cmd = tuple(cmd)
        self.calls.append(("run", cmd))
        if cmd[1:3] == ("ps", "-aq"):
            return b"c0ffee\n" if cmd[-1].removeprefix("volume=") in self.engine_volumes else b""
        if cmd[1] == "rm":
            self._running = [name for name in self._running if name != "postgres"]
        elif cmd[1:3] == ("volume", "create"):
            self.engine_volumes = {*self.engine_volumes, cmd[3]}
        elif cmd[1:3] == ("volume", "rm"):
            self.engine_volumes = self.engine_volumes - {cmd[3]}
        return b""


def _model(tmp_path: Path) -> StackModel:
    project = tmp_path.resolve()
    return StackModel(
        services={
            "postgres": ServiceSpec(
                name="postgres",
                image="postgres:18",
                mounts=(Mount("volume", "postgres-data", "/var/lib/postgresql", False),),
                environment={"POSTGRES_USER": "phlo"},
            ),
            "minio": ServiceSpec(
                name="minio",
                image="minio",
                mounts=(Mount("volume", "minio-data", "/data", False),),
            ),
            "phlo-api": ServiceSpec(
                name="phlo-api",
                image="api",
                mounts=(
                    Mount("bind", str(project), "/app", True),
                    Mount("bind", str(project / ".phlo" / "state"), "/app/.phlo/state", False),
                    Mount("bind", str(project / ".phlo" / "logs"), "/app/.phlo/logs", False),
                    Mount("bind", str(project / "notebooks"), "/notebooks", False),
                    Mount("bind", str(project / ".phlo" / "dagster"), "/opt/dagster", False),
                    Mount("bind", "/elsewhere/data", "/data", False),
                ),
            ),
            "dagster": ServiceSpec(
                name="dagster",
                image="dagster",
                mounts=(Mount("bind", str(project), "/app", False),),
            ),
        },
        volumes={"postgres-data": "demo_postgres-data", "minio-data": "demo_minio-data"},
    )


def _project(tmp_path: Path) -> Path:
    phlo = tmp_path / ".phlo"
    (phlo / "secrets").mkdir(parents=True)
    (phlo / "secrets" / ".env").write_text("POSTGRES_PASSWORD=one\n", encoding="utf-8")
    (phlo / "overrides").mkdir()
    (phlo / "overrides" / ".env").write_text("POSTGRES_PORT=10000\n", encoding="utf-8")
    (phlo / "state").mkdir()
    (phlo / "state" / "settings.json").write_text('{"theme": "dark"}', encoding="utf-8")
    (phlo / "logs").mkdir()
    (phlo / "dagster").mkdir()
    (phlo / "dagster" / "dagster.yaml").write_text("x: 1\n", encoding="utf-8")
    (phlo / "upgrade-baseline.json").write_text(
        json.dumps({"files": {".phlo/dagster/dagster.yaml": "digest"}}), encoding="utf-8"
    )
    (tmp_path / "notebooks").mkdir()
    (tmp_path / "notebooks" / "a.ipynb").write_text("{}", encoding="utf-8")
    (phlo / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def fake_parts(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace the Docker-backed parts with file writers that record their calls."""
    record: dict[str, Any] = {"restored": []}

    def pg_dump(stack, destination: Path, progress):
        destination.mkdir(parents=True)
        (destination / "globals.sql").write_text("CREATE ROLE phlo;\n", encoding="utf-8")
        (destination / "phlo.dump").write_bytes(b"dump")
        return {
            "globals": "globals.sql",
            "databases": {"phlo": {"file": "phlo.dump", "rows": {"public.t": 3}}},
        }

    def vol_backup(stack, destination: Path, progress, **_kwargs):
        destination.mkdir(parents=True)
        (destination / "minio-data.tar.gz").write_bytes(b"tar")
        return {
            "helper_image": "postgres:18",
            "volumes": {
                "minio-data": {
                    "name": "demo_minio-data",
                    "present": True,
                    "file": "minio-data.tar.gz",
                    "tree_sha256": "abc",
                    "files": 1,
                }
            },
        }

    def pg_restore(stack, source, evidence, progress):
        record["restored"].append("postgres")
        return {"databases": record.get("pg_rows", {"phlo": {"public.t": 3}})}

    def vol_restore(stack, source, evidence, progress):
        record["restored"].append("volumes")
        return {"volumes": {"minio-data": {"tree_sha256": "abc", "files": 1, "present": True}}}

    monkeypatch.setattr(postgres, "dump", pg_dump)
    monkeypatch.setattr(volumes, "backup", vol_backup)
    monkeypatch.setattr(postgres, "restore", pg_restore)
    monkeypatch.setattr(volumes, "restore", vol_restore)
    return record


def _backup(tmp_path: Path, running: list[str]) -> tuple[FakeStack, Any]:
    project = _project(tmp_path)
    stack = FakeStack(project, running=running, model=_model(project))
    result = create_backup(project, reason="test", stack=stack)
    return stack, result


# --- create -----------------------------------------------------------------


def test_create_quiesces_writers_then_starts_exactly_them_again(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["dagster", "minio", "postgres"])

    assert [c for c in stack.calls if c[0] != "run"] == [
        ("wait", ("dagster", "minio")),
        ("stop", ("dagster", "minio")),
        ("start", ("dagster", "minio")),
        ("wait", ("dagster", "minio")),
    ]
    assert result.path == tmp_path.resolve() / ".phlo" / "backups" / result.backup_id
    manifest = json.loads((result.path / "manifest.json").read_text())
    assert manifest["reason"] == "test"
    assert manifest["running_services"] == ["dagster", "minio", "postgres"]
    assert manifest["images"]["postgres"] == "postgres:18"
    assert "phlo" in manifest["phlo_versions"]
    assert verify_backup(result.path).ok


def test_create_keeps_the_backup_and_names_services_that_stay_unready(tmp_path, fake_parts) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=["dagster", "minio", "postgres"], model=_model(project))
    stack.unready = ("dagster",)
    messages: list[str] = []

    result = create_backup(project, stack=stack, progress=messages.append)

    assert verify_backup(result.path).ok
    (warning,) = result.warnings
    assert "dagster did not become ready" in warning
    assert warning in messages


def test_create_holds_the_lock_until_the_services_are_ready(tmp_path, fake_parts) -> None:
    project = _project(tmp_path)
    other = FakeStack(project, running=["postgres"], model=_model(project))

    class WaitingStack(FakeStack):
        def wait_healthy(self, services, timeout: float) -> list[str]:
            with pytest.raises(engine.BackupBusy):
                create_backup(project, stack=other)
            return super().wait_healthy(services, timeout)

    stack = WaitingStack(project, running=["minio", "postgres"], model=_model(project))
    create_backup(project, stack=stack)

    assert stack.calls[-1] == ("wait", ("minio",))


def test_create_starts_a_stopped_postgres_only_for_the_dump(tmp_path, fake_parts) -> None:
    stack, _result = _backup(tmp_path, [])

    assert [c for c in stack.calls if c[0] != "run"] == [
        ("up", ("postgres",)),
        ("stop", ("postgres",)),
    ]


def test_create_restarts_writers_and_leaves_no_set_when_a_part_fails(
    tmp_path, fake_parts, monkeypatch
) -> None:
    def broken(*_args, **_kwargs):
        raise StackError("tar failed")

    monkeypatch.setattr(volumes, "backup", broken)
    project = _project(tmp_path)
    stack = FakeStack(project, running=["minio", "postgres"], model=_model(project))

    with pytest.raises(StackError, match="tar failed"):
        create_backup(project, stack=stack)

    assert stack.calls[-1] == ("start", ("minio",))
    assert list((project / ".phlo" / "backups").iterdir()) == []


def test_backups_are_owner_only(tmp_path, fake_parts) -> None:
    _stack, result = _backup(tmp_path, ["postgres"])

    assert result.path.stat().st_mode & 0o777 == 0o700
    for path in result.path.rglob("*"):
        assert path.stat().st_mode & 0o077 == 0, path


def test_create_refuses_a_project_without_postgres(tmp_path, fake_parts) -> None:
    project = _project(tmp_path)
    model = _model(project)
    model.services.pop("postgres")
    stack = FakeStack(project, running=[], model=model)

    with pytest.raises(BackupError, match="no postgres service"):
        create_backup(project, stack=stack)


# --- project files ------------------------------------------------------------


def test_state_paths_include_directories_a_service_declares_by_label(tmp_path) -> None:
    project = _project(tmp_path)
    model = _model(project)
    dagster = model.services["dagster"]
    model.services["dagster"] = replace(
        dagster,
        labels={"phlo.backup.state": ".phlo/transform, /etc/escape,../out,.phlo/logs/x"},
    )
    stack = FakeStack(project, running=[], model=model)

    paths = [path.as_posix() for path in project_files.state_paths(stack)]

    assert ".phlo/transform" in paths
    assert not [path for path in paths if "escape" in path or path == "out" or "logs" in path]


def test_state_paths_cover_secrets_env_layers_and_writable_project_binds(tmp_path) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=[], model=_model(project))

    paths = [path.as_posix() for path in project_files.state_paths(stack)]

    assert paths == [
        ".phlo/.env",
        ".phlo/.env.local",
        ".phlo/changes",
        ".phlo/compose.local.yaml",
        ".phlo/overrides/.env",
        ".phlo/overrides/compose.yaml",
        ".phlo/secrets",
        ".phlo/secrets.sops.env",
        ".phlo/state",
        "access",
        "notebooks",
        "phlo.yaml",
    ]


def test_state_paths_leave_the_domains_a_service_writes_in_to_git(tmp_path) -> None:
    """A restore must not put an older model over what somebody wrote since the backup."""
    project = _project(tmp_path)
    model = _model(project)
    api = model.services["dagster"]
    mounts = [
        replace(api.mounts[0], type="bind", source=str(project / folder), read_only=False)
        for folder in ("domains", "domains/shop/reports", "domains-notes")
    ]
    model.services["dagster"] = replace(api, mounts=mounts)

    paths = project_files.state_paths(FakeStack(project, running=[], model=model))

    assert Path("domains-notes") in paths
    assert not [path for path in paths if path.parts[0] == "domains"]


def test_project_files_restore_replaces_exactly(tmp_path) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=[], model=_model(project))
    evidence = project_files.backup(project, project_files.state_paths(stack), tmp_path / "out")

    (project / ".phlo" / "secrets" / ".env").write_text("POSTGRES_PASSWORD=two\n")
    (project / ".phlo" / "secrets" / "extra").write_text("stale")
    (project / "notebooks" / "a.ipynb").unlink()
    (project / ".phlo" / ".env.local").write_text("LEGACY=1\n")

    project_files.restore(project, tmp_path / "out", evidence)

    assert (project / ".phlo" / "secrets" / ".env").read_text() == "POSTGRES_PASSWORD=one\n"
    assert not (project / ".phlo" / "secrets" / "extra").exists()
    assert (project / "notebooks" / "a.ipynb").is_file()
    assert not (project / ".phlo" / ".env.local").exists()
    assert project_files.reconcile(project, evidence) == []


def test_project_files_leave_tool_caches_out_and_in_place(tmp_path, monkeypatch) -> None:
    """Verify a cache a container left (0.18's root-owned uv cache) never blocks restore."""
    project = _project(tmp_path)
    state = project / ".phlo" / "state"
    (state / ".cache" / "uv").mkdir(parents=True)
    (state / ".cache" / "uv" / "wheel").write_text("cached")
    (state / "runs" / ".cache").mkdir(parents=True)
    (state / "runs" / ".cache" / "x").write_text("cached")
    (state / ".local" / "share" / "uv").mkdir(parents=True)
    (state / ".local" / "share" / "uv" / "credentials").write_text("tool state")
    (state / "runs" / "kept").write_text("state")
    stack = FakeStack(project, running=[], model=_model(project))
    evidence = project_files.backup(project, project_files.state_paths(stack), tmp_path / "out")
    with tarfile.open(tmp_path / "out" / project_files.ARCHIVE_NAME) as tar:
        assert not [name for name in tar.getnames() if ".cache" in name or ".local" in name]

    (state / "runs" / "kept").write_text("changed")
    (state / "runs" / "stale").write_text("stale")
    removed = []
    real_rmtree = project_files.shutil.rmtree

    def rmtree(path, *args, **kwargs):
        removed.append(Path(path).name)
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(project_files.shutil, "rmtree", rmtree)
    project_files.restore(project, tmp_path / "out", evidence)

    assert ".cache" not in removed
    assert ".local" not in removed
    assert (state / ".local" / "share" / "uv" / "credentials").read_text() == "tool state"
    assert (state / ".cache" / "uv" / "wheel").read_text() == "cached"
    assert (state / "runs" / ".cache" / "x").read_text() == "cached"
    assert (state / "runs" / "kept").read_text() == "state"
    assert not (state / "runs" / "stale").exists()
    assert project_files.reconcile(project, evidence) == []


def test_project_files_restore_removes_a_directory_that_was_absent(tmp_path) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=[], model=_model(project))
    evidence = project_files.backup(project, project_files.state_paths(stack), tmp_path / "out")
    (project / ".phlo" / "compose.local.yaml").mkdir()
    (project / ".phlo" / "compose.local.yaml" / "stray").write_text("x")

    project_files.restore(project, tmp_path / "out", evidence)

    assert not (project / ".phlo" / "compose.local.yaml").exists()


def test_project_files_refuse_symlinked_paths(tmp_path) -> None:
    project = _project(tmp_path)
    (project / "notebooks").rename(project / "real-notebooks")
    (project / "notebooks").symlink_to(project / "real-notebooks")
    stack = FakeStack(project, running=[], model=_model(project))

    with pytest.raises(RuntimeError, match="symlinked"):
        project_files.backup(project, project_files.state_paths(stack), tmp_path / "out")


# --- verify -----------------------------------------------------------------


def test_verify_rejects_damaged_missing_and_extra_files(tmp_path, fake_parts) -> None:
    _stack, result = _backup(tmp_path, ["postgres"])
    (result.path / "postgres" / "phlo.dump").write_bytes(b"DUMP")
    (result.path / "volumes" / "minio-data.tar.gz").unlink()
    (result.path / "volumes" / "stray").write_bytes(b"x")

    verdict = verify_backup(result.path)

    assert not verdict.ok
    assert "postgres/phlo.dump is damaged (size or digest differs)" in verdict.problems
    assert "volumes/minio-data.tar.gz is missing" in verdict.problems
    assert "volumes/stray is not listed in the manifest" in verdict.problems


def test_verify_rejects_unknown_format_and_renamed_sets(tmp_path, fake_parts) -> None:
    _stack, result = _backup(tmp_path, ["postgres"])
    manifest_path = result.path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["format_version"] = 99
    manifest_path.write_text(json.dumps(manifest))
    renamed = result.path.parent / "20990101T000000Z-000000"
    result.path.rename(renamed)

    problems = verify_backup(renamed).problems

    assert any("unsupported backup format" in problem for problem in problems)
    assert any("does not match the manifest's backup id" in problem for problem in problems)
    assert verify_backup(tmp_path / "nowhere").problems == ("manifest.json is missing or corrupt",)


def test_list_and_resolve_backups(tmp_path, fake_parts) -> None:
    _stack, result = _backup(tmp_path, ["postgres"])

    rows = list_backups(tmp_path)

    assert [row["backup_id"] for row in rows] == [result.backup_id]
    assert rows[0]["reason"] == "test"
    assert rows[0]["size_bytes"] > 0
    assert resolve_backup(tmp_path, result.backup_id) == result.path
    assert resolve_backup(tmp_path, str(result.path)) == result.path
    with pytest.raises(BackupError, match="no backup found"):
        resolve_backup(tmp_path, "20990101T000000Z-abcdef")


# --- restore ----------------------------------------------------------------


def test_restore_requires_the_backup_id_as_confirmation(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["postgres"])
    stack.calls.clear()

    with pytest.raises(BackupError, match="confirm with the backup id"):
        restore_backup(tmp_path, result.backup_id, confirm="yes", stack=stack)

    assert stack.calls == []
    assert fake_parts["restored"] == []


def test_restore_refuses_an_unverified_backup_before_touching_anything(
    tmp_path, fake_parts
) -> None:
    stack, result = _backup(tmp_path, ["postgres"])
    stack.calls.clear()
    (result.path / "postgres" / "phlo.dump").write_bytes(b"tampered")

    with pytest.raises(BackupError, match="failed verification"):
        restore_backup(
            tmp_path,
            result.backup_id,
            confirm=result.backup_id,
            stack=stack,
        )

    assert stack.calls == []


def test_restore_stops_everything_restores_and_recreates_what_ran(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["dagster", "minio", "postgres"])
    (tmp_path / ".phlo" / "secrets" / ".env").write_text("POSTGRES_PASSWORD=changed\n")
    stack.calls.clear()

    restored = restore_backup(
        tmp_path,
        result.backup_id,
        confirm=result.backup_id,
        stack=stack,
    )

    assert stack.calls == [
        ("wait", ("dagster", "minio", "postgres")),
        ("stop", ("dagster", "minio", "postgres")),
        ("up", ("postgres",)),
        ("up", ("dagster", "minio", "postgres")),
        ("wait", ("dagster", "minio", "postgres")),
    ]
    assert stack.reloads == 1
    assert fake_parts["restored"] == ["volumes", "postgres"]
    assert restored.restarted == ("dagster", "minio", "postgres")
    assert (tmp_path / ".phlo" / "secrets" / ".env").read_text() == "POSTGRES_PASSWORD=one\n"


def test_restore_without_restart_leaves_the_stack_stopped(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["minio", "postgres"])
    stack.calls.clear()

    restored = restore_backup(
        tmp_path,
        result.backup_id,
        confirm=result.backup_id,
        restart=False,
        stack=stack,
    )

    assert restored.restarted == ()
    assert stack.calls[-1] == ("stop", ("postgres",))
    assert stack.running_services() == []


def test_restore_fails_closed_when_reconciliation_disagrees(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["minio", "postgres"])
    fake_parts["pg_rows"] = {"phlo": {"public.t": 2}}

    with pytest.raises(BackupError, match="row counts differ"):
        restore_backup(
            tmp_path,
            result.backup_id,
            confirm=result.backup_id,
            stack=stack,
        )

    assert stack.running_services() == []


def test_restore_failure_partway_says_how_to_recover(tmp_path, fake_parts, monkeypatch) -> None:
    stack, result = _backup(tmp_path, ["postgres"])

    def broken(*_args, **_kwargs):
        raise StackError("pg_restore failed")

    monkeypatch.setattr(postgres, "restore", broken)

    with pytest.raises(BackupError, match="run the same restore again"):
        restore_backup(
            tmp_path,
            result.backup_id,
            confirm=result.backup_id,
            stack=stack,
        )


def test_backup_and_restore_hold_a_project_lock(tmp_path, fake_parts) -> None:
    project = _project(tmp_path)
    with (
        engine.project_lock(project),
        pytest.raises(BackupError, match="another backup or restore"),
        engine.project_lock(project),
    ):
        pass


# --- postgres ---------------------------------------------------------------


def test_globals_replay_is_repeatable_and_skips_the_bootstrap_role() -> None:
    sql = (
        "CREATE ROLE phlo;\n"
        "ALTER ROLE phlo WITH SUPERUSER PASSWORD 'SCRAM-SHA-256$x';\n"
        'CREATE ROLE "odd""name";\n'
        "CREATE ROLE postgrest_anon;\n"
        "GRANT postgrest_anon TO phlo;\n"
    )

    replay = postgres._idempotent_globals(sql, "phlo")

    assert "CREATE ROLE phlo;" not in replay
    assert "ALTER ROLE phlo WITH SUPERUSER PASSWORD 'SCRAM-SHA-256$x';" in replay
    assert (
        'DO $phlo$ BEGIN CREATE ROLE "odd""name"; '
        "EXCEPTION WHEN duplicate_object THEN NULL; END $phlo$;" in replay
    )
    assert "CREATE ROLE postgrest_anon; EXCEPTION WHEN duplicate_object" in replay
    assert "GRANT postgrest_anon TO phlo;" in replay


def test_postgres_reconcile_names_missing_extra_and_changed_databases() -> None:
    evidence = {
        "databases": {
            "phlo": {"file": "phlo.dump", "rows": {"public.t": 3}},
            "dagster": {"file": "dagster.dump", "rows": {}},
        }
    }
    restored = {"databases": {"phlo": {"public.t": 4}, "stray": {}}}

    assert postgres.reconcile(evidence, restored) == [
        "database dagster was not restored",
        "database phlo row counts differ from the backup",
        "database stray exists but is not in the backup",
    ]


class RecordingExecStack:
    """Answers psql queries and records every command run in the postgres container."""

    def __init__(self, model: StackModel) -> None:
        self._model = model
        self.commands: list[tuple[str, ...]] = []

    def model(self) -> StackModel:
        return self._model

    def exec(self, service, command, *, stdin=None, stdout=None, timeout=None):
        self.commands.append(tuple(command))
        sql = stdin.decode() if isinstance(stdin, bytes) else ""
        if "FROM pg_database" in sql:
            return b"phlo\npostgres\nstale\n"
        if "pg_tables" in sql:
            return b"public.t\t3\n"
        if "server_version" in sql:
            return b"18.4\n"
        if stdout is not None:
            stdout.write(b"bytes")
        return b""

    @contextmanager
    def session(self, service, command):
        self.commands.append(("open", command[-1]))
        yield SimpleNamespace(
            send=lambda _text: None,
            read_until=lambda _marker: [f"snapshot-of-{command[-1]}", "public.t\t3"],
        )
        self.commands.append(("close", command[-1]))


def test_postgres_dump_covers_every_database_and_roles(tmp_path) -> None:
    stack = RecordingExecStack(_model(tmp_path))

    evidence = postgres.dump(stack, tmp_path / "pg", lambda _m: None)

    assert sorted(evidence["databases"]) == ["phlo", "postgres", "stale"]
    assert evidence["databases"]["phlo"]["rows"] == {"public.t": 3}
    assert ("pg_dumpall", "-U", "phlo", "--globals-only", "--no-tablespaces") in stack.commands
    # The dump sees the moment that was counted, whatever is written meanwhile.
    dumped = stack.commands.index(("open", "stale")) + 1
    assert stack.commands[dumped : dumped + 2] == [
        ("pg_dump", "-U", "phlo", "-Fc", "--create")
        + ("--snapshot=snapshot-of-stale", "-d", "stale"),
        ("close", "stale"),
    ]
    assert (tmp_path / "pg" / "stale.dump").read_bytes() == b"bytes"


def test_postgres_restore_drops_every_database_then_recreates_the_backed_up_ones(
    tmp_path,
) -> None:
    stack = RecordingExecStack(_model(tmp_path))
    source = tmp_path / "pg"
    source.mkdir()
    (source / "globals.sql").write_text("CREATE ROLE phlo;\n")
    (source / "phlo.dump").write_bytes(b"dump")
    evidence = {"databases": {"phlo": {"file": "phlo.dump", "rows": {"public.t": 3}}}}
    drops: list[str] = []
    original = stack.exec

    def exec_recording_drops(service, command, *, stdin=None, stdout=None, timeout=None):
        if isinstance(stdin, bytes) and stdin.startswith(b"DROP DATABASE"):
            drops.append(stdin.decode())
        return original(service, command, stdin=stdin, stdout=stdout, timeout=timeout)

    stack.exec = exec_recording_drops

    restored = postgres.restore(stack, source, evidence, lambda _m: None)

    assert drops == [
        'DROP DATABASE IF EXISTS "phlo" WITH (FORCE);',
        'DROP DATABASE IF EXISTS "postgres" WITH (FORCE);',
        'DROP DATABASE IF EXISTS "stale" WITH (FORCE);',
    ]
    assert (
        "pg_restore",
        "-U",
        "phlo",
        "--create",
        "--exit-on-error",
        "-d",
        "template1",
    ) in stack.commands
    assert restored == {"databases": {"phlo": {"public.t": 3}}}


# --- volumes and compose model ------------------------------------------------


def test_volumes_to_copy_skips_postgres_and_unused_volumes(tmp_path) -> None:
    model = _model(tmp_path)
    model.volumes["orphan"] = "demo_orphan"
    stack = FakeStack(tmp_path, running=[], model=model)

    assert volumes.volumes_to_copy(stack) == {"minio-data": "demo_minio-data"}


def test_volumes_that_can_be_downloaded_again_are_not_copied(tmp_path) -> None:
    model = _model(tmp_path)
    model.services["models"] = ServiceSpec(
        name="models",
        image="models",
        mounts=(Mount("volume", "models-data", "/models", False),),
        labels={"phlo.backup.volumes": "false"},
    )
    model.volumes["models-data"] = "demo_models-data"
    stack = FakeStack(tmp_path, running=[], model=model)

    assert volumes.volumes_to_copy(stack) == {"minio-data": "demo_minio-data"}


def test_volume_reconcile_compares_in_volume_digests() -> None:
    evidence = {
        "volumes": {
            "minio-data": {"present": True, "tree_sha256": "abc"},
            "grafana": {"present": True, "tree_sha256": "def"},
            "absent": {"present": False},
        }
    }
    restored = {"volumes": {"minio-data": {"tree_sha256": "abc"}, "grafana": {"tree_sha256": "x"}}}

    assert volumes.reconcile(evidence, restored) == [
        "volume grafana content differs from the backup"
    ]


def test_parse_model_reads_compose_config_json() -> None:
    model = parse_model(
        {
            "services": {
                "postgres": {
                    "image": "postgres:18",
                    "environment": {"POSTGRES_USER": "phlo", "EMPTY": None},
                    "volumes": [
                        {"type": "volume", "source": "postgres-data", "target": "/var/lib"},
                        {"type": "bind", "source": "/p/x", "target": "/x", "read_only": True},
                    ],
                }
            },
            "volumes": {"postgres-data": {"name": "demo_postgres-data"}},
        }
    )

    service = model.services["postgres"]
    assert service.environment == {"POSTGRES_USER": "phlo", "EMPTY": ""}
    assert service.mounts[1] == Mount("bind", "/p/x", "/x", True)
    assert model.volumes == {"postgres-data": "demo_postgres-data"}


def test_running_services_reads_both_compose_label_schemes(tmp_path) -> None:
    from phlo.backup.stack import ComposeStack
    from phlo.infrastructure.container_backend import ContainerInfo

    project = _project(tmp_path)

    class Backend:
        name = "podman"

        def list_project_containers(self, project_name: str) -> list[ContainerInfo]:
            assert project_name == ComposeStack(project, backend=self).project_name
            return [
                ContainerInfo("postgres", "a", "running", {}, ""),
                ContainerInfo("minio", "b", "Running", {}, ""),
                ContainerInfo("dagster", "c", "exited", {}, ""),
            ]

    assert ComposeStack(project, backend=Backend()).running_services() == ["minio", "postgres"]


def test_running_services_fails_closed_when_the_runtime_is_unavailable(tmp_path) -> None:
    from phlo.backup.stack import ComposeStack

    class Backend:
        name = "docker"

        def list_project_containers(self, project_name: str) -> list[Any]:
            raise OSError("daemon unavailable")

    stack = ComposeStack(_project(tmp_path), backend=Backend())
    with pytest.raises(StackError, match="daemon unavailable"):
        stack.running_services()


# --- PostgreSQL major-version moves -------------------------------------------


def test_replacing_postgres_data_keeps_a_copy_and_reloads_the_backup(
    tmp_path, fake_parts, monkeypatch
) -> None:
    stack, result = _backup(tmp_path, [])
    stack.engine_volumes = {"demo_postgres-data"}
    monkeypatch.setattr(postgres, "server_version", lambda _stack: "19.0")
    stack.calls.clear()

    moved = replace_postgres_data(tmp_path, result.backup_id, stack=stack)

    copy = f"demo_postgres-data-before-{result.backup_id}".lower()
    assert moved["kept_volumes"] == [copy]
    assert moved["to_version"] == "19.0"
    commands = [call[1] for call in stack.calls if call[0] == "run"]
    assert commands[0] == ("docker", "volume", "create", copy)
    assert "demo_postgres-data:/from:ro" in commands[1] and f"{copy}:/to" in commands[1]
    assert commands[2] == ("docker", "ps", "-aq", "--filter", "volume=demo_postgres-data")
    assert commands[3] == ("docker", "rm", "--force", "c0ffee")
    assert commands[4] == ("docker", "volume", "rm", "demo_postgres-data")
    assert stack.calls[-2:] == [("up", ("postgres",)), ("stop", ("postgres",))]
    assert fake_parts["restored"] == ["postgres"]
    assert stack.engine_volumes == {copy}


def test_replacing_postgres_data_refuses_a_running_stack(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, ["postgres"])

    with pytest.raises(BackupError, match="stop the stack"):
        replace_postgres_data(tmp_path, result.backup_id, stack=stack)
    assert fake_parts["restored"] == []


def test_replacing_postgres_data_fails_closed_on_a_row_count_mismatch(
    tmp_path, fake_parts, monkeypatch
) -> None:
    stack, result = _backup(tmp_path, [])
    monkeypatch.setattr(postgres, "server_version", lambda _stack: "19.0")
    fake_parts["pg_rows"] = {"phlo": {"public.t": 2}}

    with pytest.raises(BackupError, match="does not match the backup"):
        replace_postgres_data(tmp_path, result.backup_id, stack=stack)
    assert stack.running_services() == []


def test_a_fresh_postgres_restore_empties_the_data_volume_first(tmp_path, fake_parts) -> None:
    stack, result = _backup(tmp_path, [])
    stack.engine_volumes = {"demo_postgres-data"}
    stack.calls.clear()

    restore_backup(
        tmp_path, result.backup_id, confirm=result.backup_id, stack=stack, fresh_postgres=True
    )

    runs = [call[1] for call in stack.calls if call[0] == "run"]
    assert ("docker", "volume", "rm", "demo_postgres-data") in runs
    assert stack.calls.index(("up", ("postgres",))) > stack.calls.index(
        ("run", ("docker", "volume", "rm", "demo_postgres-data"))
    )


def test_backup_engine_imports_without_posix_only_modules(monkeypatch):
    """`phlo services` imports the backup engine, so it must load on Windows (no fcntl)."""
    import importlib
    import sys

    monkeypatch.setitem(sys.modules, "fcntl", None)
    # The import below replaces the package's ``engine`` attribute: put it back after.
    monkeypatch.setattr("phlo.backup.engine", engine)
    monkeypatch.delitem(sys.modules, "phlo.backup.engine", raising=False)
    module = importlib.import_module("phlo.backup.engine")
    assert callable(module.project_lock)


def test_project_lock_failure_other_than_contention_is_not_reported_as_busy(tmp_path, monkeypatch):
    """Only a held lock means another run; any other lock error surfaces unchanged."""
    from phlo.backup import engine

    def broken(_fd):
        raise PermissionError(13, "lock not permitted")

    monkeypatch.setattr(engine, "_lock", broken)
    with pytest.raises(PermissionError), engine.project_lock(_project(tmp_path)):
        pass


def test_helper_containers_write_no_engine_log(tmp_path: Path, monkeypatch) -> None:
    """A helper streams a whole volume on stdout; a logging driver would store it again."""
    from types import SimpleNamespace

    from phlo.backup.stack import HELPER_LABEL, ComposeStack

    project = _project(tmp_path)
    stack = ComposeStack(project, backend=SimpleNamespace(name="docker"))
    seen: list[list[str]] = []
    monkeypatch.setattr(stack, "run", lambda cmd, **_kwargs: seen.append(list(cmd)) or b"")
    stack.helper("demo_minio-data", "true", image="postgres:18", read_only=True)
    cmd = seen[0]
    assert cmd[cmd.index("--log-driver") + 1] == "none"
    assert f"{HELPER_LABEL}={stack.project_name}" in cmd


def test_create_refuses_before_stopping_when_the_disk_is_too_small(
    tmp_path, fake_parts, monkeypatch
) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=["dagster", "minio", "postgres"], model=_model(project))
    monkeypatch.setattr(volumes, "disk_usage", lambda _stack, _names: 10**18)
    with pytest.raises(BackupError, match="not enough free space"):
        create_backup(project, stack=stack)
    assert [c for c in stack.calls if c[0] != "run"] == []
    assert not any(p.name.endswith(".partial") for p in (project / engine.DEFAULT_DIR).iterdir())

    result = create_backup(project, stack=stack, space_check=False)
    assert result.path.is_dir()


def test_create_measures_every_copied_volume_and_postgres(
    tmp_path, fake_parts, monkeypatch
) -> None:
    project = _project(tmp_path)
    stack = FakeStack(project, running=["postgres"], model=_model(project))
    measured: list[list[str]] = []
    monkeypatch.setattr(volumes, "disk_usage", lambda _s, names: measured.append(names) or 0)
    create_backup(project, stack=stack)
    assert measured == [["demo_minio-data", "demo_postgres-data"]]


def test_volume_disk_usage_sums_du_in_one_helper(tmp_path: Path) -> None:
    project = _project(tmp_path)

    class DuStack(FakeStack):
        def run(self, cmd, **kwargs) -> bytes:
            self.calls.append(("run", tuple(cmd)))
            return b"4\t/v/0\n1024\t/v/1\n"

    stack = DuStack(project, running=[], model=_model(project))
    stack.engine_volumes = {"demo_minio-data", "demo_postgres-data"}
    assert volumes.disk_usage(stack, ["demo_minio-data", "demo_postgres-data", "gone"]) == (
        1028 * 1024
    )
    (only,) = [cmd for kind, cmd in stack.calls if kind == "run"]
    assert "demo_minio-data:/v/0:ro" in only and "demo_postgres-data:/v/1:ro" in only


def test_create_removes_what_an_interrupted_backup_left(tmp_path, fake_parts) -> None:
    project = _project(tmp_path)
    leftover = project / engine.DEFAULT_DIR / ".20261201T000000Z-abcdef.partial"
    (leftover / "volumes").mkdir(parents=True)
    keep = project / engine.DEFAULT_DIR / "notes"
    keep.mkdir()

    class LeftoverStack(FakeStack):
        def run(self, cmd, **kwargs) -> bytes:
            cmd = tuple(cmd)
            if cmd[1:3] == ("ps", "-aq") and cmd[-1].startswith("label="):
                self.calls.append(("run", cmd))
                return b"dead01\ndead02\n"
            return super().run(cmd, **kwargs)

    stack = LeftoverStack(project, running=["postgres"], model=_model(project))
    create_backup(project, stack=stack)
    assert ("run", ("docker", "rm", "--force", "dead01", "dead02")) in stack.calls
    assert not leftover.exists()
    assert keep.is_dir()
