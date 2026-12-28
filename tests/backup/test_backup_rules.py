"""What a backup copies, stops, lends and schedules, compared whole."""

from __future__ import annotations

import json
import stat
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from phlo.backup import (
    capabilities,
    cron,
    engine,
    folder,
    overview,
    pitr,
    project_files,
    remote,
    schedule,
    table_copy,
    volumes,
)
from phlo.backup.errors import BackupError
from phlo.backup.stack import StackModel, parse_model
from phlo.backup.table_copy import ProjectCopy, copy_config, tools_config
from phlo.config_schema import BackupConfig, BackupRemoteConfig


def write(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)


def told(value: Any, root: Path) -> str:
    """``value`` as JSON, with the project's folder called PROJECT."""
    return json.dumps(value, indent=1, sort_keys=True).replace(str(root), "PROJECT") + "\n"


def bind(source: Path | str, target: str = "/x", **more: Any) -> dict[str, Any]:
    return {"type": "bind", "source": str(source), "target": target, **more}


def volume(source: str, target: str = "/data") -> dict[str, Any]:
    return {"type": "volume", "source": source, "target": target}


def fake_stack(root: Path, services: dict[str, Any], **volumes: str) -> Any:
    config = {
        "services": services,
        "volumes": {key: {"name": name} for key, name in volumes.items()},
    }
    model: StackModel = parse_model(config)
    return SimpleNamespace(project_dir=root, phlo_dir=root / ".phlo", model=lambda: model)


@pytest.mark.parametrize(
    ("mount", "stops"),
    [
        (volume("state"), True),
        ({**volume("state"), "read_only": True}, False),
        (volume("cache"), False),
        (bind("PROJECT/.phlo/api"), True),
        (bind("PROJECT/.phlo"), True),
        (bind("PROJECT/.phlo/api/tokens"), True),
        (bind("PROJECT/.phlo/api", read_only=True), False),
        (bind("PROJECT/.phlo/other"), False),
        (bind("/elsewhere"), False),
    ],
)
def test_who_stops_while_an_online_backup_copies(
    tmp_path: Path, mount: dict[str, Any], stops: bool
) -> None:
    mount = {**mount, "source": mount["source"].replace("PROJECT", str(tmp_path))}
    stack = fake_stack(
        tmp_path,
        {
            "postgres": {"volumes": [volume("state")]},
            "writer": {"volumes": [mount]},
            "after": {"depends_on": {"writer": {}}},
            "later": {"depends_on": {"after": {}}},
            "asleep": {"depends_on": {"writer": {}}},
            "alone": {},
        },
        state="shop_state",
    )
    running = ["after", "alone", "later", "postgres", "writer"]
    paused = capabilities.services_to_pause(stack, running, {"state"}, [Path(".phlo/api")])
    assert paused == (["after", "later", "writer"] if stops else [])


def test_what_of_a_project_with_containers_is_copied(tmp_path: Path) -> None:
    write(tmp_path, ".phlo/api/tokens.json", ".phlo/service.yaml", "phlo.yaml", "data/one.txt")
    (tmp_path / ".phlo/compose").mkdir()
    services = {
        "api": {
            "volumes": [
                bind(tmp_path / ".phlo/api"),
                bind(tmp_path / ".phlo/api/deeper"),
                bind(tmp_path / "data"),
                bind(tmp_path / "models", read_only=True),
                bind(tmp_path),
                bind("/var/run/docker.sock"),
                volume("state"),
            ],
            "labels": {"phlo.backup.state": "engine-state, ../outside,/abs,.,"},
        }
    }
    found = [path.as_posix() for path in project_files.state_paths(fake_stack(tmp_path, services))]
    assert (
        told(found, tmp_path)
        == """\
[
 ".phlo/.env",
 ".phlo/.env.local",
 ".phlo/api",
 ".phlo/changes",
 ".phlo/compose.local.yaml",
 ".phlo/overrides/.env",
 ".phlo/overrides/compose.yaml",
 ".phlo/secrets",
 ".phlo/secrets.sops.env",
 "access",
 "data",
 "engine-state",
 "phlo.yaml"
]
"""
    )


