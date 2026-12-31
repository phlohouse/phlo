"""Everything `phlo backup` and `phlo restore` print, compared whole (the engine is faked)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.backup import BackupError
from phlo.cli.commands import backup as commands
from phlo.cli.commands import backup_tables
from phlo.cli.commands.backup import backup_group, restore_cmd

ID = "20261202T215903Z-5216c0"
NEW_ID = "20261203T080000Z-aa11bb"
Shown = Callable[..., str]
pytestmark = pytest.mark.usefixtures("utc")


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    import phlo.backup.checks as checks
    import phlo.backup.engine as backup

    set_dir = tmp_path / ".phlo" / "backups" / ID
    set_dir.mkdir(parents=True)
    state = SimpleNamespace(
        set_dir=set_dir,
        manifest={
            "created_at": "2026-12-02T21:59:51+00:00",
            "parts": {
                "postgres": {"databases": {"phlo": {}, "app": {}}},
                "volumes": {"volumes": {"nessie": {}, "minio-data": {}}},
                "project": {"paths": [{"path": "phlo.yaml"}, {"path": ".phlo/secrets"}]},
            },
        },
        problems=(),
        damaged=set(),
        restarted=(),
        warnings=(),
        created=[],
        restored=[],
        alerts=[],
    )
    monkeypatch.setattr(backup, "resolve_backup", lambda _root, _backup: state.set_dir)
    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: SimpleNamespace(
            ok=not state.problems,
            backup_id=path.name,
            path=path,
            problems=state.problems,
            manifest=state.manifest,
        ),
    )

    def check(_root: Path, path: Path) -> SimpleNamespace:
        bad = path.name in state.damaged
        return SimpleNamespace(
            ok=not bad,
            backup_id=path.name,
            path=path,
            problems=("a.sql: digest differs", "b.sql: missing") if bad else (),
        )

    def create(root: Path, **options: Any) -> SimpleNamespace:
        options["progress"]("Copying")
        state.created.append(
            {key: options.get(key) for key in ("reason", "target", "online", "space_check")}
        )
        return SimpleNamespace(
            backup_id=NEW_ID,
            path=options.get("target") or root / ".phlo" / "backups" / NEW_ID,
            manifest={"mode": "online", "paused_services": ["nessie"]},
            warnings=("dagster did not become ready",),
        )

    def restore(_root: Path, path: Path, **options: Any) -> SimpleNamespace:
        options["progress"]("Putting it back")
        state.restored.append((options["confirm"], options["restart"], options["services"]))
        return SimpleNamespace(
            backup_id=path.name,
            restarted=state.restarted,
            evidence={"rows": 3},
            warnings=state.warnings,
        )

    monkeypatch.setattr(checks, "check_backup", check)
    monkeypatch.setattr(backup, "create_backup", create)
    monkeypatch.setattr(backup, "restore_backup", restore)
    monkeypatch.setattr(commands, "_services", lambda: None)
    monkeypatch.setattr(
        commands, "_alert_backup_failed", lambda error, **how: state.alerts.append((error, how))
    )
    return state


def store(**methods: Any) -> SimpleNamespace:
    config = SimpleNamespace(endpoint="https://s3.example", bucket="safe")
    return SimpleNamespace(config=config, prefix="shop", **methods)


def test_create(shown: Shown, engine: SimpleNamespace) -> None:
    assert (
        shown(backup_group, "create")
        == """\
[0]
Making a backup
✓ Backup 20261203T080000Z-aa11bb is made

  Folder   PROJECT/.phlo/backups/20261203T080000Z-aa11bb

  phlo restore 20261203T080000Z-aa11bb   bring it back
  phlo backup list                       see every backup
"""
    )


def test_create_as_json(shown: Shown, engine: SimpleNamespace) -> None:
    assert (
        shown(backup_group, "create", "--online", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
warnings = ["dagster did not become ready", "Copying", "Checking the backup"]
data.backup_id = "20261203T080000Z-aa11bb"
data.mode = "online"
data.path = "PROJECT/.phlo/backups/20261203T080000Z-aa11bb"
data.paused_services = ["nessie"]
"""
    )


def test_create_elsewhere_names_the_path_to_restore(
    shown: Shown, engine: SimpleNamespace, tmp_path: Path
) -> None:
    said = shown(
        backup_group, "create", "--target", f"{tmp_path}/my sets/one", "--skip-space-check"
    )
    assert "  phlo restore 'PROJECT/my sets/one' " in said
    assert engine.created == [
        {
            "reason": "manual",
            "target": tmp_path / "my sets" / "one",
            "online": False,
            "space_check": False,
        }
    ]


