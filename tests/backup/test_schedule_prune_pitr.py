"""Scheduled backups, pruning, online backups and point-in-time recovery, without Docker.

The live round trip (cron run, pruning, an online backup while Trino answers,
and a PITR restore of an Iceberg table) is in the PR's verification notes.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from phlo.backup import capabilities, cron, pitr, prune, recovery, schedule, volumes
from phlo.backup.stack import Mount, ServiceSpec, StackModel, parse_model
from phlo.cli.commands.backup import backup_group
from phlo.config_schema import BackupConfig, BackupRetentionConfig
from phlo.plugins.compose.backup import apply_backup_overlays, enabled_features, pitr_capable
from phlo.plugins.discovery.services import ServiceDefinition

# -- cron ------------------------------------------------------------------------


def _wall(*parts: int) -> datetime:
    """A naive wall-clock time: cron schedules are in host local time."""
    return datetime(*parts, tzinfo=UTC).replace(tzinfo=None)


def test_cron_parses_standard_fields_and_shorthands() -> None:
    schedule_ = cron.parse("0 2 * * *")
    assert schedule_.minutes == {0} and schedule_.hours == {2}
    assert cron.parse("@daily").expression == "0 0 * * *"
    assert cron.parse("*/15 * * * 1-5").weekdays == {1, 2, 3, 4, 5}
    assert cron.parse("0 0 * * 7").weekdays == {0}


@pytest.mark.parametrize(
    "bad", ["", "* * * *", "61 * * * *", "0 2 * * MON", "*/0 * * * *", "0 0 30 2 *"]
)
def test_cron_rejects_what_cron_would_not_run(bad: str) -> None:
    with pytest.raises(cron.CronError):
        cron.parse(bad)


def test_cron_next_and_previous_runs() -> None:
    nightly = cron.parse("30 2 * * *")
    moment = _wall(2026, 12, 8, 12, 0)
    assert nightly.next_after(moment) == _wall(2026, 12, 9, 2, 30)
    assert nightly.previous_at_or_before(moment) == _wall(2026, 12, 8, 2, 30)
    weekly = cron.parse("0 3 * * 0")  # Sundays
    assert weekly.next_after(moment) == _wall(2026, 12, 13, 3, 0)
    monthly = cron.parse("0 0 1 * *")
    assert monthly.next_after(moment) == _wall(2027, 1, 1, 0, 0)
    # Both day fields restricted: either matches, as in classic cron.
    either = cron.parse("0 0 13 * 5")
    assert either.next_after(_wall(2026, 12, 8)) == _wall(2026, 12, 11, 0, 0)


# -- config ------------------------------------------------------------------------


def test_backup_config_is_off_by_default() -> None:
    config = BackupConfig()
    assert config.schedule is None
    assert config.online is False
    assert config.retention is None
    assert config.pitr.enabled is False


def test_backup_config_validates_schedule_retention_and_pitr() -> None:
    config = BackupConfig.model_validate(
        {"schedule": "0  2 * * *", "pitr": True, "retention": {"keep_last": 3}}
    )
    assert config.schedule == "0 2 * * *"
    assert config.pitr.enabled is True
    with pytest.raises(ValidationError):
        BackupConfig.model_validate({"schedule": "nightly"})
    with pytest.raises(ValidationError):
        BackupConfig.model_validate({"retention": {}})
    with pytest.raises(ValidationError):
        BackupConfig.model_validate({"retention": {"keep_last": 0}})


# -- pruning -----------------------------------------------------------------------

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _row(days_ago: float, index: int, readable: bool = True) -> dict[str, Any]:
    created = NOW - timedelta(days=days_ago)
    return {
        "backup_id": created.strftime("%Y%m%dT%H%M%SZ") + f"-{index:06x}",
        "created_at": created.isoformat(),
        "readable": readable,
    }


def test_prune_keeps_newest_n_and_young_sets() -> None:
    rows = [_row(d, i) for i, d in enumerate([0.1, 1, 2, 5, 10, 40])]
    by_last = prune.plan(rows, BackupRetentionConfig(keep_last=2), now=NOW)
    assert list(by_last.keep) == [rows[0]["backup_id"], rows[1]["backup_id"]]
    assert by_last.delete == [r["backup_id"] for r in rows[2:]]
    by_age = prune.plan(rows, BackupRetentionConfig(keep_days=3), now=NOW)
    assert by_age.delete == [r["backup_id"] for r in rows[3:]]
    either = prune.plan(rows, BackupRetentionConfig(keep_last=4, keep_days=3), now=NOW)
    assert either.delete == [r["backup_id"] for r in rows[4:]]


def test_prune_never_deletes_newest_unreadable_or_protected() -> None:
    rows = [_row(50, 1), _row(60, 2, readable=False), _row(70, 3)]
    plan = prune.plan(
        rows,
        BackupRetentionConfig(keep_days=1),
        now=NOW,
        protected={rows[2]["backup_id"]: "upgrade t can roll back to it"},
    )
    assert plan.keep[rows[0]["backup_id"]] == ["newest set"]
    assert plan.keep[rows[1]["backup_id"]] == ["manifest unreadable"]
    assert plan.keep[rows[2]["backup_id"]] == ["upgrade t can roll back to it"]
    assert plan.delete == []


def _write_set(root: Path, backup_id: str, created: datetime, start_wal: str | None) -> None:
    set_dir = root / ".phlo" / "backups" / backup_id
    set_dir.mkdir(parents=True)
    parts: dict[str, Any] = {"project": {"file": "files.tar.gz"}}
    if start_wal:
        parts["pitr"] = {"services": {"postgres": {"start_wal": start_wal, "file": "base.tar"}}}
    files = ["project/files.tar.gz", *(["pitr/base.tar"] if start_wal else [])]
    for name in files:
        (set_dir / name).parent.mkdir()
        (set_dir / name).write_bytes(b"data")
    manifest = {
        "format": "phlo-backup",
        "format_version": 1,
        "containers": False,
        "backup_id": backup_id,
        "created_at": created.isoformat(),
        "parts": parts,
        "files": [
            {"path": name, "size": 4, "sha256": hashlib.sha256(b"data").hexdigest()}
            for name in files
        ],
    }
    (set_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class _ArchiveStack:
    """Just enough stack for WAL cleanup: one archiving postgres."""

    def __init__(self, running: bool = True) -> None:
        self.execs: list[list[str]] = []
        self._running = ["postgres"] if running else []

    def model(self) -> StackModel:
        labels = {
            capabilities.PITR_LABEL: capabilities.PITR_POSTGRES_WAL,
            capabilities.PITR_ARCHIVE_LABEL: "/wal",
        }
        return StackModel({"postgres": ServiceSpec("postgres", "postgres:18", labels=labels)}, {})

    def running_services(self) -> list[str]:
        return self._running

    def exec(self, service: str, command, **_kwargs) -> bytes:
        self.execs.append([service, *command])
        return b""


def test_prune_apply_deletes_sets_and_cleans_wal_before_oldest_kept_base(tmp_path: Path) -> None:
    ids = [
        ("20261208T000000Z-000001", NOW - timedelta(hours=1), "000000020000000000000009"),
        ("20261207T000000Z-000002", NOW - timedelta(days=1), "000000010000000000000005"),
        ("20261206T000000Z-000003", NOW - timedelta(days=2), "000000010000000000000002"),
    ]
    for backup_id, created, wal in ids:
        _write_set(tmp_path, backup_id, created, wal)
    stack = _ArchiveStack()
    planned = prune.prune(tmp_path, BackupRetentionConfig(keep_last=2), apply=False, stack=stack)
    assert planned["local"]["delete"] == [ids[2][0]]
    assert (tmp_path / ".phlo" / "backups" / ids[2][0]).is_dir()
    assert stack.execs == []
    result = prune.prune(tmp_path, BackupRetentionConfig(keep_last=2), apply=True, stack=stack)
    assert result["local"]["deleted"] == [ids[2][0]]
    assert not (tmp_path / ".phlo" / "backups" / ids[2][0]).exists()
    # Oldest kept base starts at segment ...05 (timeline 1); the later timeline's
    # name sorts higher but its position does not matter.
    assert stack.execs == [
        ["postgres", "pg_archivecleanup", "-x", ".gz", "/wal", "000000010000000000000005"]
    ]


def test_prune_skips_wal_cleanup_when_the_service_is_stopped(tmp_path: Path) -> None:
    _write_set(tmp_path, "20261208T000000Z-000001", NOW, "000000010000000000000003")
    result = prune.prune(
        tmp_path, BackupRetentionConfig(keep_last=1), apply=True, stack=_ArchiveStack(False)
    )
    assert result["wal"] == {"postgres": "skipped: the service is not running"}


def test_prune_reports_locked_remote_sets() -> None:
    class Store:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def list_backups(self) -> list[dict[str, Any]]:
            return [{**_row(0, 1), "own": True}, {**_row(9, 2), "own": True}] + [
                {**_row(10, 3), "own": True},
                {**_row(11, 4), "own": False},
            ]

        def delete(self, backup_id: str) -> str | None:
            if backup_id.endswith("000003"):
                return "kept by the bucket: AccessDenied"
            self.deleted.append(backup_id)
            return None

        def missing_files(self, backup_id: str) -> list[str]:
            return []

    store = Store()
    result = prune.prune(
        Path("/nonexistent"),
        BackupRetentionConfig(keep_last=1),
        apply=True,
        store=store,
        stack=_ArchiveStack(),
    )
    assert len(result["remote"]["deleted"]) == 1
    assert list(result["remote"]["locked"].values()) == ["kept by the bucket: AccessDenied"]


def test_a_damaged_set_never_costs_the_last_whole_one(tmp_path: Path) -> None:
    whole, bad = "20261206T000000Z-000001", "20261207T000000Z-000002"
    _write_set(tmp_path, whole, NOW - timedelta(days=2), None)
    _write_set(tmp_path, bad, NOW - timedelta(days=1), None)
    sets = tmp_path / ".phlo" / "backups"
    (sets / bad / "project" / "files.tar.gz").write_bytes(b"cut")

    # Nobody noticed the damage yet: the set is read back before the older one goes.
    result = prune.prune(
        tmp_path, BackupRetentionConfig(keep_last=1), apply=True, stack=_ArchiveStack()
    )

    assert result["local"]["deleted"] == [bad]
    assert (sets / whole).is_dir()

    # When no set is whole, nothing goes: what is left may still be of use.
    (sets / whole / "project" / "files.tar.gz").write_bytes(b"cut")
    _write_set(tmp_path, bad, NOW - timedelta(days=1), None)
    (sets / bad / "project" / "files.tar.gz").write_bytes(b"cut")
    result = prune.prune(
        tmp_path, BackupRetentionConfig(keep_last=1), apply=True, stack=_ArchiveStack()
    )
    assert result["local"]["deleted"] == []


def test_a_copied_set_is_damaged_and_does_not_cost_the_original(tmp_path: Path) -> None:
    old, newest = "20261206T000000Z-000001", "20261207T000000Z-000002"
    _write_set(tmp_path, old, NOW - timedelta(days=2), None)
    _write_set(tmp_path, newest, NOW - timedelta(days=1), None)
    sets = tmp_path / ".phlo" / "backups"
    copy = "20261208T000000Z-000003"
    shutil.copytree(sets / newest, sets / copy)

    result = prune.prune(
        tmp_path, BackupRetentionConfig(keep_last=1), apply=True, stack=_ArchiveStack()
    )

    assert sorted(result["local"]["deleted"]) == [old, copy]
    assert (sets / newest).is_dir()


def test_a_linked_set_that_is_damaged_ends_the_pruning(tmp_path: Path) -> None:
    whole, bad = "20261206T000000Z-000001", "20261207T000000Z-000002"
    _write_set(tmp_path, whole, NOW - timedelta(days=2), None)
    _write_set(tmp_path, bad, NOW - timedelta(days=1), None)
    sets = tmp_path / ".phlo" / "backups"
    # The check of a set that is kept elsewhere is not written down.
    (sets / bad).rename(tmp_path / bad)
    (sets / bad).symlink_to(tmp_path / bad)
    (tmp_path / bad / "project" / "files.tar.gz").write_bytes(b"cut")

    prune.prune(tmp_path, BackupRetentionConfig(keep_last=1), apply=True, stack=_ArchiveStack())

    assert (sets / whole).is_dir()


def test_a_schedule_is_refused_when_its_runs_could_not_open_the_secrets(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nbackup:\n  remote: {endpoint: 'https://s3.example.com', bucket: b}\n"
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    keys = {"BACKUP_REMOTE_ACCESS_KEY": "a", "BACKUP_REMOTE_SECRET_KEY": "b"}

    with pytest.raises(schedule.ScheduleError, match="BACKUP_REMOTE_ACCESS_KEY"):
        schedule.check_environment(tmp_path, {**env, **keys})

    (tmp_path / ".phlo" / "secrets").mkdir(parents=True)
    (tmp_path / ".phlo" / "secrets" / ".env").write_text(
        "".join(f"{name}={value}\n" for name, value in keys.items())
    )
    schedule.check_environment(tmp_path, env)


# -- schedule ------------------------------------------------------------------------


class _Crontab:
    def __init__(self, lines: list[str] | None = None, missing: bool = False) -> None:
        self.text = "\n".join(lines or [])
        self.missing = missing

    def __call__(self, args, **kwargs) -> subprocess.CompletedProcess[str]:
        if args == ["crontab", "-l"]:
            if self.missing:
                return subprocess.CompletedProcess(args, 1, "", "no crontab for user\n")
            return subprocess.CompletedProcess(args, 0, self.text + "\n", "")
        if args == ["crontab", "-"]:
            self.text = kwargs["input"].rstrip("\n")
            self.missing = False
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(args)


def test_install_replaces_only_this_projects_line(tmp_path: Path) -> None:
    other = "0 1 * * * echo other"
    table = _Crontab(missing=True)
    schedule.install(tmp_path, "0 2 * * *", run=table, windows=False)
    table.text = other + "\n" + table.text
    entry = schedule.install(tmp_path, "@hourly", run=table, windows=False)
    lines = table.text.splitlines()
    assert lines[0] == other
    assert len(lines) == 2 and lines[1] == entry.entry
    assert lines[1].startswith("0 * * * * cd ")
    assert (
        schedule.installed_expression(schedule.installed(tmp_path, run=table, windows=False).entry)
        == "0 * * * *"
    )
    assert schedule.remove(tmp_path, run=table, windows=False) is True
    assert table.text == other
    assert schedule.remove(tmp_path, run=table, windows=False) is False


def test_a_crontab_that_cannot_be_read_is_not_replaced(tmp_path: Path) -> None:
    def refused(args, **_: Any) -> subprocess.CompletedProcess[str]:
        assert args == ["crontab", "-l"], "the user's other jobs would be lost"
        return subprocess.CompletedProcess(args, 1, "", "user is not allowed to use cron\n")

    with pytest.raises(schedule.ScheduleError, match="not allowed to use cron"):
        schedule.install(tmp_path, "0 2 * * *", run=refused, windows=False)


def test_schedule_that_cannot_run_is_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = "name: shop\n"
    (tmp_path / "phlo.yaml").write_text(settings, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def no_crontab(*_: Any, **__: Any) -> None:
        raise schedule.ScheduleError("crontab is not installed")

    monkeypatch.setattr(schedule, "install", no_crontab)

    result = CliRunner().invoke(backup_group, ["schedule", "enable"])

    assert result.exit_code != 0
    assert "crontab is not installed" in result.output
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8") == settings


def test_cron_line_escapes_percent_and_passes_engine_environment(tmp_path: Path) -> None:
    project = tmp_path / "50%"
    project.mkdir()
    line = schedule.cron_line(
        project,
        "0 2 * * *",
        {"PATH": "/opt/homebrew/bin:/usr/bin", "DOCKER_HOST": "unix:///x.sock", "HOME": "/h"},
    )
    assert "50\\%" in line and "50%" not in line.replace("50\\%", "")
    assert "PATH=/opt/homebrew/bin:/usr/bin" in line
    assert "DOCKER_HOST=unix:///x.sock" in line
    assert "HOME=" not in line
    assert "-m phlo backup run" in line


@pytest.mark.parametrize(
    ("expression", "tail"),
    [
        ("0 2 * * *", ["/SC", "DAILY", "/ST", "02:00"]),
        ("*/15 * * * *", ["/SC", "MINUTE", "/MO", "15"]),
        ("5 */6 * * *", ["/SC", "HOURLY", "/MO", "6", "/ST", "00:05"]),
        ("30 3 * * 1,3", ["/SC", "WEEKLY", "/D", "MON,WED", "/ST", "03:30"]),
    ],
)
def test_task_scheduler_arguments(tmp_path: Path, expression: str, tail: list[str]) -> None:
    args = schedule.schtasks_args(tmp_path, expression)
    assert args[:3] == ["schtasks", "/Create", "/F"]
    assert args[-len(tail) :] == tail


def test_task_scheduler_refuses_what_it_cannot_express(tmp_path: Path) -> None:
    with pytest.raises(schedule.ScheduleError):
        schedule.schtasks_args(tmp_path, "0 2 1 * *")


def test_health_reports_ok_missed_failed_and_never_run() -> None:
    now = datetime.now(UTC)
    assert schedule.health(None, None)["state"] == "off"
    assert schedule.health("0 * * * *", None, now=now)["state"] == "never_run"
    recent = {
        "status": "success",
        "finished_at": now.isoformat(),
        "last_success_at": now.isoformat(),
    }
    assert schedule.health("0 * * * *", recent, now=now)["state"] == "ok"
    old = (now - timedelta(days=3)).isoformat()
    stale = {"status": "success", "finished_at": old, "last_success_at": old}
    assert schedule.health("0 * * * *", stale, now=now)["state"] == "missed"
    failed = {"status": "failed", "error": "boom", "last_success_at": now.isoformat()}
    assert schedule.health("0 * * * *", failed, now=now)["state"] == "failed"
    skipped = {"status": "skipped", "last_success_at": now.isoformat()}
    assert schedule.health("0 * * * *", skipped, now=now)["state"] == "ok"


def _project(tmp_path: Path, backup: dict[str, Any]) -> Path:
    import yaml

    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo", "backup": backup}))
    return tmp_path


def test_run_job_creates_prunes_and_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.backup import engine

    project = _project(tmp_path, {"online": True, "retention": {"keep_last": 1}})
    calls: dict[str, Any] = {}

    def fake_create(project_dir, *, reason, progress, online, services, tables):
        calls["create"] = {"reason": reason, "online": online}
        return engine.BackupResult(
            "20261208T000000Z-aaaaaa", project_dir, {"mode": "online"}, ("minio is not ready",)
        )

    def fake_prune(project_dir, policy, *, apply, store, progress):
        calls["prune"] = {"keep_last": policy.keep_last, "apply": apply, "store": store}
        return {"local": {"deleted": []}}

    monkeypatch.setattr(engine, "create_backup", fake_create)
    monkeypatch.setattr(
        engine, "verify_backup", lambda path: engine.VerifyResult(path.name, path, True)
    )
    monkeypatch.setattr(prune, "prune", fake_prune)
    record = schedule.run_job(project)
    assert record["status"] == "success"
    assert calls["create"] == {"reason": "scheduled", "online": True}
    assert calls["prune"] == {"keep_last": 1, "apply": True, "store": None}
    saved = schedule.read_last_run(project)
    assert saved["backup_id"] == "20261208T000000Z-aaaaaa"
    assert saved["warnings"] == ["minio is not ready"]
    assert saved["last_success_at"] == saved["finished_at"]


def test_run_job_records_failure_and_skip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.backup import engine

    project = _project(tmp_path, {})
    schedule.write_last_run(
        project, {"status": "success", "finished_at": "2026-12-01T00:00:00+00:00"}
    )

    def busy(*_args, **_kwargs):
        raise engine.BackupBusy("another backup or restore is running")

    monkeypatch.setattr(engine, "create_backup", busy)
    assert schedule.run_job(project)["status"] == "skipped"

    def broken(*_args, **_kwargs):
        raise engine.BackupError("disk full")

    monkeypatch.setattr(engine, "create_backup", broken)
    with pytest.raises(engine.BackupError):
        schedule.run_job(project)
    saved = schedule.read_last_run(project)
    assert saved["status"] == "failed" and saved["error"] == "disk full"
    assert saved["last_success_at"] == "2026-12-01T00:00:00+00:00"


# -- capabilities and online backups -------------------------------------------------


class _ModelStack:
    def __init__(self, project: Path, model: StackModel) -> None:
        self.project_dir = project
        self._model = model

    def model(self) -> StackModel:
        return self._model


def test_parse_model_reads_labels_and_dependencies() -> None:
    model = parse_model(
        {
            "services": {
                "minio": {"labels": {"phlo.backup.online": "true"}, "depends_on": {"setup": {}}},
                "api": {"labels": ["phlo.backup.online=false"]},
            }
        }
    )
    assert capabilities.copies_online(model.services["minio"])
    assert model.services["minio"].depends_on == ("setup",)
    assert not capabilities.copies_online(model.services["api"])


def test_online_backup_pauses_only_undeclared_writers_and_their_dependents(tmp_path: Path) -> None:
    online = {capabilities.ONLINE_LABEL: "true"}
    model = StackModel(
        services={
            "postgres": ServiceSpec("postgres", "pg", (Mount("volume", "pg", "/d", False),)),
            "minio-setup": ServiceSpec("minio-setup", "a", (Mount("volume", "data", "/d", False),)),
            "minio": ServiceSpec(
                "minio",
                "m",
                (Mount("volume", "data", "/d", False),),
                labels=online,
                depends_on=("minio-setup",),
            ),
            "trino": ServiceSpec("trino", "t", depends_on=("minio",)),
            "api": ServiceSpec(
                "api", "a", (Mount("bind", str(tmp_path / ".phlo/state"), "/s", False),)
            ),
            "ui": ServiceSpec("ui", "u", depends_on=("api",)),
            "reader": ServiceSpec(
                "reader", "r", (Mount("bind", str(tmp_path / ".phlo/state"), "/s", True),)
            ),
        },
        volumes={"data": "demo_data", "pg": "demo_pg"},
    )
    stack = _ModelStack(tmp_path, model)
    running = ["api", "minio", "postgres", "reader", "trino", "ui"]
    paused = capabilities.services_to_pause(stack, running, {"data"}, [Path(".phlo/state")])
    # minio-setup is an exited one-shot: it does not stop minio or trino.
    assert paused == ["api", "ui"]


def _tree_digest_by_shell(root: Path) -> tuple[str, int]:
    out = subprocess.run(
        ["sh", "-c", volumes._TREE_DIGEST.replace("/volume", str(root))],
        # The digest runs in a Linux helper container under the C locale; a
        # macOS host's sort collates by locale unless told otherwise.
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return out[0], int(out[1])


@pytest.mark.skipif(os.name == "nt", reason="compares with the POSIX userland digest")
def test_archive_digest_matches_the_in_volume_digest(tmp_path: Path) -> None:
    root = tmp_path / "vol"
    (root / "bucket" / "obj").mkdir(parents=True)
    (root / "bucket" / "obj" / "xl.meta").write_bytes(b"meta")
    (root / "a b.txt").write_bytes(b"space")
    (root / "Z").write_bytes(b"upper")
    (root / "empty").write_bytes(b"")
    os.link(root / "Z", root / "hard")
    archive = tmp_path / "v.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root, arcname=".")
    assert volumes.archive_digest(archive) == _tree_digest_by_shell(root)


# -- compose overlay -----------------------------------------------------------------


def _postgres(command: list[str] | None = None) -> ServiceDefinition:
    compose: dict[str, Any] = {"volumes": ["postgres-data:/var/lib/postgresql"]}
    if command:
        compose["command"] = command
    return ServiceDefinition(
        name="postgres",
        description="db",
        compose=compose,
        backup={
            "pitr": {
                "command_default": ["postgres"],
                "command_args": ["-c", "archive_mode=on"],
                "compose": {
                    "labels": {capabilities.PITR_LABEL: capabilities.PITR_POSTGRES_WAL},
                    "volumes": ["wal:/wal"],
                },
            }
        },
    )


def test_backup_overlay_is_off_unless_phlo_yaml_turns_it_on() -> None:
    services = [_postgres()]
    assert enabled_features({}) == []
    assert apply_backup_overlays(services, {"backup": {"pitr": False}}) is services
    assert enabled_features({"backup": {"pitr": {"enabled": True}}}) == ["pitr"]


def test_backup_overlay_appends_args_after_an_existing_command() -> None:
    plain = apply_backup_overlays([_postgres()], {"backup": {"pitr": True}})[0]
    assert plain.compose["command"] == ["postgres", "-c", "archive_mode=on"]
    assert plain.compose["volumes"] == ["postgres-data:/var/lib/postgresql", "wal:/wal"]
    assert plain.compose["labels"][capabilities.PITR_LABEL] == "postgres-wal"
    with_tls = apply_backup_overlays(
        [_postgres(["postgres", "-c", "ssl=on"])], {"backup": {"pitr": True}}
    )[0]
    assert with_tls.compose["command"] == ["postgres", "-c", "ssl=on", "-c", "archive_mode=on"]
    assert pitr_capable([_postgres(), ServiceDefinition(name="x", description="")]) == ["postgres"]


def test_postgres_package_declares_wal_archiving() -> None:
    import phlo_postgres
    import yaml

    root = Path(phlo_postgres.__file__).parent
    service = yaml.safe_load((root / "service.yaml").read_text())
    overlay = service["backup"]["pitr"]
    labels = overlay["compose"]["labels"]
    archive = labels[capabilities.PITR_ARCHIVE_LABEL]
    assert labels[capabilities.PITR_LABEL] == capabilities.PITR_POSTGRES_WAL
    assert any(
        archive in arg for arg in overlay["command_args"] if arg.startswith("archive_command")
    )
    setup = yaml.safe_load((root / "volume_setup.yaml").read_text())
    assert setup["backup"]["pitr"]["compose"]["volumes"] == overlay["compose"]["volumes"]


# -- point-in-time recovery ------------------------------------------------------------


def test_parse_time_defaults_to_utc() -> None:
    assert pitr.parse_time("2026-12-08T14:30:00").isoformat() == "2026-12-08T14:30:00+00:00"
    assert pitr.parse_time("2026-12-08T14:30:00Z").hour == 14
    assert pitr.parse_time("2026-12-08T15:30:00+01:00").hour == 14
    with pytest.raises(pitr.PitrError):
        pitr.parse_time("yesterday")


def _manifest(finished: str) -> dict[str, Any]:
    return {"parts": {"pitr": {"services": {"postgres": {"finished_at": finished}}}}}


def test_choose_base_picks_newest_base_finished_before_target() -> None:
    sets = [
        ("b3", Path("b3"), _manifest("2026-12-08T12:00:00+00:00")),
        ("b2", Path("b2"), _manifest("2026-12-08T10:00:00+00:00")),
        ("b1", Path("b1"), _manifest("2026-12-07T10:00:00+00:00")),
        ("logical", Path("x"), {"parts": {}}),
    ]
    assert pitr.choose_base(sets, "postgres", pitr.parse_time("2026-12-08T11:00:00Z"))[0] == "b2"
    with pytest.raises(pitr.PitrError, match="oldest base backup"):
        pitr.choose_base(sets, "postgres", pitr.parse_time("2026-12-01T00:00:00Z"))


def test_recovery_settings_and_data_directory() -> None:
    text = pitr.recovery_settings("/wal", "2026-12-08T11:00:00+00:00").decode()
    assert "restore_command = 'test -f /wal/%f.gz && gunzip -c /wal/%f.gz > \"%p\"'" in text
    assert "recovery_target_time = '2026-12-08T11:00:00+00:00'" in text
    assert "recovery_target_action = 'promote'" in text
    assert pitr._relative_data_dir("/var/lib/postgresql/18/docker", "/var/lib/postgresql") == (
        "18/docker"
    )
    with pytest.raises(pitr.PitrError):
        pitr._relative_data_dir("/srv/pg", "/var/lib/postgresql")


def test_backup_label_is_read_from_the_base_tarball(tmp_path: Path) -> None:
    label = b"START WAL LOCATION: 0/2000028 (file 000000010000000000000002)\nSTART TIMELINE: 1\n"
    archive = tmp_path / "base.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("backup_label")
        info.size = len(label)
        tar.addfile(info, io.BytesIO(label))
    text = pitr._backup_label(archive)
    assert pitr._START_WAL.search(text).group(1) == "000000010000000000000002"
    assert text == label.decode()


def test_no_archiving_service_means_no_recovery(tmp_path: Path) -> None:
    stack = _ModelStack(tmp_path, StackModel({"postgres": ServiceSpec("postgres", "pg")}, {}))
    with pytest.raises(pitr.PitrError, match="phlo backup pitr enable"):
        recovery._declared_service(stack, None)


def test_a_computer_without_cron_says_so_before_anyone_fills_in_a_time(tmp_path) -> None:
    def no_crontab(*_args, **_kwargs):
        raise FileNotFoundError("crontab")

    found = schedule.installed(tmp_path, run=no_crontab, windows=False)

    assert found.entry is None
    assert "no cron" in (found.why_not or "")


def test_prune_plan_exact_age_boundary_default_clock_and_reasons() -> None:
    """Pin exact age boundary (< keep_days), default UTC clock, and non-empty keep reasons."""
    now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)
    exact_age = now - timedelta(days=7)
    just_younger = now - timedelta(days=7) + timedelta(seconds=1)
    rows = [
        {"backup_id": "20261227T120000Z-000003", "created_at": now.isoformat(), "readable": True},
        {
            "backup_id": "20261220T120001Z-000002",
            "created_at": just_younger.isoformat(),
            "readable": True,
        },
        {
            "backup_id": "20261220T120000Z-000001",
            "created_at": exact_age.isoformat(),
            "readable": True,
        },
    ]
    pruned = prune.plan(rows, BackupRetentionConfig(keep_last=None, keep_days=7), now=now)
    assert "20261220T120001Z-000002" in pruned.keep
    assert "20261220T120000Z-000001" in pruned.delete
    assert pruned.keep["20261220T120001Z-000002"] == ["younger than 7 days"]

    by_count = prune.plan(rows, BackupRetentionConfig(keep_last=1, keep_days=None), now=now)
    assert by_count.keep["20261227T120000Z-000003"] == ["newest 1"]

    # Default clock must be timezone-aware UTC (subtracting aware created_at must not raise).
    default_now = prune.plan(
        [
            {
                "backup_id": "20261227T120000Z-000001",
                "created_at": datetime.now(UTC).isoformat(),
                "readable": True,
            }
        ],
        BackupRetentionConfig(keep_last=None, keep_days=1),
    )
    assert "20261227T120000Z-000001" in default_now.keep

    only_damaged = prune.plan(
        [
            {
                "backup_id": "20261220T120000Z-000001",
                "created_at": exact_age.isoformat(),
                "readable": True,
                "damaged": True,
            }
        ],
        BackupRetentionConfig(keep_last=1, keep_days=None),
        now=now,
    )
    assert only_damaged.keep["20261220T120000Z-000001"] == ["damaged, but no set is whole"]