def test_how_much_room_the_files_need(tmp_path: Path) -> None:
    for name, size in {
        "a/one": 10,
        "a/deep/two": 200,
        "a/.cache/three": 4000,
        "file": 7,
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    (tmp_path / "link").symlink_to(tmp_path / "a")
    paths = [Path("a"), Path("file"), Path("link"), Path("absent")]
    assert project_files.size_bytes(tmp_path, paths) == 217


@pytest.mark.parametrize(
    ("size", "said"),
    [
        (0, "0.0 B"),
        (1023, "1023.0 B"),
        (1024, "1.0 KB"),
        (1024**2, "1.0 MB"),
        (1024**3 * 1.5, "1.5 GB"),
        (1024**4, "1.0 TB"),
        (1024**4 * 2000, "2000.0 TB"),
    ],
)
def test_sizes(size: float, said: str) -> None:
    assert engine._human(size) == said


def test_only_its_owner_may_read_a_backup(tmp_path: Path) -> None:
    write(tmp_path, "set/postgres/roles.sql", "set/manifest.json")
    for path in (tmp_path / "set").rglob("*"):
        path.chmod(0o755)
    engine._restrict(tmp_path / "set")
    modes = {
        path.relative_to(tmp_path).as_posix(): stat.S_IMODE(path.stat().st_mode)
        for path in [tmp_path / "set", *(tmp_path / "set").rglob("*")]
    }
    assert modes == {
        "set": 0o700,
        "set/postgres": 0o700,
        "set/postgres/roles.sql": 0o600,
        "set/manifest.json": 0o600,
    }


def test_a_second_backup_waits_for_the_first(tmp_path: Path) -> None:
    with engine.project_lock(tmp_path):
        with pytest.raises(engine.BackupBusy), engine.project_lock(tmp_path):
            pass
        first = (tmp_path / ".phlo/backup.lock").open("a+")
    # The lock is given back, also to somebody who has the file open.
    engine._lock(first.fileno())
    with pytest.raises(engine.BackupBusy), engine.project_lock(tmp_path):
        pass
    engine._unlock(first.fileno())
    with engine.project_lock(tmp_path):
        pass
    first.close()


@pytest.mark.parametrize("target", [".phlo", ".phlo/elsewhere", "data", "data/backups"])
def test_a_backup_inside_what_it_copies_is_refused(tmp_path: Path, target: str) -> None:
    root = tmp_path / target
    with pytest.raises(BackupError, match="is part of what a backup copies"):
        engine._make_root(tmp_path, root, [Path("data")])
    assert not root.exists()


def test_who_may_open_the_folder_of_the_backups(tmp_path: Path) -> None:
    def mode(path: Path) -> int:
        engine._make_root(tmp_path, path, [])
        return stat.S_IMODE(path.stat().st_mode)

    own, shared, new = tmp_path / ".phlo/backups", tmp_path / "shared", tmp_path / "a/new"
    for path in (own, shared):
        path.mkdir(parents=True, mode=0o755)
        path.chmod(0o755)
    assert (mode(own), mode(shared), mode(new)) == (0o700, 0o755, 0o700)


def test_what_a_backup_says_is_kept_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(engine, "catalogue_place", lambda: {"place": "db.example.com/lake"})
    engine._say_what_is_elsewhere("s3://lake", said.append)
    assert said == [
        "Table files in s3://lake live outside the stack and are not in this backup; keep them "
        "with the bucket's own versioning or replication. Restoring this backup needs the bucket "
        "to still hold the files its catalogue refers to.",
        "The catalogue of the tables is in db.example.com/lake and is not in this backup. "
        "After a restore, the project uses it as it is then.",
    ]
    for home, expected in (
        (None, None),
        (SimpleNamespace(url="s3://a", in_project=False, endpoint="https://s3"), "s3://a"),
        (SimpleNamespace(url="s3://a", in_project=True, endpoint="https://s3"), None),
        (SimpleNamespace(url="/mnt/lake", in_project=False, endpoint=None), None),
    ):
        monkeypatch.setattr(engine, "files_home", lambda home=home: home)
        assert engine._object_store_outside_stack(tmp_path) == expected
    (tmp_path / "phlo.yaml").write_text("object_store:\n  location: ' s3://mine '\n")
    assert engine._object_store_outside_stack(tmp_path) == "s3://mine"


def test_files_of_the_live_version_are_put_back_and_named(tmp_path: Path) -> None:
    git = folder._git
    git(tmp_path, "init", "--quiet")
    write(tmp_path, "phlo.yaml", "models/a.sql", "models/b.sql")
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "--quiet", "-m", "one")
    for name in ("phlo.yaml", "models/a.sql"):
        (tmp_path / name).write_text("from the backup")
    evidence = {"paths": [{"path": "phlo.yaml"}]}
    assert folder.keep_version(tmp_path, evidence) == ["phlo.yaml"]
    assert (tmp_path / "phlo.yaml").read_text() == "phlo.yaml"
    assert (tmp_path / "models/a.sql").read_text() == "from the backup"
    assert folder.keep_version(tmp_path, evidence) == []
    with pytest.raises(RuntimeError, match="^git: fatal: "):
        folder.keep_version(tmp_path / "models", {"paths": [{"path": "/elsewhere"}]})