def test_create_and_upload(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.backup import remote

    uploaded = []
    bucket = store(upload=lambda path: uploaded.append(path.name) or ["not locked"])
    monkeypatch.setattr(remote, "configured_store", lambda _root, **_options: bucket)
    assert (
        shown(backup_group, "create")
        == """\
[0]
Making a backup
✓ Backup 20261203T080000Z-aa11bb is made

  Folder   PROJECT/.phlo/backups/20261203T080000Z-aa11bb
  Copy     https://s3.example/safe/shop/20261203T080000Z-aa11bb

  phlo restore 20261203T080000Z-aa11bb   bring it back
  phlo backup list                       see every backup
"""
    )
    said = shown(backup_group, "create", "--json")
    assert '"location": "https://s3.example/safe/shop/' + NEW_ID in said
    assert '"not locked"' in said
    assert uploaded == [NEW_ID, NEW_ID]
    said = shown(backup_group, "create", "--no-upload")
    assert "  phlo restore " in said and "  Copy " not in said
    assert len(uploaded) == 2


def test_create_whose_upload_fails(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.backup import remote

    def upload(_path: Path) -> None:
        raise remote.RemoteError("no such bucket")

    bucket = store(upload=upload)
    monkeypatch.setattr(remote, "configured_store", lambda _root, **_options: bucket)
    assert (
        shown(backup_group, "create")
        == """\
[1]
Making a backup
  ✗ Checking the backup
!
! ✗ The backup was created at PROJECT/.phlo/backups/20261203T080000Z-aa11bb but the upload failed: no such bucket
!   Fix the cause, then upload it with: phlo backup push 20261203T080000Z-aa11bb
"""
    )
    assert len(engine.alerts) == 1 and "no such bucket" in engine.alerts[0][0]


def test_create_that_wrote_a_damaged_set(shown: Shown, engine: SimpleNamespace) -> None:
    engine.damaged = {NEW_ID}
    assert (
        shown(backup_group, "create")
        == """\
[1]
Making a backup
  ✗ Checking the backup
!
! ✗ The backup was written but is damaged:
!     a.sql: digest differs
!     b.sql: missing
"""
    )
    assert engine.alerts == [("a.sql: digest differs\n  b.sql: missing", {})]


def test_create_that_fails(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import phlo.backup.engine as backup

    def refuse(*_args: Any, **_options: Any) -> None:
        raise BackupError("the disk is full")

    monkeypatch.setattr(backup, "create_backup", refuse)
    assert (
        shown(backup_group, "create")
        == """\
[1]
Making a backup
! ✗ The disk is full
"""
    )
    assert engine.alerts == [("the disk is full", {})]


def test_push(shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    uploaded = []
    bucket = store(upload=lambda path: uploaded.append(path) or ["not locked"])
    monkeypatch.setattr(commands, "_remote_store", lambda: bucket)
    assert (
        shown(backup_group, "push", ID)
        == """\
[0]
Uploading 20261202T215903Z-5216c0
✓ Backup 20261202T215903Z-5216c0 is uploaded

  Bucket   safe/shop
"""
    )
    assert (
        shown(backup_group, "push", ID, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.backup_id = "20261202T215903Z-5216c0"
data.warnings = ["not locked"]
"""
    )
    engine.problems = ("a.sql: digest differs", "b.sql: missing")
    assert (
        shown(backup_group, "push", ID)
        == """\
[1]
Uploading 20261202T215903Z-5216c0
! ✗ The backup failed verification:
!     a.sql: digest differs
!     b.sql: missing
"""
    )
    assert uploaded == [engine.set_dir, engine.set_dir]


ROWS = [
    {
        "backup_id": NEW_ID,
        "readable": True,
        "created_at": "2026-12-03T08:00:00+00:00",
        "phlo_version": "0.21.0",
        "size_bytes": 1536,
        "reason": "nightly",
    },
    {"backup_id": "torn", "readable": False},
    {"backup_id": ID, "readable": True, "own": False, "project": "till", "size_bytes": 1023},
    {"backup_id": "nameless", "readable": True, "own": False, "size_bytes": None},
]


def test_list(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.backup.engine as backup

    monkeypatch.setattr(backup, "list_backups", lambda _root: ROWS)
    monkeypatch.setattr(commands, "_remote_store", lambda: store(list_backups=lambda: ROWS[:1]))
    assert (
        shown(backup_group, "list")
        == """\
[0]
Backup                   Made              phlo    Size    Project  Why
20261203T080000Z-aa11bb  2026-12-03 08:00  0.21.0  1.5 KB  -        nightly
torn                     -                 -       -       -        its manifest cannot be read
20261202T215903Z-5216c0  -                 ?       1023 B  till     -
nameless                 -                 ?       0 B     ?        -

  phlo restore <backup>   bring one back
"""
    )
    assert (
        shown(backup_group, "list", "--remote")
        == """\
[0]
Backup                   Made              phlo    Size    Why
20261203T080000Z-aa11bb  2026-12-03 08:00  0.21.0  1.5 KB  nightly

  phlo restore <backup>   bring one back
"""
    )
    assert (
        shown(backup_group, "list", "--remote", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.backups = [{"backup_id": "20261203T080000Z-aa11bb", "created_at": "2026-12-03T08:00:00+00:00", "phlo_version": "0.21.0", "readable": true, "reason": "nightly", "size_bytes": 1536}]
"""
    )


def test_list_of_a_bucket_that_does_not_answer(
    shown: Shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(commands, "_remote_store", lambda: store(list_backups=refuse))
    assert (
        shown(backup_group, "list", "--remote")
        == """\
[1]
! ✗ connection refused
"""
    )


@pytest.mark.parametrize(
    ("num", "said"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KB"),
        (1024**2 - 1, "1024.0 KB"),
        (1024**2, "1.0 MB"),
        (1024**3, "1.0 GB"),
        (1024**4, "1.0 TB"),
        (2048 * 1024**4, "2048.0 TB"),
    ],
)
def test_sizes(num: int, said: str) -> None:
    assert commands._size(num) == said


def overview(**changes: Any) -> dict[str, Any]:
    return {
        "backups": [],
        "schedule": {"schedule": None, "state": "off"},
        "remote": None,
        **changes,
    }


def test_status_of_a_project_with_nothing(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("phlo.backup.overview.overview", lambda _root: overview())
    assert (
        shown(backup_group, "status")
        == """\
[0]
Backups

  Newest     none yet
  Schedule   none
  Copies     none away from this machine

  phlo backup create            make one now
  phlo backup schedule enable   make them on a schedule
  phlo backup remote on         keep copies in a bucket
"""
    )
    assert (
        shown(backup_group, "status", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.remote = null
data.schedule = {"schedule": null, "state": "off"}
"""
    )


@pytest.mark.parametrize(
    ("checked", "said"),
    [(None, "not checked"), ({"ok": True}, "checked, and whole"), ({"ok": False}, "damaged")],
)
def test_status(
    shown: Shown, monkeypatch: pytest.MonkeyPatch, checked: dict[str, bool] | None, said: str
) -> None:
    report = overview(
        backups=[
            {"backup_id": "torn", "readable": False},
            {"backup_id": NEW_ID, "readable": True, "created_at": "Thursday", "checked": checked},
            {"backup_id": ID, "readable": True, "created_at": "Wednesday", "checked": None},
        ],
        schedule={"schedule": "0 2 * * *", "state": "on"},
        remote={"bucket": "safe", "endpoint": "https://s3.example"},
    )
    monkeypatch.setattr("phlo.backup.overview.overview", lambda _root: report)
    assert shown(backup_group, "status") == (
        f"[0]\nBackups\n\n  Newest     Thursday ({NEW_ID}), {said}\n"
        "  Oldest     Wednesday, 2 in all\n"
        "  Schedule   0 2 * * *, on\n  Copies     safe at https://s3.example\n"
    )


def test_verify(shown: Shown, engine: SimpleNamespace) -> None:
    assert (
        shown(backup_group, "verify", ID)
        == """\
[0]
Checking 20261202T215903Z-5216c0
✓ Backup 20261202T215903Z-5216c0 is complete and intact
"""
    )
    assert (
        shown(backup_group, "verify", ID, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.backup_id = "20261202T215903Z-5216c0"
data.ok = true
data.path = "PROJECT/.phlo/backups/20261202T215903Z-5216c0"
"""
    )
    engine.damaged = {ID}
    assert (
        shown(backup_group, "verify", ID)
        == """\
[1]
Checking 20261202T215903Z-5216c0
! ✗ Backup 20261202T215903Z-5216c0 is not whole
!
!   Problems   a.sql: digest differs
!              b.sql: missing
"""
    )
    assert (
        shown(backup_group, "verify", ID, "--json")
        == """\
[1]
errors = ["a.sql: digest differs", "b.sql: missing"]
exit_code = 1
reason_code = "backup_invalid"
status = "error"
data.backup_id = "20261202T215903Z-5216c0"
data.ok = false
data.path = "PROJECT/.phlo/backups/20261202T215903Z-5216c0"
data.problems = ["a.sql: digest differs", "b.sql: missing"]
"""
    )


def test_verify_takes_a_remote_set(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(commands, "_fetch_remote", lambda backup: tmp_path / f"fetched-{backup}")
    assert "Backup fetched-x is complete" in shown(backup_group, "verify", "x", "--remote")
    assert f"Backup {ID} is complete" in shown(backup_group, "verify", "x")


@pytest.mark.parametrize(
    ("record", "said"),
    [
        (
            {"status": "skipped", "error": "another one is running"},
            """\
Making the scheduled backup
! The backup was left out

  Why   another one is running
""",
        ),
        (
            {"status": "success", "backup_id": ID, "mode": "online"},
            f"Making the scheduled backup\n✓ Scheduled backup {ID} is made\n\n  Kind   online\n",
        ),
        (
            {
                "status": "success",
                "backup_id": ID,
                "mode": "offline",
                "prune": {"local": {"deleted": ["a", "b"]}},
            },
            f"Making the scheduled backup\n✓ Scheduled backup {ID} is made\n\n"
            "  Kind               offline\n  Deleted old ones   a, b\n",
        ),
    ],
)
def test_run(
    shown: Shown,
    engine: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    record: dict[str, Any],
    said: str,
) -> None:
    monkeypatch.setattr("phlo.backup.schedule.run_job", lambda _root, **_options: record)
    assert shown(backup_group, "run") == "[0]\n" + said
    assert not engine.alerts


def test_run_as_json(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = {"status": "skipped", "error": "busy", "warnings": ["slow disk"]}
    monkeypatch.setattr("phlo.backup.schedule.run_job", lambda _root, **_options: record)
    assert (
        shown(backup_group, "run", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "skipped"
warnings = ["slow disk"]
data.error = "busy"
data.status = "skipped"
data.warnings = ["slow disk"]
"""
    )


def test_run_that_fails_sends_an_alert(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any, **_options: Any) -> None:
        raise RuntimeError("the disk is full")

    monkeypatch.setattr("phlo.backup.schedule.run_job", refuse)
    assert (
        shown(backup_group, "run")
        == """\
[1]
Making the scheduled backup
! ✗ The disk is full
"""
    )
    command = "Scheduled backup (phlo backup run)"
    assert engine.alerts == [("the disk is full", {"command": command})]


@pytest.fixture
def pruning(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    asked: list[dict[str, Any]] = []

    def prune(_root: Path, policy: Any, *, apply: bool, store: Any, progress: Any) -> dict:
        asked.append({**policy.model_dump(), "apply": apply, "store": store is not None})
        section = {"keep": {"c": ["newest", "7 days"]}, "delete": ["a"]}
        far = {"keep": {}, "delete": ["a", "b"], "locked": {"b": "until May"}}
        return {
            "local": section,
            "remote": far if store else None,
            "wal": {"postgres": "3 segments"},
        }

    monkeypatch.setattr("phlo.backup.prune.prune", prune)
    monkeypatch.setattr(commands, "_remote_store", store)
    return asked


def test_prune(shown: Shown, pruning: list[dict[str, Any]]) -> None:
    assert (
        shown(backup_group, "prune", "--keep-last", "7")
        == """\
[0]
Backup  Where  What      Why
c       local  stays     newest; 7 days
a       local  would go  -

  WAL archive of postgres   3 segments

Nothing was deleted: this only looked.

  phlo backup prune --apply   delete them
"""
    )
    assert (
        shown(backup_group, "prune", "--keep-days", "1", "--remote", "--apply")
        == """\
[0]
Backup  Where   What     Why
c       local   stays    newest; 7 days
a       local   deleted  -
a       remote  deleted  -
b       remote  locked   -

  WAL archive of postgres   3 segments

✓ 2 backups deleted
"""
    )
    assert (
        shown(backup_group, "prune", "--keep-last", "7", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "planned"
data.local = {"delete": ["a"], "keep": {"c": ["newest", "7 days"]}}
data.remote = null
data.wal = {"postgres": "3 segments"}
"""
    )
    assert 'status = "success"' in shown(
        backup_group, "prune", "--keep-last", "7", "--apply", "--json"
    )
    assert pruning[:2] == [
        {"keep_last": 7, "keep_days": None, "remote": False, "apply": False, "store": False},
        {"keep_last": None, "keep_days": 1, "remote": True, "apply": True, "store": True},
    ]


def test_prune_without_a_policy(shown: Shown, pruning: list[dict[str, Any]]) -> None:
    assert (
        shown(backup_group, "prune")
        == """\
[1]
! ✗ No retention policy: set backup.retention in phlo.yaml (for example {keep_last: 7, keep_days: 30}) or pass --keep-last/--keep-days
"""
    )
    assert pruning == []


def test_prune_follows_phlo_yaml_and_options_keep_its_bucket(
    shown: Shown, pruning: list[dict[str, Any]], tmp_path: Path
) -> None:
    kept = "name: shop\nbackup:\n  retention: {keep_last: 3, remote: true}\n"
    (tmp_path / "phlo.yaml").write_text(kept)
    shown(backup_group, "prune")
    shown(backup_group, "prune", "--keep-days", "9")
    assert [(one["keep_last"], one["keep_days"], one["store"]) for one in pruning] == [
        (3, None, True),
        (None, 9, True),
    ]


def test_restore_previews(shown: Shown, engine: SimpleNamespace) -> None:
    assert (
        shown(restore_cmd, ID)
        == """\
[0]
Backup 20261202T215903Z-5216c0  from 2026-12-02 21:59, intact
Bringing it back stops every service and replaces, in this project:

  Databases   app, phlo
  Volumes     minio-data, nessie
  Files       phlo.yaml, .phlo/secrets

  phlo restore 20261202T215903Z-5216c0 --confirm 20261202T215903Z-5216c0   go ahead
"""
    )
    assert (
        shown(restore_cmd, ID, "--keep-current", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "planned"
data.backup_id = "20261202T215903Z-5216c0"
data.confirm_with = "phlo restore 20261202T215903Z-5216c0 --confirm 20261202T215903Z-5216c0 --keep-current"
data.created_at = "2026-12-02T21:59:51+00:00"
data.databases = ["app", "phlo"]
data.project_paths = ["phlo.yaml", ".phlo/secrets"]
data.volumes = ["minio-data", "nessie"]
"""
    )
    assert engine.restored == []


def test_restore_previews_a_project_without_containers(
    shown: Shown, engine: SimpleNamespace
) -> None:
    engine.manifest["containers"] = False
    assert (
        shown(restore_cmd, ID)
        == """\
[0]
Backup 20261202T215903Z-5216c0  from 2026-12-02 21:59, intact
Bringing it back stops every service and replaces, in this project:

  Files   phlo.yaml, .phlo/secrets

  phlo restore 20261202T215903Z-5216c0 --confirm 20261202T215903Z-5216c0   go ahead
"""
    )


def test_restore_previews_a_set_without_volumes(shown: Shown, engine: SimpleNamespace) -> None:
    engine.manifest["parts"]["volumes"] = None
    assert "  Volumes     none\n" in shown(restore_cmd, ID)


def test_restore_refuses_a_damaged_set(shown: Shown, engine: SimpleNamespace) -> None:
    engine.problems = ("a.sql: digest differs", "b.sql: missing")
    assert (
        shown(restore_cmd, ID)
        == """\
[1]
! ✗ The backup failed verification:
!     a.sql: digest differs
!     b.sql: missing
"""
    )


def test_restore(shown: Shown, engine: SimpleNamespace) -> None:
    assert (
        shown(restore_cmd, ID, "--confirm", ID)
        == """\
[0]
Restoring 20261202T215903Z-5216c0
✓ Backup 20261202T215903Z-5216c0 is back

  Checked    row counts and content digests match
  Services   stopped

  phlo services start   start them
"""
    )
    engine.restarted = ("postgres",)
    engine.warnings = ("nessie is slow",)
    assert (
        shown(restore_cmd, ID, "--confirm", ID, "--keep-current")
        == """\
[0]
Restoring 20261202T215903Z-5216c0
✓ Backup 20261202T215903Z-5216c0 is back

  Checked          row counts and content digests match
  What was there   in backup 20261203T080000Z-aa11bb
"""
    )
    assert (
        shown(restore_cmd, ID, "--confirm", ID, "--no-restart", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
warnings = ["nessie is slow", "Putting it back"]
data.backup_id = "20261202T215903Z-5216c0"
data.evidence = {"rows": 3}
data.kept_backup_id = null
data.restarted = ["postgres"]
"""
    )
    assert engine.restored == [(ID, True, None), (ID, True, None), (ID, False, None)]
    assert [one["reason"] for one in engine.created] == [f"before going back to {ID}"]


def test_restore_without_containers(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(commands, "_services", object)
    assert "  Checked    every file is back\n" in shown(restore_cmd, ID, "--confirm", ID)


def test_restore_replaces_nothing_unless_what_is_there_could_be_kept(
    shown: Shown, engine: SimpleNamespace
) -> None:
    assert (
        shown(restore_cmd, ID, "--confirm", "other", "--keep-current")
        == """\
[1]
Restoring 20261202T215903Z-5216c0
! ✗ Confirm with the backup id 20261202T215903Z-5216c0
"""
    )
    assert engine.created == []
    engine.damaged = {ID}
    assert (
        shown(restore_cmd, ID, "--confirm", ID, "--keep-current")
        == """\
[1]
Restoring 20261202T215903Z-5216c0
! ✗ The backup is damaged and was not restored:
!     a.sql: digest differs
!     b.sql: missing
"""
    )
    assert engine.created == []
    engine.damaged = {NEW_ID}
    assert (
        shown(restore_cmd, ID, "--confirm", ID, "--keep-current")
        == """\
[1]
Restoring 20261202T215903Z-5216c0
  ✗ Copying
!
! ✗ The backup of what is there now is damaged, so nothing was restored:
!     a.sql: digest differs
!     b.sql: missing
"""
    )
    assert engine.restored == []


@pytest.mark.parametrize(
    ("options", "said"),
    [
        ((), "Name the BACKUP to restore, or pass --to TIME"),
        ((ID, "--to", "2026-12-02"), "--to picks its own base backup"),
        (("--remote", "--to", "2026-12-02"), "--to picks its own base backup"),
        (("--keep-current", "--to", "2026-12-02"), "--to picks its own base backup"),
        (("--table", "raw.a", "--to", "2026-12-02"), "leave out --to and --no-restart"),
    ],
)
def test_restore_refuses_what_does_not_go_together(
    shown: Shown, engine: SimpleNamespace, options: tuple[str, ...], said: str
) -> None:
    assert said in shown(restore_cmd, *options)
    assert not engine.restored


@pytest.fixture
def one_table(engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    from phlo.backup import tables

    state = SimpleNamespace(rows={}, tables=[], asked=[], known=lambda _names: None)
    monkeypatch.setattr(backup_tables, "_open_beside", lambda _root: (object(), True))
    monkeypatch.setattr(tables, "read_set", lambda *_args, **_options: engine.manifest)
    monkeypatch.setattr(tables, "check_known", lambda _set, _made, names: state.known(names))
    monkeypatch.setattr(tables, "check_targets", lambda *_args: {"rows": state.rows})

    def restore(_root: Path, _set: Path, names: list[str], *_args: Any, **options: Any) -> Any:
        state.asked.append((names, options["as_name"]))
        return SimpleNamespace(
            backup_id=ID,
            created_at="2026-12-02T21:59:51+00:00",
            tables=state.tables,
            failed=[table for table in state.tables if table["state"] == "failed"],
        )

    monkeypatch.setattr(tables, "restore_tables", restore)
    return state


COPIED = {"table_name": "raw.a", "state": "copied", "target_rows": 1}
COPIED_TOO = {"table_name": "raw.b", "state": "copied", "target_rows": 2}
FAILED = {"table_name": "raw.c", "state": "failed", "message": "no such column"}


def test_restore_of_tables_previews(shown: Shown, one_table: SimpleNamespace) -> None:
    one_table.rows = {"raw.a": 1, "raw.b": 0, "raw.c": None}
    three = ("--table", "raw.a", "--table", "raw.b", "--table", "raw.c", "--table", "raw.a")
    assert (
        shown(restore_cmd, ID, *three)
        == """\
[0]
Backup 20261202T215903Z-5216c0  from 2026-12-02 21:59, intact
Everything keeps running. Of this project, only this changes:

  raw.a   is replaced; it has 1 row now
  raw.b   is replaced; it has 0 rows now
  raw.c   comes back; it is not there now

  phlo restore 20261202T215903Z-5216c0 --table raw.a --table raw.b --table raw.c --confirm 20261202T215903Z-5216c0   go ahead
"""
    )
    one_table.rows = {"raw.z": None}
    renamed = ("--table", "raw.a", "--as", "raw.z", "--keep-current")
    assert (
        shown(restore_cmd, ID, *renamed)
        == """\
[0]
Backup 20261202T215903Z-5216c0  from 2026-12-02 21:59, intact
Everything keeps running. Of this project, only this changes:

  raw.z   is made, with the rows raw.a had then

  phlo restore 20261202T215903Z-5216c0 --table raw.a --as raw.z --confirm 20261202T215903Z-5216c0 --keep-current   go ahead
"""
    )
    assert (
        shown(restore_cmd, ID, *renamed, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "planned"
data.as = "raw.z"
data.backup_id = "20261202T215903Z-5216c0"
data.confirm_with = "phlo restore 20261202T215903Z-5216c0 --table raw.a --as raw.z --confirm 20261202T215903Z-5216c0 --keep-current"
data.created_at = "2026-12-02T21:59:51+00:00"
data.rows_now = {"raw.z": null}
data.tables = ["raw.a"]
"""
    )
    assert one_table.asked == []


def test_restore_of_tables(shown: Shown, one_table: SimpleNamespace) -> None:
    one_table.tables = [COPIED, COPIED_TOO, FAILED]
    names = ("--table", "raw.a", "--table", "raw.b", "--table", "raw.c", "--confirm", ID)
    assert (
        shown(restore_cmd, ID, *names, "--keep-current")
        == """\
[1]
Restoring 20261202T215903Z-5216c0
✓ 2 tables back from the backup

  raw.a            as it was at 2026-12-02 21:59, with 1 row
  raw.b            as it was at 2026-12-02 21:59, with 2 rows
  Checked          every column matches the backup
  What was there   in backup 20261203T080000Z-aa11bb
  Loaded since     gone, though those loads still count as done: phlo backfill, or phlo run --full-refresh, loads them again

  phlo backfill   load again what came after it
! ✗ Not every table is back
!
!   Not restored   raw.c: no such column
"""
    )
    assert (
        shown(restore_cmd, ID, *names, "--json")
        == """\
[1]
errors = ["raw.c: no such column"]
exit_code = 1
reason_code = "operation_failed"
status = "error"
data.backup_id = "20261202T215903Z-5216c0"
data.created_at = "2026-12-02T21:59:51+00:00"
data.kept_backup_id = null
data.tables = [{"state": "copied", "table_name": "raw.a", "target_rows": 1}, {"state": "copied", "table_name": "raw.b", "target_rows": 2}, {"message": "no such column", "state": "failed", "table_name": "raw.c"}]
"""
    )
    one_table.tables = [FAILED]
    assert (
        shown(restore_cmd, ID, "--table", "raw.c", "--confirm", ID)
        == """\
[1]
Restoring 20261202T215903Z-5216c0
! ✗ Not every table is back
!
!   Not restored   raw.c: no such column
"""
    )
    one_table.tables = [{**COPIED, "table_name": "raw.z"}]
    assert (
        shown(restore_cmd, ID, "--table", "raw.a", "--as", "raw.z", "--confirm", ID)
        == """\
[0]
Restoring 20261202T215903Z-5216c0
✓ 1 table back from the backup

  raw.z     what raw.a was at 2026-12-02 21:59, with 1 row
  Checked   every column matches the backup
"""
    )
    assert one_table.asked[-1] == (["raw.a"], "raw.z")


def test_restore_of_tables_refuses(shown: Shown, one_table: SimpleNamespace) -> None:
    assert f"! ✗ Confirm with the backup id {ID}\n" in shown(
        restore_cmd, ID, "--table", "raw.a", "--confirm", "other"
    )
    two = ("--table", "raw.a", "--table", "raw.b", "--as", "raw.c")
    assert "so pass one --table with it\n" in shown(restore_cmd, ID, *two)
    assert one_table.asked == []


@pytest.mark.parametrize("names", [["raw.a", "raw.b"], []])
def test_tables_of_a_backup(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, names: list[str]
) -> None:
    monkeypatch.setattr("phlo.backup.tables.list_tables", lambda *_args, **_options: names)
    listed = """\
Table
raw.a
raw.b

  phlo restore latest --table <table>   bring one back
"""
    assert shown(backup_group, "tables", "latest") == "[0]\n" + (
        listed if names else "It has no tables.\n"
    )
    said = shown(backup_group, "tables", "latest", "--json")
    assert f'data.backup_id = "{ID}"' in said and "Bring one back" not in said


@pytest.fixture
def scheduler(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    from phlo.backup import schedule

    state = SimpleNamespace(installed=[], set=[], removals=0, removed=True)

    def remove(_root: Path) -> bool:
        state.removals += 1
        return state.removed

    def install(_root: Path, expression: str) -> schedule.Installed:
        state.installed.append(expression)
        return schedule.Installed("cron", f"{expression} phlo backup run")

    monkeypatch.setattr(schedule, "check_environment", lambda _root: None)
    monkeypatch.setattr(schedule, "install", install)
    monkeypatch.setattr(schedule, "remove", remove)
    monkeypatch.setattr(
        commands, "set_backup_setting", lambda name, value: state.set.append((name, value))
    )
    return state


def on_a_machine(root: Path, backup: str = "") -> None:
    host = "host: {provider: fly, name: shed, region: cdg, size: shared-cpu-1x}\ntimezone: Europe/Paris\n"
    (root / "phlo.yaml").write_text("name: shop\n" + host + backup)


def test_schedule_enable(shown: Shown, scheduler: SimpleNamespace) -> None:
    assert (
        shown(backup_group, "schedule", "enable")
        == """\
[0]
✓ Backups are made on a schedule

  When   0 2 * * *, host local time
  By     cron
  Kept   every one: no backup.retention is set, such as {keep_last: 7, keep_days: 30}

  phlo backup schedule status   see how the last one went
"""
    )
    daily = ("--cron", "30 4 * * *", "--keep-days", "9")
    assert (
        shown(backup_group, "schedule", "enable", *daily)
        == """\
[0]
✓ Backups are made on a schedule

  When   30 4 * * *, host local time
  By     cron

  phlo backup schedule status   see how the last one went
"""
    )
    assert (
        shown(backup_group, "schedule", "enable", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.entry = "0 2 * * * phlo backup run"
data.schedule = "0 2 * * *"
data.scheduler = "cron"
"""
    )
    assert scheduler.installed == ["0 2 * * *", "30 4 * * *", "0 2 * * *"]
    assert scheduler.set[:3] == [
        ("schedule", "0 2 * * *"),
        ("schedule", "30 4 * * *"),
        ("retention", {"keep_days": 9}),
    ]


def test_schedule_enable_keeps_the_rest_of_phlo_yaml(
    shown: Shown, scheduler: SimpleNamespace, tmp_path: Path
) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nbackup:\n  schedule: 5 5 * * *\n  retention: {keep_last: 3}\n"
    )
    said = shown(backup_group, "schedule", "enable", "--keep-days", "9")
    assert "No backup.retention" not in said
    assert scheduler.set == [
        ("schedule", "5 5 * * *"),
        ("retention", {"keep_last": 3, "remote": False, "keep_days": 9}),
    ]


def test_schedule_on_a_machine(shown: Shown, scheduler: SimpleNamespace, tmp_path: Path) -> None:
    on_a_machine(tmp_path, "backup: {schedule: 5 5 * * *}\n")
    assert (
        shown(backup_group, "schedule", "enable")
        == """\
[0]
✓ Backups are made on a schedule

  When   5 5 * * *, Europe/Paris time
  By     the machine shed
  Kept   every one: no backup.retention is set, such as {keep_last: 7, keep_days: 30}

  phlo deploy HEAD              tell the machine, once phlo.yaml is committed
  phlo backup schedule status   see how the last one went
"""
    )
    assert (scheduler.installed, scheduler.removals) == ([], 1)
    scheduler.removed = False
    assert (
        shown(backup_group, "schedule", "disable")
        == """\
[0]
✓ The backup schedule is off

  Still   shed makes them until it has this setting

  phlo deploy HEAD   tell the machine, once phlo.yaml is committed
"""
    )


def test_schedule_disable(shown: Shown, scheduler: SimpleNamespace) -> None:
    assert (
        shown(backup_group, "schedule", "disable")
        == """\
[0]
✓ The backup schedule is off
"""
    )
    assert scheduler.set == [("schedule", None)]
    scheduler.removed = False
    nothing = """\
[0]
✓ Nothing changed: there was no schedule
"""
    assert shown(backup_group, "schedule", "disable") == nothing
    assert "data.removed = false" in shown(backup_group, "schedule", "disable", "--json")


def timed(**changes: Any) -> dict[str, Any]:
    return {
        "state": "ok",
        "installed": True,
        "schedule": "0 2 * * *",
        "scheduler": "cron",
        "next_run": "tomorrow",
        "why_not": None,
        **changes,
    }


def test_schedule_status(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    report = timed()
    monkeypatch.setattr("phlo.backup.overview.schedule_report", lambda *_args: report)
    assert (
        shown(backup_group, "schedule", "status")
        == """\
[0]
✓ Backups are ok

  When   0 2 * * *, host local time
  By     cron
  Next   tomorrow
"""
    )
    report["last_run"] = {"status": "success", "finished_at": "today", "backup_id": ID}
    assert f"  Last   success at today ({ID})\n" in shown(backup_group, "schedule", "status")
    report["last_run"] = {"status": "error", "finished_at": "today", "error": "disk full"}
    report.update(state="failing", problem="fix the disk")
    assert (
        shown(backup_group, "schedule", "status")
        == """\
[0]
! Backups are failing

  When      0 2 * * *, host local time
  By        cron
  Next      tomorrow
  Last      error at today
  Error     disk full
  Problem   fix the disk
"""
    )
    assert (
        shown(backup_group, "schedule", "status", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.installed = true
data.last_run = {"error": "disk full", "finished_at": "today", "status": "error"}
data.next_run = "tomorrow"
data.problem = "fix the disk"
data.schedule = "0 2 * * *"
data.scheduler = "cron"
data.state = "failing"
data.why_not = null
"""
    )
    # Taken out of phlo.yaml, but the computer still has it.
    report.update(state="off")
    assert "! Backups are off\n" in shown(backup_group, "schedule", "status")
    report.update(installed=False)
    assert shown(backup_group, "schedule", "status") == (
        """\
[0]
There is no backup schedule.

  phlo backup schedule enable   turn one on
"""
    )
    report.update(why_not="cron is missing")
    assert shown(backup_group, "schedule", "status") == (
        """\
[0]
There is no backup schedule: cron is missing.
"""
    )


def test_schedule_status_of_a_machine(
    shown: Shown, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    on_a_machine(tmp_path)
    report = timed(scheduler="the machine shed", last_run={"status": "success"})
    monkeypatch.setattr("phlo.backup.overview.schedule_report", lambda *_args: report)
    assert (
        shown(backup_group, "schedule", "status")
        == """\
[0]
✓ Backups are on

  When   0 2 * * *, Europe/Paris time
  By     the machine shed
  Next   tomorrow

  phlo host run -- phlo backup schedule status   see how the last one went
"""
    )
    monkeypatch.setattr(commands, "on_host", lambda _root: True)
    assert "  Last   success" in shown(backup_group, "schedule", "status")


def test_pitr_switches(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {"enabled": True, "services": ["postgres", "till"], "recreated": []}
    asked = []
    monkeypatch.setattr(commands, "_apply_pitr", lambda enabled: asked.append(enabled) or data)
    assert (
        shown(backup_group, "pitr", "enable")
        == """\
[0]
✓ PostgreSQL can go back to any moment from the next backup on

  Archives   postgres, till
  Starts     with the next phlo services start

  phlo backup create   make the backup that it starts from, now
"""
    )
    data["recreated"] = ["postgres"]
    assert "It starts with the next" not in shown(backup_group, "pitr", "enable")
    assert (
        shown(backup_group, "pitr", "enable", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.enabled = true
data.recreated = ["postgres"]
data.services = ["postgres", "till"]
"""
    )
    assert (
        shown(backup_group, "pitr", "disable")
        == """\
[0]
✓ WAL archiving is off  the archives and backups that exist stay
"""
    )
    assert "data.enabled = true" in shown(backup_group, "pitr", "disable", "--json")
    assert asked == [True, True, True, False, False]


def test_pitr_status(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.backup import capabilities, engine, pitr, stack

    services = {"postgres": "/wal", "quiet": "/quiet", "till": "/till"}
    archives = {
        "postgres": {
            "segments": 3,
            "size_kb": 48,
            "last_archived_wal": "0A",
            "last_archived_time": "noon",
            "failed_count": 2,
            "last_failed_wal": "0B",
        },
        "till": {"segments": 0, "size_kb": 0, "failed_count": 0},
    }
    bases = [
        {"readable": True, "pitr_base": ["postgres"], "created_at": "Friday"},
        {"readable": False, "pitr_base": ["till"], "created_at": "never"},
        {"readable": True, "pitr_base": ["postgres"], "created_at": "Monday"},
        {"readable": True, "pitr_base": None, "created_at": "Sunday"},
    ]
    fake = SimpleNamespace(running_services=lambda: ["postgres", "till"])
    monkeypatch.setattr(stack, "ComposeStack", lambda _root: fake)
    monkeypatch.setattr(capabilities, "pitr_services", lambda _stack: services)
    monkeypatch.setattr(pitr, "archive_status", lambda _stack, name, _archive: archives[name])
    monkeypatch.setattr(engine, "list_backups", lambda _root: bases)
    assert (
        shown(backup_group, "pitr", "status")
        == """\
[0]
postgres  archive /wal
  Segments        3 (48 KB)
  Last archived   0A at noon
  Failures        2, last 0B
  Goes back to    Monday (2 base backups)
quiet  archive /quiet
  It is not running.
till  archive /till
  Segments        0 (0 KB)
  Last archived   none at -
  Goes back to    nothing yet: it needs a backup to start from

  phlo backup create   make that backup
"""
    )
    assert (
        shown(backup_group, "pitr", "status", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.enabled = false
data.services = [{"archive": "/wal", "base_backups": 2, "failed_count": 2, "last_archived_time": "noon", "last_archived_wal": "0A", "last_failed_wal": "0B", "oldest_base": "Monday", "segments": 3, "service": "postgres", "size_kb": 48}, {"archive": "/quiet", "base_backups": 0, "oldest_base": null, "service": "quiet", "state": "not running"}, {"archive": "/till", "base_backups": 0, "failed_count": 0, "oldest_base": null, "segments": 0, "service": "till", "size_kb": 0}]
"""
    )
    services.clear()
    assert shown(backup_group, "pitr", "status") == (
        """\
[0]
Point-in-time recovery is off.

  phlo backup pitr enable   turn it on
"""
    )


def test_restore_to_a_time(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    from phlo.backup import recovery

    plan = SimpleNamespace(
        service="postgres",
        target=datetime(2026, 12, 2, 12, tzinfo=UTC),
        backup_id=ID,
        to_dict=lambda: {"base_finished_at": "at noon"},
    )
    outcome = SimpleNamespace(
        service="postgres",
        target_time="noon",
        backup_id=ID,
        kept_volumes=("old-a", "old-b"),
        restarted=(),
        evidence={},
    )
    asked = []
    monkeypatch.setattr(
        recovery, "plan_recovery", lambda _root, *args, **how: asked.append((args, how)) or plan
    )
    monkeypatch.setattr(
        recovery, "restore_to_time", lambda *_args, **how: asked.append(how["restart"]) or outcome
    )
    to = ("--to", "noon", "--service", "postgres")
    assert (
        shown(restore_cmd, *to)
        == """\
[0]
Bring postgres back to 2026-12-02 12:00

  From            backup 20261202T215903Z-5216c0 (taken at noon) and the archived WAL
  Stops           every service
  Replaces        postgres's databases; a copy of the data volume is kept
  Other volumes   stay as they are

  phlo restore --to 2026-12-02T12:00:00+00:00 --confirm 20261202T215903Z-5216c0   go ahead
"""
    )
    assert (
        shown(restore_cmd, *to, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "planned"
data.base_finished_at = "at noon"
data.confirm_with = "phlo restore --to 2026-12-02T12:00:00+00:00 --confirm 20261202T215903Z-5216c0"
"""
    )
    assert (
        shown(restore_cmd, *to, "--confirm", "other")
        == """\
[1]
Restoring the database
! ✗ Confirm with the base backup id 20261202T215903Z-5216c0: phlo restore --to 2026-12-02T12:00:00+00:00 --confirm 20261202T215903Z-5216c0
"""
    )
    assert asked == [(("noon",), {"service": "postgres"})] * 3
    assert (
        shown(restore_cmd, *to, "--confirm", ID, "--no-restart")
        == """\
[0]
Restoring the database
✓ postgres is back at noon

  What was there   in volume old-a, old-b
  Services         stopped

  phlo services start   start them
"""
    )
    assert asked[-1] is False
    outcome.restarted = ("postgres",)
    outcome.evidence = {"last_transaction": "11:59"}
    assert (
        shown(restore_cmd, *to, "--confirm", ID)
        == """\
[0]
Restoring the database
✓ postgres is back at noon

  Last change in it   11:59
  What was there      in volume old-a, old-b
"""
    )
    assert asked[-1] is True
    assert (
        shown(restore_cmd, *to, "--confirm", ID, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.base_backup = "20261202T215903Z-5216c0"
data.evidence = {"last_transaction": "11:59"}
data.kept_volumes = ["old-a", "old-b"]
data.restarted = ["postgres"]
data.service = "postgres"
data.target_time = "noon"
"""
    )


def refusing(problem: Exception) -> Callable[..., Any]:
    def refuse(*_args: Any, **_options: Any) -> None:
        raise problem

    return refuse


def test_a_backup_that_is_not_there(
    shown: Shown, engine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import phlo.backup.engine as backup

    monkeypatch.setattr(backup, "resolve_backup", refusing(BackupError("no backup x")))
    for command, *args in (
        (restore_cmd, "x"),
        (backup_group, "verify", "x"),
        (backup_group, "tables", "x"),
    ):
        assert "[1]\n" in (said := shown(command, *args)) and "! ✗ No backup x\n" in said


def test_a_table_that_is_not_in_the_backup(shown: Shown, one_table: SimpleNamespace) -> None:
    one_table.known = refusing(BackupError("it has no table raw.a"))
    said = """\
[1]
! ✗ it has no table raw.a
"""
    assert shown(restore_cmd, ID, "--table", "raw.a") == said


def test_a_scheduler_that_refuses(
    shown: Shown, scheduler: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.backup import schedule

    refuse = refusing(schedule.ScheduleError("cron says no"))
    monkeypatch.setattr(schedule, "check_environment", refuse)
    assert (
        shown(backup_group, "schedule", "enable")
        == """\
[1]
! ✗ cron says no
"""
    )
    monkeypatch.setattr(schedule, "remove", refuse)
    assert (
        shown(backup_group, "schedule", "disable")
        == """\
[1]
! ✗ cron says no
"""
    )
    assert scheduler.set == []


def test_the_alert_about_a_failed_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from phlo.alerts import core, outbox

    monkeypatch.chdir(tmp_path)
    sent, wanted = [], [False, True, True]
    answers: list[Any] = [[], ["mail: timed out", "chat: gone"]]
    monkeypatch.setattr(core, "alerts_enabled", lambda _root: wanted.pop(0))
    monkeypatch.setattr(
        outbox, "deliver", lambda events, _root: sent.extend(events) or answers.pop(0)
    )
    commands._alert_backup_failed("disk full")
    assert not sent
    commands._alert_backup_failed("disk full")
    assert capsys.readouterr().err == ""
    commands._alert_backup_failed("disk full", command="the nightly one")
    assert capsys.readouterr().err == (
        "! Could not send the backup alert, phlo tries again: mail: timed out; chat: gone\n"
    )
    assert [event.message for event in sent] == [
        "phlo backup create failed: disk full",
        "the nightly one failed: disk full",
    ]
    assert (sent[0].kind, sent[0].severity, sent[0].title) == (
        "backup_failed",
        "critical",
        "Backup failed",
    )
    monkeypatch.setattr(core, "alerts_enabled", refusing(RuntimeError("bad settings")))
    commands._alert_backup_failed("disk full")
    said = "! Could not send the backup alert: bad settings\n"
    assert capsys.readouterr().err == said
