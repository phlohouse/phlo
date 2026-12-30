"""Every container command that a backup, a restore and a recovery run, in order.

The container engine is a small one in memory. It is given what ``subprocess`` would
be given, so the commands are the real ones, with the messages between them.
"""

from __future__ import annotations

import io
import json
import re
import shlex
import subprocess
import tarfile
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.backup import engine, pitr, recovery, stack, volumes
from phlo.backup.errors import BackupError
from phlo.backup.stack import ComposeStack, StackError
from phlo.infrastructure import container_backend
from phlo.infrastructure.container_backend import ContainerInfo, ServiceStatus

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

_PGDATA = "/var/lib/postgresql"
_SCRIPTS = {
    volumes._TREE_DIGEST: "<digest>",
    volumes._ARCHIVE: "<archive>",
    volumes._LIVE_ARCHIVE: "<live archive>",
    volumes._EXTRACT: "<extract>",
}
# A helper sees no network, leaves no log and can be told from the project's own containers.
_HELPER = "--rm --log-driver none --label phlo.backup.helper=shop --network none --user 0:0"
_WAL = "000000010000000000000003"


def packed(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in sorted(files.items()):
            member = tarfile.TarInfo(f"./{name}")
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return out.getvalue()


def unpacked(raw: bytes) -> dict[str, bytes]:
    found = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for member in tar:
            handle = tar.extractfile(member)
            assert handle is not None
            found[member.name.removeprefix("./")] = handle.read()
    return found


class Engine:
    """Volumes, databases and containers in memory, driven by command lines."""

    name = "docker"

    def __init__(self, project: Path) -> None:
        self.project = project
        self.said: list[str] = []
        self.running = {"postgres", "minio", "api", "web"}
        self.unhealthy: set[str] = set()
        self.volumes: dict[str, dict[str, bytes]] = {
            "shop_pgdata": {"PG_VERSION": b"18"},
            "shop_wal": {},
            "shop_lake": {"orders/1.parquet": b"rows"},
            "shop_state": {"api.db": b"state"},
        }
        self.databases: dict[str, dict[str, int]] = {
            "nessie": {"public.refs": 3},
            "phlo": {"public.runs": 12, "public.users": 2},
        }
        self.containers: dict[str, list[str]] = {}
        self.leftovers: list[str] = []
        self.failing: dict[str, str] = {}
        self.pitr = False
        self.recovering = 0
        self.logs = "last completed transaction was at log time 2026-12-08 10:29:59.5+00\n"

    # -- what ComposeStack asks of a backend

    def compose_base_cmd(self, *, phlo_dir: Path, project_name: str, profiles: Any) -> list[str]:
        assert phlo_dir == self.project / ".phlo"
        assert project_name == "shop"
        return ["docker", "compose", *(["--all"] if profiles else [])]

    def list_project_containers(self, project_name: str) -> list[ContainerInfo]:
        assert project_name == "shop"
        stopped = {"postgres", "minio", "api", "web"} - self.running
        return [
            *(ContainerInfo(name, name, "running", {}, "") for name in sorted(self.running)),
            *(ContainerInfo(name, name, "exited", {}, "") for name in sorted(stopped)),
        ]

    def project_service_statuses(self, project_name: str, *, deadline: float) -> list[Any]:
        return [
            ServiceStatus(
                service=name,
                state="running",
                health="unhealthy" if name in self.unhealthy else "healthy",
                exit_code=None,
            )
            for name in sorted(self.running)
        ]

    def config(self) -> dict[str, Any]:
        def volume(source: str, target: str) -> dict[str, Any]:
            return {"type": "volume", "source": source, "target": target}

        labels = (
            {"phlo.backup.pitr": "postgres-wal", "phlo.backup.pitr.archive": "/wal"}
            if self.pitr
            else {}
        )
        return {
            "services": {
                "postgres": {
                    "image": "postgres:18.1",
                    "environment": {"POSTGRES_USER": "owner"},
                    "volumes": [volume("wal", "/wal"), volume("pgdata", _PGDATA)],
                    "labels": labels,
                },
                "minio": {
                    "image": "minio:1",
                    "volumes": [volume("lake", "/data")],
                    "labels": {"phlo.backup.online": "true"},
                },
                "api": {
                    "image": "api:1",
                    "volumes": [
                        volume("state", "/state"),
                        {
                            "type": "bind",
                            "source": str(self.project / ".phlo/api"),
                            "target": "/api",
                        },
                    ],
                },
                "web": {"image": "web:1", "depends_on": {"api": {}}},
            },
            "volumes": {
                key: {"name": f"shop_{key}"} for key in ("pgdata", "wal", "lake", "state", "unused")
            },
        }

    # -- commands

    def run(self, cmd: Sequence[str], **options: Any) -> SimpleNamespace:
        assert options["cwd"] == self.project
        stdin = options["stdin"].read() if options["stdin"] else options["input"]
        limit = options["timeout"]
        shown = shlex.join(_SCRIPTS.get(part, part).replace("\t", "TAB") for part in cmd)
        if stdin is not None and "psql" in cmd:
            shown += f" <<< {' '.join(stdin.decode().split())}"
        elif stdin is not None:
            shown += " < stream"
        self.said.append(f"$ {shown}" + ("" if limit == 600 else f"  # {limit} s"))
        for part, why in self.failing.items():
            if part in shown:
                return SimpleNamespace(returncode=1, stdout=b"", stderr=why.encode())
        out = self.answer(list(cmd), stdin)
        if out is None:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"no such volume")
        if options["stdout"] is not subprocess.PIPE:
            options["stdout"].write(out)
            out = b""
        return SimpleNamespace(returncode=0, stdout=out, stderr=b"")

    def answer(self, cmd: list[str], stdin: bytes | None) -> bytes | None:
        match cmd:
            case ["docker", "compose", *rest]:
                return self.compose([part for part in rest if part != "--all"], stdin or b"")
            case ["docker", "volume", "inspect", name]:
                return b"[]" if name in self.volumes else None
            case ["docker", "volume", "create", *_, name]:
                self.volumes[name] = {}
            case ["docker", "volume", "rm", name]:
                assert not self.containers.get(name), "a container still uses it"
                del self.volumes[name]
            case ["docker", "ps", "-aq", "--filter", what]:
                kind, _, name = what.partition("=")
                found = self.containers.get(name, []) if kind == "volume" else self.leftovers
                return "\n".join(found).encode()
            case ["docker", "rm", "--force", *names]:
                self.containers = {
                    volume: [user for user in users if user not in names]
                    for volume, users in self.containers.items()
                }
                self.leftovers = [name for name in self.leftovers if name not in names]
            case ["docker", "run", *_]:
                return self.helper(cmd, stdin)
            case _:
                raise AssertionError(cmd)
        return b""

    def helper(self, cmd: list[str], stdin: bytes | None) -> bytes:
        script = cmd[-1]
        mounts = [cmd[at + 1] for at, part in enumerate(cmd) if part == "-v"]
        name = mounts[0].split(":")[0]
        if script.startswith("du "):
            return "".join(f"2048\t/v/{index}\n" for index in range(len(mounts))).encode()
        if script == volumes._TREE_DIGEST:
            return (
                f"digest-of-{sorted(self.volumes[name].items())!r}".replace(" ", "").encode()
                + f"\n{len(self.volumes[name])}\n".encode()
            )
        if script in (volumes._ARCHIVE, volumes._LIVE_ARCHIVE):
            return packed(self.volumes[name])
        assert not mounts[-1].endswith(":ro")
        if script == volumes._EXTRACT:
            assert stdin is not None
            self.volumes[name] = unpacked(stdin)
        elif script == "cp -a /from/. /to/":
            self.volumes[mounts[1].split(":")[0]] = dict(self.volumes[name])
        elif "gunzip" in script:
            assert stdin is not None
            self.volumes[name] = unpacked(stdin)
        elif script.startswith("find "):
            self.volumes[name] = {}
        else:
            assert "postgresql.auto.conf" in script
            self.volumes[name]["auto.conf"] = stdin or b""
        return b""

    def compose(self, rest: list[str], stdin: bytes) -> bytes:
        match rest:
            case ["config", "--format", "json"]:
                return json.dumps(self.config()).encode()
            case ["stop", *names]:
                self.running -= set(names)
            case ["start", *names]:
                self.running |= set(names)
            case ["up", "-d", *names]:
                self.running |= set(names) - {"--wait"}
                if "postgres" in names and "shop_pgdata" not in self.volumes:
                    self.volumes["shop_pgdata"] = {}
                    self.databases = {"postgres": {}}
            case ["logs", "--no-color", "postgres"]:
                return self.logs.encode()
            case ["exec", "-T", "postgres", *command]:
                assert "postgres" in self.running
                return self.postgres(command, stdin)
            case _:
                raise AssertionError(rest)
        return b""

    def postgres(self, command: list[str], stdin: bytes) -> bytes:
        sql = stdin.decode(errors="replace") if command[0] == "psql" else ""
        match command:
            case ["pg_dumpall", *_]:
                return b"CREATE ROLE owner;\nCREATE ROLE reader;\nALTER ROLE reader WITH LOGIN;\n"
            case ["pg_dump", *_, name]:
                return json.dumps({name: self.databases[name]}).encode()
            case ["pg_restore", *_]:
                self.databases.update(json.loads(stdin))
            case ["pg_basebackup", *_]:
                return packed(
                    {
                        "backup_label": f"START WAL LOCATION: 0/3 (file {_WAL})\n"
                        "START TIMELINE: 1\n".encode()
                    }
                )
            case ["stat", *_]:
                return b"999:999\n"
        if "FROM pg_database" in sql:
            return "\n".join(["template1", *sorted(self.databases)]).encode()
        if "FROM pg_tables" in sql:
            tables = self.databases[command[command.index("-d") + 1]]
            return "\n".join(f"{name}\t{count}" for name, count in tables.items()).encode()
        if dropped := re.search(r'DROP DATABASE IF EXISTS "(\w+)"', sql):
            del self.databases[dropped[1]]
        if "pg_is_in_recovery" in sql:
            self.recovering -= 1
            return b"t\n" if self.recovering >= 0 else b"f\n"
        for asked, answer in {
            "SHOW server_version": "18.1",
            "SHOW archive_mode": "on",
            "SHOW data_directory": f"{_PGDATA}/18/docker",
            "to_json(now())": '"2026-12-08T10:00:00+00:00"',
            "pg_switch_wal": _WAL,
            "last_archived_wal": _WAL,
            "timeline_id": "2",
        }.items():
            if asked in sql:
                return f"{answer}\n".encode()
        return b""

    def open(self, cmd: Sequence[str], **options: Any) -> _Session:
        assert options["cwd"] == self.project
        self.said.append(f"$ {shlex.join(cmd)}  # stays open".replace("\t", "TAB"))
        return _Session(self, cmd[-1])