# -- the schedule


def test_each_project_has_a_line_of_its_own(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    lines = [schedule.cron_line(path, "0 2 * * *", {}) for path in (one, two)]
    assert schedule._project_tag(one) != schedule._project_tag(two)
    assert len(schedule._project_tag(one)) == 12
    for line, path in zip(lines, (one, two), strict=True):
        assert [schedule._is_ours(line, other, schedule.BACKUP) for other in (one, two)] == [
            path == one,
            path == two,
        ]


@pytest.mark.parametrize(
    ("expression", "tail"),
    [
        ("*/15 * * * *", "/SC MINUTE /MO 15"),
        ("5 */6 * * *", "/SC HOURLY /MO 6 /ST 00:05"),
        ("5 * * * *", "/SC HOURLY /ST 00:05"),
        ("5 3 * * *", "/SC DAILY /ST 03:05"),
        ("5 3 * * 1,3,0", "/SC WEEKLY /D SUN,MON,WED /ST 03:05"),
        ("*/15 3 * * *", None),
        ("*/15 * * * 1", None),
        ("5 */6 * * 1", None),
        ("5 * * * 1", None),
        ("5,6 3 * * *", None),
        ("5 3 1 * *", None),
        ("5 3 * 1 *", None),
    ],
)
def test_what_windows_can_schedule(tmp_path: Path, expression: str, tail: str | None) -> None:
    if tail is None:
        with pytest.raises(schedule.ScheduleError, match="Task Scheduler"):
            schedule.schtasks_args(tmp_path, expression)
        return
    args = schedule.schtasks_args(tmp_path, expression)
    assert args[:6] == [
        "schtasks",
        "/Create",
        "/F",
        "/TN",
        f"phlo-backup-schedule-{schedule._project_tag(tmp_path)}",
        "/TR",
    ]
    assert " ".join(args[7:]) == tail


def test_a_run_every_hour_as_the_clock_changes() -> None:
    london = ZoneInfo("Europe/London")
    hourly, at_half_one = cron.parse("30 * * * *"), cron.parse("30 1 * * *")
    # On 25 October 2026 the hour from 1:00 comes twice; on 29 March it is skipped.
    after = datetime(2026, 10, 25, 0, 0, tzinfo=UTC)
    runs = []
    for _ in range(3):
        after = hourly.next_instant(after, london)
        runs.append(after.strftime("%H:%M"))
    assert runs == ["00:30", "01:30", "02:30"]
    once = at_half_one.next_instant(datetime(2026, 10, 25, 0, 0, tzinfo=UTC), london)
    assert once == datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    skipped = at_half_one.next_instant(datetime(2026, 3, 29, 0, 0, tzinfo=UTC), london)
    assert skipped == datetime(2026, 3, 29, 1, 0, tzinfo=UTC)
    assert at_half_one.latest_instant(datetime(2026, 3, 29, 12, 0, tzinfo=UTC), london) == skipped


def test_the_schedule_of_a_project_on_another_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = BackupConfig.model_validate({"schedule": "0 2 * * *"})
    monkeypatch.setattr(
        overview,
        "load_project_model",
        lambda root: SimpleNamespace(host=SimpleNamespace(name="box")),
    )
    monkeypatch.setattr(overview, "project_timezone", lambda root: UTC)
    report = overview.schedule_report(tmp_path, config)
    soon = datetime.fromisoformat(report["next_run"])
    assert (soon.hour, soon.minute, soon.tzinfo) == (2, 0, UTC)
    assert report["state"] == "ok"
    assert (report["installed"], report["scheduler"]) == (True, "the machine box")


# -- another place


@pytest.mark.parametrize(
    ("endpoint", "address", "own"),
    [
        ("http://localhost:9000", "http://127.0.0.1:${PORT:-9000}", True),
        ("http://localhost:9001", "http://127.0.0.1:${PORT:-9000}", False),
        ("https://s3.shop.lan", "https://s3.shop.lan:443", True),
        ("http://s3.shop.lan", "http://s3.shop.lan:80", True),
        ("http://s3.shop.lan", "https://s3.shop.lan", False),
        ("https://s3.shop.lan:443", "https://s3.shop.lan", True),
        ("http://localhost:9000", "http://minio:9000", False),
        ("http://minio:9000", "http://localhost:9000", False),
        ("http://localhost:9000", "${NOTHING}", False),
    ],
)
def test_a_bucket_on_the_disk_that_it_should_survive(
    endpoint: str, address: str, own: bool
) -> None:
    found = remote._own_store(remote.parse_endpoint(endpoint), {}, {"minio": [address]})
    assert found == ("minio" if own else None)


def remote_store(client: Any, said: list[str], **extra: Any) -> remote.RemoteStore:
    config = BackupRemoteConfig.model_validate(
        {"endpoint": "https://s3.example.com", "bucket": "b", **extra}
    )
    return remote.RemoteStore(config, {}, client=client, project="shop", progress=said.append)


@pytest.mark.parametrize("lock", [None, {"mode": "governance", "days": 7}])
def test_a_missing_bucket_is_made(lock: dict[str, Any] | None) -> None:
    done: list[Any] = []
    client = SimpleNamespace(
        bucket_exists=lambda name: False,
        make_bucket=lambda name, location, object_lock: done.append((name, object_lock)),
        set_object_lock_config=lambda name, how: done.append((how.mode, how.duration)),
    )
    said: list[str] = []
    store = remote_store(client, said, **({"object_lock": lock} if lock else {}))
    assert store.ensure_bucket() is bool(lock)
    assert said == ["Creating bucket b with object lock" if lock else "Creating bucket b"]
    assert done == ([("b", True), ("GOVERNANCE", 7)] if lock else [("b", False)])


def test_other_folders_of_a_bucket_are_no_backups() -> None:
    asked: list[str] = []

    def get_object(bucket: str, key: str) -> Any:
        asked.append(key)
        body = json.dumps({"project": "shop", "files": [{"size": 3}, {"size": 4}]}).encode()
        return SimpleNamespace(read=lambda: body, close=lambda: None, release_conn=lambda: None)

    names = ["notes/", "20261203T120000Z-abcdef/", "20261203T120000Z-abcdef-old/"]
    names = [f"phlo-backups/{name}" for name in names]
    client = SimpleNamespace(
        list_objects=lambda bucket, prefix, recursive: [
            SimpleNamespace(object_name=name) for name in names
        ],
        get_object=get_object,
    )
    (row,) = remote_store(client, []).list_backups()
    assert row == {
        "backup_id": "20261203T120000Z-abcdef",
        "created_at": None,
        "reason": None,
        "phlo_version": None,
        "size_bytes": 7,
        "readable": True,
        "remote": True,
        "project": "shop",
        "own": True,
    }
    assert asked == ["phlo-backups/20261203T120000Z-abcdef/manifest.json"]


def test_a_remote_backup_is_deleted_by_a_whole_id_only() -> None:
    with pytest.raises(remote.RemoteError, match="^'notes' is not a backup id like "):
        remote_store(SimpleNamespace(), []).delete("notes")


# -- point in time


def test_what_the_wal_archive_holds() -> None:
    answers = {
        "ls": "000000010000000000000002.gz\n000000010000000000000003.gz\nnotes.txt\n",
        "du": "420\t/wal\n",
        "SHOW archive_mode;": "on\n",
        "SELECT": '000000010000000000000003\t"2026-12-08T10:05:00+00:00"\t4\t'
        "000000010000000000000009\n",
    }

    def execute(service: str, args: list[str], stdin: bytes = b"") -> bytes:
        asked = stdin.decode() or args[0]
        return next(text for key, text in answers.items() if asked.startswith(key)).encode()

    services = {"postgres": SimpleNamespace(environment={})}
    stack: Any = SimpleNamespace(exec=execute, model=lambda: SimpleNamespace(services=services))
    status = pitr.archive_status(stack, "postgres", "/wal")
    assert status == {
        "service": "postgres",
        "archive": "/wal",
        "archive_mode": "on",
        "segments": 2,
        "oldest_segment": "000000010000000000000002",
        "newest_segment": "000000010000000000000003",
        "size_kb": 420,
        "last_archived_wal": "000000010000000000000003",
        "last_archived_time": "2026-12-08T10:05:00+00:00",
        "failed_count": 4,
        "last_failed_wal": "000000010000000000000009",
    }
    answers |= {"ls": "", "SELECT": "\t\t0\t\n"}
    status = pitr.archive_status(stack, "postgres", "/wal")
    assert status == {
        "service": "postgres",
        "archive": "/wal",
        "archive_mode": "on",
        "segments": 0,
        "oldest_segment": None,
        "newest_segment": None,
        "size_kb": 420,
        "last_archived_wal": None,
        "last_archived_time": None,
        "failed_count": 0,
        "last_failed_wal": None,
    }


def test_a_place_inside_a_data_folder_at_the_root_of_its_volume() -> None:
    assert pitr._relative_data_dir("/pg", "/pg") == "."
    assert pitr._relative_data_dir("/pg/18/docker", "/pg") == "18/docker"
    assert pitr._unpack_script(".", "999:999") == (
        "set -e; mkdir -p /volume; gunzip -c | tar -C /volume -xf -; "
        "chown -R 999:999 /volume; chmod 700 /volume"
    )
    assert pitr._settings_script(".", "999:999") == (
        "set -e; cat >> /volume/postgresql.auto.conf; touch /volume/recovery.signal; "
        "chown 999:999 /volume/postgresql.auto.conf /volume/recovery.signal"
    )


# -- a copy beside the project


def held(*paths: str) -> dict[str, Any]:
    return {"paths": [{"path": path, "kind": "dir"} for path in paths]}


def test_the_compose_file_of_a_copy(tmp_path: Path) -> None:
    write(tmp_path, ".phlo/api/tokens", ".phlo/.env", "models/a.sql", ".phlo/trino/config")
    project = ProjectCopy(tmp_path, held(".phlo/api", ".phlo/.env", ".phlo/keys"))
    write(project.root, ".phlo/api/tokens", ".phlo/.env")
    network = {"networks": {"lake": {"aliases": ["db", "a-db"]}, "other": None}}
    raw = {
        "services": {
            "postgres": {
                "image": "ignored",
                "ports": ["5432:5432"],
                "restart": "always",
                "container_name": "shop-postgres",
                "configs": ["roles", {"source": "extra"}],
                "secrets": ["password"],
                **network,
            },
            "nessie": {
                "depends_on": {"postgres": {"condition": "service_healthy"}, "gone": {}},
                "env_file": [".env", {"path": str(tmp_path / ".phlo/.env"), "required": True}],
                "networks": ["lake"],
            },
            "trino": {"depends_on": ["nessie"], "env_file": "one.env"},
            "phlo": {"depends_on": ["trino"], "labels": {"a": "b"}},
        },
        "configs": {
            "roles": {"file": str(tmp_path / ".phlo/api/tokens"), "name": "shop_roles"},
            "extra": {"content": "text"},
            "unused": {"content": "text"},
        },
        "secrets": {"password": {"external": True, "name": "vault"}},
    }
    resolved = {
        "services": {
            "postgres": {"volumes": [volume("pgdata"), {"type": "tmpfs", "target": "/tmp"}]},
            "nessie": {"volumes": [bind(tmp_path / ".phlo/api", "/api")]},
            "trino": {"volumes": [bind(tmp_path / ".phlo/trino", "/etc/trino", read_only=True)]},
            "phlo": {"volumes": [bind("/var/run/docker.sock", "/sock")]},
        }
    }
    config = copy_config(
        raw,
        resolved,
        name="shop-table-restore",
        keep=["postgres", "nessie", "trino"],
        reader="phlo",
        images={name: f"{name}:1" for name in raw["services"]},
        project=project,
    )
    assert (
        told(config, tmp_path)
        == """\
{
 "configs": {
  "extra": {
   "content": "text"
  },
  "roles": {
   "file": "PROJECT/.phlo/backups/.table-restore/.phlo/api/tokens"
  }
 },
 "name": "shop-table-restore",
 "networks": {
  "default": {}
 },
 "secrets": {
  "password": {
   "external": true,
   "name": "vault"
  }
 },
 "services": {
  "nessie": {
   "depends_on": {
    "postgres": {
     "condition": "service_healthy"
    }
   },
   "env_file": [
    {
     "path": ".env",
     "required": false
    },
    {
     "path": "PROJECT/.phlo/backups/.table-restore/.phlo/.env",
     "required": false
    }
   ],
   "image": "nessie:1",
   "volumes": [
    {
     "source": "PROJECT/.phlo/backups/.table-restore/.phlo/api",
     "target": "/api",
     "type": "bind"
    }
   ]
  },
  "phlo": {
   "image": "phlo:1",
   "volumes": [
    {
     "source": "/var/run/docker.sock",
     "target": "/sock",
     "type": "bind"
    }
   ]
  },
  "postgres": {
   "configs": [
    "roles",
    {
     "source": "extra"
    }
   ],
   "image": "postgres:1",
   "networks": {
    "default": {
     "aliases": [
      "a-db",
      "db"
     ]
    }
   },
   "secrets": [
    "password"
   ],
   "volumes": [
    {
     "source": "pgdata",
     "target": "/data",
     "type": "volume"
    },
    {
     "target": "/tmp",
     "type": "tmpfs"
    }
   ]
  },
  "trino": {
   "depends_on": {
    "nessie": {
     "condition": "service_started"
    }
   },
   "env_file": [
    {
     "path": "one.env",
     "required": false
    }
   ],
   "image": "trino:1",
   "volumes": [
    {
     "read_only": true,
     "source": "PROJECT/.phlo/trino",
     "target": "/etc/trino",
     "type": "bind"
    }
   ]
  }
 },
 "volumes": {
  "pgdata": {}
 }
}
"""
    )


def test_the_compose_file_of_a_copy_s_tools(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    write(tmp_path, ".phlo/api/tokens", ".phlo/minio/config")
    project = ProjectCopy(tmp_path, held(".phlo/api"))
    write(project.root, ".phlo/api/tokens")
    raw = {
        "services": {
            "minio": {
                "image": "minio:1",
                "ports": ["9000:9000", "9001:9001"],
                "volumes": [
                    volume("lake"),
                    bind(project.root / ".phlo/minio", "/config"),
                    bind(tmp_path / ".phlo/api", "/api"),
                ],
                "networks": {"default": None},
            },
            "built": {"build": "."},
            "other": {"image": "other:1"},
        },
        "volumes": {"lake": {"name": "shop_lake"}},
        "configs": {"roles": {"file": str(tmp_path / ".phlo/api/tokens")}},
    }
    config = tools_config(
        raw,
        name="shop-table-restore",
        keep=["minio", "built"],
        publish=lambda service, port: f"{service} {port}",
        project=project,
    )
    assert (
        told(config, tmp_path)
        == """\
{
 "configs": {
  "roles": {
   "file": "PROJECT/.phlo/backups/.table-restore/.phlo/api/tokens"
  }
 },
 "name": "shop-table-restore",
 "networks": {
  "default": {}
 },
 "secrets": {},
 "services": {
  "built": {
   "image": "shop-built",
   "ports": [],
   "volumes": []
  },
  "minio": {
   "image": "minio:1",
   "ports": [
    "minio 9000:9000",
    "minio 9001:9001"
   ],
   "volumes": [
    {
     "source": "lake",
     "target": "/data",
     "type": "volume"
    },
    {
     "source": "PROJECT/.phlo/backups/.table-restore/.phlo/minio",
     "target": "/config",
     "type": "bind"
    },
    {
     "source": "PROJECT/.phlo/backups/.table-restore/.phlo/api",
     "target": "/api",
     "type": "bind"
    }
   ]
  }
 },
 "volumes": {
  "lake": {}
 }
}
"""
    )


def test_what_the_project_lends_to_a_copy(tmp_path: Path) -> None:
    write(
        tmp_path,
        "models/a.sql",
        "code/shop.egg-info/x",
        "code/a.py",
        "data/kept/one",
        "data/new",
        "home/.cache/x",
        "home/.local/x",
        "home/other",
        ".phlo/certs/ca.pem",
        ".phlo/api/x",
        "phlo.yaml",
    )
    write(tmp_path, ".phlo/a/b/tool/CACHEDIR.TAG", ".phlo/a/b/c/tool/CACHEDIR.TAG")
    for path in tmp_path.rglob("CACHEDIR.TAG"):
        path.write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
    project = ProjectCopy(tmp_path, held("phlo.yaml", "data/kept", "home/kept", ".phlo/api"))
    shown = {one.path.as_posix(): one.writable for one in project.shown()}
    assert (
        told(shown, tmp_path)
        == """\
{
 ".phlo/a/b/tool": true,
 ".phlo/certs": false,
 "code/a.py": false,
 "data/new": false,
 "home/.cache": true,
 "home/other": false,
 "models": false
}
"""
    )


@pytest.mark.parametrize(("free_kb", "enough"), [(3 * 1024**2, True), (3 * 1024**2 - 1, False)])
def test_the_room_a_copy_needs(tmp_path: Path, free_kb: int, enough: bool) -> None:
    said = f"Filesystem 1K-blocks Used Available Use% Mounted\noverlay 9 9 {free_kb} 9% /\n"
    stack: Any = SimpleNamespace(
        run=lambda cmd: said.encode(),
        helper_run_args=lambda: ["docker", "run"],
        model=lambda: SimpleNamespace(services={}),
    )
    if enough:
        table_copy.require_engine_space(stack, 2 * 1024**3)
        return
    with pytest.raises(BackupError, match=r"about 2\.0 GB .* has 3\.0 GB free"):
        table_copy.require_engine_space(stack, 2 * 1024**3)


def test_a_backup_from_before_settings_were_in_it_borrows_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, "phlo.yaml", "semantic/deep/a.yml", ".phlo/.gitignore", ".phlo/api/x")
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    evidence = project_files.backup(tmp_path, [Path(".phlo/api")], tmp_path / "set")
    monkeypatch.setattr(
        table_copy.settings_files, "paths", lambda root: [Path("phlo.yaml"), Path("semantic")]
    )
    project = ProjectCopy(tmp_path, evidence)
    project.unpack(tmp_path / "set", evidence)
    assert sorted(
        path.relative_to(project.root).as_posix()
        for path in project.root.rglob("*")
        if path.is_file()
    ) == [".phlo/.gitignore", ".phlo/api/x", "phlo.yaml", "semantic/deep/a.yml"]
    assert project.holds(Path("phlo.yaml"))
    assert project.root.stat().st_mode & 0o777 == 0o700


def test_volumes_that_do_not_exist_yet_take_no_room() -> None:
    asked = SimpleNamespace(volume_exists=lambda _name: False)
    assert volumes.disk_usage(asked, ["shop_lake"]) == 0


def test_a_volume_that_was_empty_is_emptied_with_the_right_to_write() -> None:
    did: list[tuple[str, str, bool]] = []
    model = StackModel(services={}, volumes={"lake": "shop_lake"})
    docker = SimpleNamespace(
        model=lambda: model,
        volume_exists=lambda name: name == "shop_lake",
        helper=lambda name, script, *, image, read_only: did.append((name, script, read_only)),
    )
    evidence = {
        "volumes": {
            "lake": {"name": "old_lake", "present": False},
            "gone": {"name": "shop_gone", "present": False},
        }
    }
    said: list[str] = []
    restored = volumes.restore(docker, Path("unused"), evidence, said.append)
    assert restored == {"volumes": {"lake": {"tree_sha256": "", "files": 0, "present": False}}}
    assert did == [("shop_lake", "find /volume -mindepth 1 -delete", False)]
    assert said == ["Emptying volume lake"]


@pytest.mark.parametrize(("short", "enough"), [(0, True), (1, False)])
def test_the_room_that_putting_files_back_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, short: int, enough: bool
) -> None:
    project = tmp_path / "shop"
    write(project, "phlo.yaml")
    made = tmp_path / "backup"
    made.mkdir()
    with tarfile.open(made / project_files.ARCHIVE_NAME, "w:gz") as tar:
        tar.add(project / "phlo.yaml", "phlo.yaml")
    size = (project / "phlo.yaml").stat().st_size
    free = size + 64 * 1024**2 - short
    monkeypatch.setattr(
        project_files.shutil, "disk_usage", lambda _path: SimpleNamespace(free=free)
    )
    evidence = {"paths": [{"path": "phlo.yaml", "kind": "file"}]}
    if enough:
        project_files.check_restorable(project, made, evidence)
    else:
        with pytest.raises(BackupError, match="not enough free space"):
            project_files.check_restorable(project, made, evidence)