class _Session:
    """The psql that holds a snapshot: it answers once it was asked."""

    def __init__(self, owner: Engine, database: str) -> None:
        self.stdin = io.BytesIO()
        self.stdout = _Lines(self, owner.databases[database])
        self.owner = owner
        self.database = database

    def wait(self, timeout: float | None = None) -> int:
        self.owner.said.append(f"(the psql of {self.database} ends)")
        return 0


class _Lines:
    def __init__(self, session: _Session, tables: dict[str, int]) -> None:
        self.session = session
        self.tables = tables

    def __iter__(self) -> Iterator[bytes]:
        asked = self.session.stdin.getvalue().decode()
        assert "REPEATABLE READ READ ONLY" in asked
        yield f"snap-{self.session.database}\n".encode()
        for name, count in self.tables.items():
            yield f"{name}\t{count}\n".encode()
        yield asked.rsplit("\\echo ", 1)[1].encode()

    def close(self) -> None:
        return None


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for name, text in {
        "phlo.yaml": "name: shop\n",
        ".phlo/docker-compose.yml": "services: {}\n",
        ".phlo/api/tokens.json": "{}\n",
        ".phlo/secrets/.env": "KEY=one\n",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


@pytest.fixture
def docker(project: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    made = Engine(project)
    monkeypatch.setattr(
        stack,
        "subprocess",
        SimpleNamespace(
            run=made.run,
            Popen=made.open,
            PIPE=subprocess.PIPE,
            TimeoutExpired=subprocess.TimeoutExpired,
            SubprocessError=subprocess.SubprocessError,
        ),
    )
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds: float) -> None:
        clock.now += seconds
        slept = f"(sleeps {seconds:g} s)"
        # A long wait is one line, with how often.
        last, _, times = made.said[-1].partition(" x")
        if last == slept:
            made.said[-1] = f"{slept} x{int(times or 1) + 1}"
        else:
            made.said.append(slept)

    def monotonic() -> float:
        return clock.now

    fake = SimpleNamespace(sleep=sleep, monotonic=monotonic)
    for module in (pitr, recovery, container_backend):
        monkeypatch.setattr(module, "time", fake)
    monkeypatch.setattr(container_backend, "_monotonic", monotonic)
    monkeypatch.setattr(engine, "files_home", lambda: None)
    monkeypatch.setattr(engine, "catalogue_place", lambda: None)
    monkeypatch.setattr(engine, "_new_id", lambda: "20261208T100000Z-aaaaaa")
    monkeypatch.setattr(
        engine, "use_installed_phlo", lambda path: made.said.append(f"(installed phlo in {path})")
    )
    monkeypatch.setattr(
        recovery,
        "datetime",
        SimpleNamespace(now=lambda zone: datetime(2026, 12, 9, 8, 0, tzinfo=UTC)),
    )
    return made


def told(docker: Engine) -> str:
    """What was run and said since the last call."""
    text = "\n".join(docker.said).replace(str(docker.project), "PROJECT")
    text = text.replace(_HELPER, "HELPER")
    docker.said.clear()
    return "".join(f"{line.rstrip()}\n" for line in text.splitlines())


def compose(docker: Engine) -> ComposeStack:
    return ComposeStack(docker.project, backend=docker)


def back_up(docker: Engine, **options: Any) -> engine.BackupResult:
    return engine.create_backup(
        docker.project, stack=compose(docker), progress=docker.said.append, **options
    )


def restore(docker: Engine, backup: engine.BackupResult, **options: Any) -> engine.RestoreResult:
    return engine.restore_backup(
        docker.project,
        backup.backup_id,
        confirm=backup.backup_id,
        stack=compose(docker),
        progress=docker.said.append,
        **options,
    )


def test_a_backup(docker: Engine) -> None:
    made = back_up(docker)
    assert (
        told(docker)
        == """\
$ docker compose --all config --format json
$ docker ps -aq --filter label=phlo.backup.helper=shop
Checking free space for the backup
$ docker volume inspect shop_lake
$ docker volume inspect shop_pgdata
$ docker volume inspect shop_state
$ docker volume inspect shop_wal
$ docker run HELPER -v shop_lake:/v/0:ro -v shop_pgdata:/v/1:ro -v shop_state:/v/2:ro -v shop_wal:/v/3:ro --entrypoint sh postgres:18.1 -c 'du -sk /v/*'
Stopping writers: api, minio, web
$ docker compose --all stop api minio web
$ docker compose --all exec -T postgres pg_dumpall -U owner --globals-only --no-tablespaces  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dumping database nessie
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d nessie  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-nessie -d nessie  # 3600 s
(the psql of nessie ends)
Dumping database phlo
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d phlo  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-phlo -d phlo  # 3600 s
(the psql of phlo ends)
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SHOW server_version;  # 3600 s
$ docker volume inspect shop_lake
Copying volume lake
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<archive>'  # 3600 s
$ docker volume inspect shop_state
Copying volume state
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<archive>'  # 3600 s
Copying secrets and project state
Starting api, minio, web again
$ docker compose --all start api minio web  # 1200 s
Waiting for the restarted services to be ready
Backup 20261208T100000Z-aaaaaa written to PROJECT/.phlo/backups/20261208T100000Z-aaaaaa
"""
    )
    assert docker.running == {"postgres", "minio", "api", "web"}
    parts = made.manifest["parts"]
    assert parts["postgres"] == {
        "server_version": "18.1",
        "superuser": "owner",
        "globals": "globals.sql",
        "databases": {
            "nessie": {"file": "nessie.dump", "rows": {"public.refs": 3}},
            "phlo": {"file": "phlo.dump", "rows": {"public.runs": 12, "public.users": 2}},
        },
    }
    assert {
        key: (row["files"], row["online"]) for key, row in parts["volumes"]["volumes"].items()
    } == {
        "lake": (1, False),
        "state": (1, False),
    }
    assert "pitr" not in parts
    assert made.manifest["paused_services"] == ["api", "minio", "web"]
    assert engine.verify_backup(made.path).ok


def test_a_backup_while_the_services_run(docker: Engine) -> None:
    docker.pitr = True
    made = back_up(docker, online=True, space_check=False)
    assert (
        told(docker)
        == """\
$ docker compose --all config --format json
$ docker ps -aq --filter label=phlo.backup.helper=shop
$ docker compose --all exec -T postgres pg_dumpall -U owner --globals-only --no-tablespaces  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dumping database nessie
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d nessie  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-nessie -d nessie  # 3600 s
(the psql of nessie ends)
Dumping database phlo
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d phlo  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-phlo -d phlo  # 3600 s
(the psql of phlo ends)
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SHOW server_version;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SHOW archive_mode;  # 3600 s
Taking a base backup of postgres for point-in-time recovery
$ docker compose --all exec -T postgres pg_basebackup -U owner -D - -Ft -z -X fetch --checkpoint=fast  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT to_json(now())::text;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SHOW data_directory;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SHOW server_version;  # 3600 s
$ docker compose --all exec -T postgres stat -c %u:%g /var/lib/postgresql/18/docker  # 3600 s
Stopping while their state is copied: api, web
$ docker compose --all stop api web
$ docker volume inspect shop_lake
Copying volume lake while its service runs
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<live archive>'  # 3600 s
$ docker volume inspect shop_state
Copying volume state
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<archive>'  # 3600 s
Copying secrets and project state
Starting api, web again
$ docker compose --all start api web  # 1200 s
Waiting for the restarted services to be ready
Backup 20261208T100000Z-aaaaaa written to PROJECT/.phlo/backups/20261208T100000Z-aaaaaa
"""
    )
    assert made.manifest["parts"]["pitr"] == {
        "services": {
            "postgres": {
                "file": "postgres.base.tar.gz",
                "archive": "/wal",
                "server_version": "18.1",
                "data_directory": "/var/lib/postgresql/18/docker",
                "owner": "999:999",
                "start_wal": _WAL,
                "timeline": 1,
                "finished_at": "2026-12-08T10:00:00+00:00",
            }
        }
    }
    kept = made.manifest["parts"]["volumes"]["volumes"]
    assert {key: row["online"] for key, row in kept.items()} == {"lake": True, "state": False}


def test_a_backup_of_a_stopped_stack(docker: Engine) -> None:
    docker.running = set()
    docker.leftovers = ["one", "two"]
    del docker.volumes["shop_state"]
    made = back_up(docker)
    assert (
        told(docker)
        == """\
$ docker compose --all config --format json
$ docker ps -aq --filter label=phlo.backup.helper=shop
Removing 2 helper container(s) an interrupted backup left
$ docker rm --force one two
Checking free space for the backup
$ docker volume inspect shop_lake
$ docker volume inspect shop_pgdata
$ docker volume inspect shop_state
$ docker volume inspect shop_wal
$ docker run HELPER -v shop_lake:/v/0:ro -v shop_pgdata:/v/1:ro -v shop_wal:/v/2:ro --entrypoint sh postgres:18.1 -c 'du -sk /v/*'
Starting postgres to dump it
$ docker compose --all up -d --wait postgres  # 1800 s
$ docker compose --all exec -T postgres pg_dumpall -U owner --globals-only --no-tablespaces  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dumping database nessie
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d nessie  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-nessie -d nessie  # 3600 s
(the psql of nessie ends)
Dumping database phlo
$ docker compose --all exec -T postgres psql -X -q -A -t -F 'TAB' -v ON_ERROR_STOP=1 -U owner -d phlo  # stays open
$ docker compose --all exec -T postgres pg_dump -U owner -Fc --create --snapshot=snap-phlo -d phlo  # 3600 s
(the psql of phlo ends)
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SHOW server_version;  # 3600 s
$ docker compose --all stop postgres
$ docker volume inspect shop_lake
Copying volume lake
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<archive>'  # 3600 s
$ docker volume inspect shop_state
Copying secrets and project state
Backup 20261208T100000Z-aaaaaa written to PROJECT/.phlo/backups/20261208T100000Z-aaaaaa
"""
    )
    assert docker.running == set()
    assert made.manifest["parts"]["volumes"]["volumes"]["state"] == {
        "name": "shop_state",
        "present": False,
    }


def test_a_backup_that_fails_starts_everything_again(docker: Engine) -> None:
    docker.failing = {"<archive>": "disk is full"}
    with pytest.raises(StackError) as refused:
        back_up(docker, space_check=False)
    assert str(refused.value) == "command failed (exit 1): docker run run ...\ndisk is full"
    assert docker.running == {"postgres", "minio", "api", "web"}
    assert list((docker.project / ".phlo/backups").iterdir()) == []


def test_a_service_that_was_silent_before_is_named_and_not_waited_for(docker: Engine) -> None:
    docker.unhealthy = {"web"}
    made = back_up(docker, space_check=False)
    said = "web did not answer before the backup, and still does not; check `phlo status`."
    assert made.warnings == (said,)
    assert told(docker).endswith(
        "$ docker compose --all start api minio web  # 1200 s\n"
        "Waiting for the restarted services to be ready\n"
        f"{said}\n"
        "Backup 20261208T100000Z-aaaaaa written to PROJECT/.phlo/backups/20261208T100000Z-aaaaaa\n"
    )


def test_a_service_that_does_not_come_back_is_waited_for(docker: Engine) -> None:
    compose_command = docker.compose

    def breaks(rest: list[str], stdin: bytes) -> bytes:
        if rest[0] in ("start", "up"):
            docker.unhealthy = {"web"}
        return compose_command(rest, stdin)

    docker.compose = breaks
    made = back_up(docker, space_check=False)
    said = (
        "The backup is complete, but web did not become ready within 5 minutes; "
        "check `phlo status`."
    )
    assert made.warnings == (said,)
    assert f"to be ready\n(sleeps 3 s) x100\n{said}\n" in told(docker)

    docker.unhealthy = set()
    done = restore(docker, made)
    said = "Everything is back, but not ready yet: web. See `phlo status`."
    assert done.warnings == (said,)
    assert f"to be ready\n(sleeps 3 s) x100\n{said}\nRestored backup" in told(docker)

    # It did not answer before this restore, so it gets a minute.
    assert restore(docker, made).warnings == (said,)
    assert f"to be ready\n(sleeps 3 s) x20\n{said}\n" in told(docker)


def test_restoring(docker: Engine) -> None:
    made = back_up(docker)
    told(docker)
    before = dict(docker.volumes), dict(docker.databases)
    docker.volumes["shop_lake"] = {"orders/2.parquet": b"newer"}
    docker.volumes["shop_state"] = {}
    docker.databases = {"phlo": {"public.runs": 99}, "stray": {}}
    (docker.project / ".phlo/secrets/.env").write_text("KEY=two\n")
    done = restore(docker, made)
    assert (
        told(docker)
        == """\
Stopping api, minio, postgres, web
$ docker compose --all stop api minio postgres web
Restoring secrets and project state
$ docker compose --all config --format json
Restoring volume lake
$ docker volume inspect shop_lake
$ docker run HELPER --entrypoint sh -i -v shop_lake:/volume postgres:18.1 -c '<extract>' < stream  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
Restoring volume state
$ docker volume inspect shop_state
$ docker run HELPER --entrypoint sh -i -v shop_state:/volume postgres:18.1 -c '<extract>' < stream  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
Starting postgres
$ docker compose --all up -d --wait postgres  # 1800 s
Restoring roles
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DO $phlo$ BEGIN CREATE ROLE reader; EXCEPTION WHEN duplicate_object THEN NULL; END $phlo$; ALTER ROLE reader WITH LOGIN;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dropping database phlo
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DROP DATABASE IF EXISTS "phlo" WITH (FORCE);  # 3600 s
Dropping database stray
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DROP DATABASE IF EXISTS "stray" WITH (FORCE);  # 3600 s
Restoring database nessie
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d nessie -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
Restoring database phlo
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d phlo -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
(installed phlo in PROJECT/.phlo)
Recreating api, minio, postgres, web
$ docker compose --all up -d api minio postgres web  # 1800 s
Waiting for the restarted services to be ready
Restored backup 20261208T100000Z-aaaaaa
"""
    )
    assert (docker.volumes, docker.databases) == before
    assert (docker.project / ".phlo/secrets/.env").read_text() == "KEY=one\n"
    assert done.restarted == ("api", "minio", "postgres", "web")
    assert done.warnings == ()


def test_restoring_into_an_empty_postgres_and_leaving_it_stopped(docker: Engine) -> None:
    made = back_up(docker)
    told(docker)
    docker.containers = {"shop_pgdata": ["postgres-1", "setup-1"]}
    del docker.volumes["shop_lake"]
    done = restore(docker, made, fresh_postgres=True, restart=False)
    assert (
        told(docker)
        == """\
Stopping api, minio, postgres, web
$ docker compose --all stop api minio postgres web
Restoring secrets and project state
$ docker compose --all config --format json
Restoring volume lake
$ docker volume inspect shop_lake
$ docker volume create --label com.docker.compose.project=shop --label com.docker.compose.volume=lake shop_lake
$ docker run HELPER --entrypoint sh -i -v shop_lake:/volume postgres:18.1 -c '<extract>' < stream  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_lake:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
Restoring volume state
$ docker volume inspect shop_state
$ docker run HELPER --entrypoint sh -i -v shop_state:/volume postgres:18.1 -c '<extract>' < stream  # 3600 s
$ docker run HELPER --entrypoint sh -v shop_state:/volume:ro postgres:18.1 -c '<digest>'  # 3600 s
Removing PostgreSQL's data volume so its server initialises it again
$ docker volume inspect shop_pgdata
$ docker ps -aq --filter volume=shop_pgdata
$ docker rm --force postgres-1 setup-1
$ docker volume rm shop_pgdata
$ docker volume inspect shop_wal
$ docker ps -aq --filter volume=shop_wal
$ docker volume rm shop_wal
Starting postgres
$ docker compose --all up -d --wait postgres  # 1800 s
Restoring roles
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DO $phlo$ BEGIN CREATE ROLE reader; EXCEPTION WHEN duplicate_object THEN NULL; END $phlo$; ALTER ROLE reader WITH LOGIN;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dropping database postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DROP DATABASE IF EXISTS "postgres" WITH (FORCE);  # 3600 s
Restoring database nessie
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d nessie -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
Restoring database phlo
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d phlo -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
(installed phlo in PROJECT/.phlo)
$ docker compose --all stop postgres
Restored backup 20261208T100000Z-aaaaaa
"""
    )
    assert docker.running == set()
    assert docker.volumes["shop_lake"] == {"orders/1.parquet": b"rows"}
    assert done.restarted == ()


def test_a_restore_that_does_not_match_leaves_everything_stopped(docker: Engine) -> None:
    made = back_up(docker)
    docker.failing = {}
    counted = docker.postgres
    docker.postgres = lambda command, stdin: (
        b"public.refs\t2" if b"FROM pg_tables" in stdin else counted(command, stdin)
    )
    with pytest.raises(BackupError) as refused:
        restore(docker, made)
    assert str(refused.value) == (
        "restore finished but does not match the backup; services were left stopped:\n"
        "  database nessie row counts differ from the backup\n"
        "  database phlo row counts differ from the backup"
    )
    assert docker.running == set()


def test_a_restore_that_breaks_halfway(docker: Engine) -> None:
    made = back_up(docker)
    docker.failing = {"pg_restore": "version is too new"}
    with pytest.raises(BackupError) as refused:
        restore(docker, made)
    assert str(refused.value) == (
        "restore of 20261208T100000Z-aaaaaa failed partway and services were left stopped: "
        "command failed (exit 1): docker compose exec ...\n"
        "version is too new\n"
        "Fix the cause and run the same restore again; it replaces everything from the backup "
        "each time."
    )


def test_loading_a_backup_into_a_new_postgres(docker: Engine) -> None:
    made = back_up(docker)
    told(docker)
    docker.running = {"minio"}
    with pytest.raises(BackupError, match=r"^stop the stack before .* \(minio running\)$"):
        engine.replace_postgres_data(docker.project, made.backup_id, stack=compose(docker))
    docker.running = set()
    done = engine.replace_postgres_data(
        docker.project, made.backup_id, stack=compose(docker), progress=docker.said.append
    )
    assert (
        told(docker)
        == """\
$ docker compose --all config --format json
$ docker volume inspect shop_pgdata
$ docker volume inspect shop_pgdata-before-20261208t100000z-aaaaaa
Keeping the previous PostgreSQL data as volume shop_pgdata-before-20261208t100000z-aaaaaa
$ docker volume create shop_pgdata-before-20261208t100000z-aaaaaa
$ docker run HELPER --entrypoint sh -v shop_pgdata:/from:ro -v shop_pgdata-before-20261208t100000z-aaaaaa:/to postgres:18.1 -c 'cp -a /from/. /to/'  # 3600 s
$ docker volume inspect shop_wal
$ docker volume inspect shop_wal-before-20261208t100000z-aaaaaa
Keeping the previous PostgreSQL data as volume shop_wal-before-20261208t100000z-aaaaaa
$ docker volume create shop_wal-before-20261208t100000z-aaaaaa
$ docker run HELPER --entrypoint sh -v shop_wal:/from:ro -v shop_wal-before-20261208t100000z-aaaaaa:/to postgres:18.1 -c 'cp -a /from/. /to/'  # 3600 s
Removing PostgreSQL's data volume so its server initialises it again
$ docker volume inspect shop_pgdata
$ docker ps -aq --filter volume=shop_pgdata
$ docker volume rm shop_pgdata
$ docker volume inspect shop_wal
$ docker ps -aq --filter volume=shop_wal
$ docker volume rm shop_wal
Starting PostgreSQL on an empty data volume
$ docker compose --all up -d --wait postgres  # 1800 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SHOW server_version;  # 3600 s
Restoring roles
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DO $phlo$ BEGIN CREATE ROLE reader; EXCEPTION WHEN duplicate_object THEN NULL; END $phlo$; ALTER ROLE reader WITH LOGIN;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 -A -t -F TAB <<< SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname;  # 3600 s
Dropping database postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d template1 <<< DROP DATABASE IF EXISTS "postgres" WITH (FORCE);  # 3600 s
Restoring database nessie
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d nessie -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
Restoring database phlo
$ docker compose --all exec -T postgres pg_restore -U owner --create --exit-on-error -d template1 < stream  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -U owner -d phlo -A -t -F TAB <<< SELECT format( 'SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename ) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY schemaname, tablename \\gexec  # 3600 s
$ docker compose --all stop postgres
PostgreSQL 18.1 holds backup 20261208T100000Z-aaaaaa
"""
    )
    copies = [
        "shop_pgdata-before-20261208t100000z-aaaaaa",
        "shop_wal-before-20261208t100000z-aaaaaa",
    ]
    assert done == {
        "backup_id": made.backup_id,
        "from_version": "18.1",
        "to_version": "18.1",
        "kept_volumes": copies,
        "databases": {"databases": docker.databases},
    }
    assert docker.volumes[copies[0]] == {"PG_VERSION": b"18"}
    assert docker.running == set()


def test_loading_a_damaged_backup_changes_nothing(docker: Engine) -> None:
    made = back_up(docker)
    (made.path / "postgres/phlo.dump").write_bytes(b"")
    docker.running = set()
    told(docker)
    with pytest.raises(BackupError) as refused:
        engine.replace_postgres_data(docker.project, made.backup_id, stack=compose(docker))
    assert str(refused.value) == (
        "the backup failed verification, so PostgreSQL's data was not replaced:\n"
        "  postgres/phlo.dump is damaged (size or digest differs)"
    )
    assert (
        told(docker)
        == """\
"""
    )


def test_loading_a_backup_that_fails_says_where_the_old_data_is(docker: Engine) -> None:
    made = back_up(docker)
    docker.running = set()
    docker.failing = {"pg_restore": "out of memory"}
    with pytest.raises(BackupError) as refused:
        engine.replace_postgres_data(docker.project, made.backup_id, stack=compose(docker))
    assert str(refused.value) == (
        "loading backup 20261208T100000Z-aaaaaa into the new PostgreSQL failed: "
        "command failed (exit 1): docker compose exec ...\n"
        "out of memory\n"
        "The previous data is kept in shop_pgdata-before-20261208t100000z-aaaaaa, "
        "shop_wal-before-20261208t100000z-aaaaaa."
    )
    assert docker.running == set()


def test_recovering_to_a_moment(docker: Engine) -> None:
    docker.pitr = True
    back_up(docker)
    told(docker)
    docker.containers = {"shop_pgdata": ["postgres-1"]}
    docker.recovering = 2
    plan = recovery.plan_recovery(docker.project, "2026-12-08T10:30:00Z", stack=compose(docker))
    assert plan.to_dict() == {
        "service": "postgres",
        "target_time": "2026-12-08T10:30:00+00:00",
        "base_backup": "20261208T100000Z-aaaaaa",
        "base_finished_at": "2026-12-08T10:00:00+00:00",
        "volume": "shop_pgdata",
    }
    done = recovery.restore_to_time(
        docker.project, plan, stack=compose(docker), progress=docker.said.append
    )
    assert (
        told(docker)
        == """\
$ docker compose --all config --format json
Archiving postgres's current WAL segment
$ docker compose --all config --format json
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT pg_walfile_name(pg_switch_wal());  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT coalesce(last_archived_wal, '') FROM pg_stat_archiver;  # 3600 s
Stopping api, minio, postgres, web
$ docker compose --all stop api minio postgres web
$ docker volume inspect shop_pgdata-before-pitr-20261209t080000z
Keeping the previous PostgreSQL data as volume shop_pgdata-before-pitr-20261209t080000z
$ docker volume create shop_pgdata-before-pitr-20261209t080000z
$ docker run HELPER --entrypoint sh -v shop_pgdata:/from:ro -v shop_pgdata-before-pitr-20261209t080000z:/to postgres:18.1 -c 'cp -a /from/. /to/'  # 3600 s
Emptying postgres's data volume
$ docker ps -aq --filter volume=shop_pgdata
$ docker rm --force postgres-1
$ docker volume rm shop_pgdata
$ docker volume create --label com.docker.compose.project=shop --label com.docker.compose.volume=pgdata shop_pgdata
Unpacking base backup from 20261208T100000Z-aaaaaa
$ docker run HELPER --entrypoint sh -i -v shop_pgdata:/volume postgres:18.1 -c 'set -e; mkdir -p /volume/18/docker; gunzip -c | tar -C /volume/18/docker -xf -; chown -R 999:999 /volume/18; chmod 700 /volume/18/docker' < stream  # 3600 s
$ docker run HELPER --entrypoint sh -i -v shop_pgdata:/volume postgres:18.1 -c 'set -e; cat >> /volume/18/docker/postgresql.auto.conf; touch /volume/18/docker/recovery.signal; chown 999:999 /volume/18/docker/postgresql.auto.conf /volume/18/docker/recovery.signal' < stream  # 3600 s
Replaying archived WAL up to 2026-12-08T10:30:00+00:00
$ docker compose --all up -d postgres  # 1800 s
$ docker compose logs --no-color postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT pg_is_in_recovery();  # 3600 s
(sleeps 2 s)
$ docker compose logs --no-color postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT pg_is_in_recovery();  # 3600 s
(sleeps 2 s)
$ docker compose logs --no-color postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT pg_is_in_recovery();  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< ALTER SYSTEM RESET restore_command;ALTER SYSTEM RESET recovery_target_time;ALTER SYSTEM RESET recovery_target_action;  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT pg_reload_conf();  # 3600 s
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT timeline_id FROM pg_control_checkpoint();  # 3600 s
$ docker compose logs --no-color postgres
$ docker compose --all exec -T postgres psql -X -v ON_ERROR_STOP=1 -A -t -F TAB -U owner -d postgres <<< SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY datname;  # 3600 s
Recreating api, minio, web
$ docker compose --all up -d --wait api minio web  # 1800 s
Recovered postgres to 2026-12-08T10:30:00+00:00
"""
    )
    assert done.kept_volumes == ("shop_pgdata-before-pitr-20261209t080000z",)
    assert done.restarted == ("postgres", "api", "minio", "web")
    assert done.evidence == {
        "timeline": 2,
        "last_transaction": "2026-12-08 10:29:59.5+00",
        "databases": ["template1", "nessie", "phlo"],
    }
    assert docker.volumes["shop_pgdata"]["auto.conf"].decode() == (
        "\n# Point-in-time recovery (phlo restore --to); reset after promotion.\n"
        "restore_command = 'test -f /wal/%f.gz && gunzip -c /wal/%f.gz > \"%p\"'\n"
        "recovery_target_time = '2026-12-08T10:30:00+00:00'\n"
        "recovery_target_action = 'promote'\n"
    )