def test_a_pipe_and_what_an_interrupted_restore_left_are_not_kept(tmp_path: Path) -> None:
    keep = project_files._state(tmp_path)

    def member(name: str, kind: bytes = tarfile.REGTYPE) -> tarfile.TarInfo:
        made = tarfile.TarInfo(name)
        made.type = kind
        return made

    assert keep(member(".phlo/state.db")) is not None
    assert keep(member(".phlo/socket", tarfile.FIFOTYPE)) is None
    assert keep(member(".phlo/state.db.before-restore.tmp")) is None


def test_a_locked_upload_is_kept_until_that_many_days_from_now(tmp_path: Path) -> None:
    kept: list[Any] = []
    client = SimpleNamespace(
        bucket_exists=lambda _name: True,
        get_object_lock_config=lambda _name: SimpleNamespace(mode="GOVERNANCE"),
        fput_object=lambda *_args, retention=None, **_more: kept.append(retention),
        stat_object=lambda *_args, **_more: SimpleNamespace(metadata={}),
    )
    made = tmp_path / "20261202T000000Z-abcdef"
    made.mkdir()
    (made / "manifest.json").write_text(json.dumps({"backup_id": made.name, "files": []}))
    store = remote_store(client, [], object_lock={"mode": "compliance", "days": 7})
    before = datetime.now(UTC)
    store.upload(made)
    assert len(kept) == 1 and kept[0].mode == "COMPLIANCE"
    assert before + timedelta(days=7) <= kept[0].retain_until_date
    assert kept[0].retain_until_date <= datetime.now(UTC) + timedelta(days=7)
