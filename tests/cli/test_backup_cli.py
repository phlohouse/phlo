"""CLI tests for `phlo backup` and `phlo restore` (engine calls are faked)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.backup import BackupError
from phlo.cli.commands.backup import backup_group, restore_cmd

BACKUP_ID = "20261202T215903Z-5216c0"


def _manifest() -> dict:
    return {
        "backup_id": BACKUP_ID,
        "created_at": "2026-12-02T21:59:51+00:00",
        "parts": {
            "postgres": {"databases": {"phlo": {}, "postgres": {}}},
            "volumes": {"volumes": {"minio-data": {}}},
            "project": {"paths": [{"path": ".phlo/secrets", "kind": "dir"}]},
        },
    }


@pytest.fixture()
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    import phlo.backup.engine as backup

    calls = SimpleNamespace(restore=[], create=[])
    set_dir = tmp_path / ".phlo" / "backups" / BACKUP_ID
    set_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(backup, "resolve_backup", lambda _project, _backup: set_dir)
    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: SimpleNamespace(
            ok=True, backup_id=BACKUP_ID, path=path, problems=(), manifest=_manifest()
        ),
    )

    def restore(project, path, *, confirm, restart, progress, services=None):
        calls.restore.append({"confirm": confirm, "restart": restart})
        return SimpleNamespace(backup_id=BACKUP_ID, restarted=(), evidence={}, warnings=())

    def create(
        project,
        *,
        reason,
        target,
        progress,
        online=False,
        space_check=True,
        services=None,
        tables=None,
        restart=True,
    ):
        calls.create.append(
            {
                "reason": reason,
                "target": target,
                "online": online,
                "space_check": space_check,
                "restart": restart,
            }
        )
        return SimpleNamespace(
            backup_id=BACKUP_ID,
            path=set_dir,
            manifest={"mode": "offline"},
            warnings=("dagster did not become ready",),
        )

    monkeypatch.setattr(backup, "restore_backup", restore)
    monkeypatch.setattr(backup, "create_backup", create)
    return calls


def test_restore_without_confirm_only_describes_what_would_be_replaced(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID])

    assert result.exit_code == 0, result.output
    assert "Databases   phlo, postgres" in result.output
    assert "  Volumes     minio-data" in result.output
    assert f"phlo restore {BACKUP_ID} --confirm {BACKUP_ID}" in result.output
    assert engine.restore == []


def test_restore_plan_as_json(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--json"])

    payload = json.loads(result.output)
    assert payload["status"] == "planned"
    assert payload["data"]["databases"] == ["phlo", "postgres"]
    assert engine.restore == []


def test_restore_with_confirm_runs_and_reports_stopped_stack(engine) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--confirm", BACKUP_ID, "--no-restart"])

    assert result.exit_code == 0, result.output
    assert engine.restore == [{"confirm": BACKUP_ID, "restart": False}]
    assert "phlo services start" in result.output


def test_restore_of_a_whole_backup_refuses_one_service(engine) -> None:
    result = CliRunner().invoke(
        restore_cmd, [BACKUP_ID, "--service", "postgres", "--confirm", BACKUP_ID]
    )

    assert result.exit_code == 2
    assert "--service goes with --to" in result.output
    assert engine.restore == []


def test_restore_errors_become_cli_errors(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    def refuse(*_args, **_kwargs):
        raise BackupError("Confirm with the backup id")

    monkeypatch.setattr(backup, "restore_backup", refuse)

    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--confirm", "nope"])

    assert result.exit_code != 0
    assert "Confirm with the backup id" in result.output


def test_backup_create_reports_how_to_restore(engine) -> None:
    result = CliRunner().invoke(backup_group, ["create", "--reason", "nightly"])

    assert result.exit_code == 0, result.output
    assert engine.create == [
        {"reason": "nightly", "target": None, "online": False, "space_check": True, "restart": True}
    ]
    assert f"phlo restore {BACKUP_ID}" in result.output


def test_backup_create_json_keeps_the_warnings(engine) -> None:
    result = CliRunner().invoke(backup_group, ["create", "--json"])

    assert result.exit_code == 0, result.output
    envelope = json.loads(result.output)
    assert envelope["status"] == "success"
    assert "dagster did not become ready" in envelope["warnings"]


def test_backup_list_says_how_to_start(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(backup_group, ["list"])

    assert result.exit_code == 0
    assert "phlo backup create" in result.output


def test_backup_verify_fails_with_problems(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: SimpleNamespace(
            ok=False, backup_id=BACKUP_ID, path=path, problems=("x is missing",), manifest=None
        ),
    )

    result = CliRunner().invoke(backup_group, ["verify", BACKUP_ID])

    assert result.exit_code == 1
    assert "x is missing" in result.output


def test_sizes_scale_up_to_terabytes() -> None:
    from phlo.cli.commands.backup import _size

    assert _size(512) == "512 B"
    assert _size(3 * 1024**3) == "3.0 GB"
    assert _size(2 * 1024**4) == "2.0 TB"


def test_backup_create_online_flag_and_config(engine, tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\nbackup:\n  online: true\n", encoding="utf-8")
    assert CliRunner().invoke(backup_group, ["create"]).exit_code == 0
    assert CliRunner().invoke(backup_group, ["create", "--offline"]).exit_code == 0
    assert [call["online"] for call in engine.create] == [True, False]


def test_backup_create_can_leave_the_services_stopped(engine) -> None:
    assert CliRunner().invoke(backup_group, ["create"]).exit_code == 0
    assert CliRunner().invoke(backup_group, ["create", "--leave-stopped"]).exit_code == 0
    assert [call["restart"] for call in engine.create] == [True, False]


def test_prune_needs_a_policy_and_previews_by_default(engine, tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    result = CliRunner().invoke(backup_group, ["prune"])
    assert result.exit_code != 0
    assert "No retention policy" in result.output
    set_dir = tmp_path / ".phlo" / "backups" / BACKUP_ID
    (set_dir / "manifest.json").write_text(json.dumps(_manifest()), encoding="utf-8")
    preview = CliRunner().invoke(backup_group, ["prune", "--keep-last", "1"])
    assert preview.exit_code == 0, preview.output
    assert "Nothing was deleted" in preview.output


def test_set_backup_setting_keeps_comments(tmp_path: Path, monkeypatch) -> None:
    from phlo.cli.commands.backup_settings import set_backup_setting

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        "# top comment\nname: demo\nbackup:\n  pitr: true\n\n# after\nenv: {}\n",
        encoding="utf-8",
    )
    set_backup_setting("schedule", "0 2 * * *")
    text = (tmp_path / "phlo.yaml").read_text(encoding="utf-8")
    assert text.startswith("# top comment\n")
    assert "backup:\n  pitr: true\n  schedule: 0 2 * * *\n\n# after\nenv: {}" in text
    set_backup_setting("remote", {"endpoint": "nas:9000", "bucket": "b"})
    set_backup_setting("remote", None)
    set_backup_setting("pitr", None)
    set_backup_setting("schedule", None)
    assert "backup" not in (tmp_path / "phlo.yaml").read_text(encoding="utf-8")


def test_restore_to_time_previews_then_needs_the_base_id(monkeypatch, tmp_path: Path) -> None:
    from phlo.backup import pitr, recovery

    monkeypatch.chdir(tmp_path)
    plan = SimpleNamespace(
        service="postgres",
        backup_id=BACKUP_ID,
        target=pitr.parse_time("2026-12-08T11:00:00Z"),
        to_dict=lambda: {"service": "postgres", "base_finished_at": "2026-12-08T10:00:00+00:00"},
    )
    monkeypatch.setattr(recovery, "plan_recovery", lambda *_a, **_k: plan)
    ran = []
    monkeypatch.setattr(
        recovery,
        "restore_to_time",
        lambda project, p, *, restart, progress: (
            ran.append(p)
            or SimpleNamespace(
                service="postgres",
                target_time="2026-12-08T11:00:00+00:00",
                backup_id=BACKUP_ID,
                kept_volumes=("v-before",),
                restarted=("postgres",),
                evidence={"last_transaction": "2026-12-08 10:59:58+00"},
            )
        ),
    )
    preview = CliRunner().invoke(restore_cmd, ["--to", "2026-12-08T11:00:00Z"])
    assert preview.exit_code == 0 and f"--confirm {BACKUP_ID}" in preview.output
    assert not ran
    wrong = CliRunner().invoke(restore_cmd, ["--to", "2026-12-08T11:00:00Z", "--confirm", "x"])
    assert wrong.exit_code != 0 and not ran
    done = CliRunner().invoke(restore_cmd, ["--to", "2026-12-08T11:00:00Z", "--confirm", BACKUP_ID])
    assert done.exit_code == 0, done.output
    assert "Last change in it" in done.output and ran == [plan]


def test_going_back_can_keep_what_is_there_now(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    def create(_project, *, reason, progress, services=None, tables=None):
        engine.create.append(reason)
        name = "20261209T000000Z-bbbbbb"
        return SimpleNamespace(backup_id=name, path=Path(name))

    monkeypatch.setattr(backup, "create_backup", create)
    words = [BACKUP_ID, "--confirm", BACKUP_ID, "--keep-current", "--json"]
    result = CliRunner().invoke(restore_cmd, words)
    assert result.exit_code == 0, result.output
    assert engine.create == [f"before going back to {BACKUP_ID}"]
    assert json.loads(result.stdout)["data"]["kept_backup_id"] == "20261209T000000Z-bbbbbb"
    assert len(engine.restore) == 1


def test_a_damaged_backup_is_found_before_anything_is_backed_up(engine, monkeypatch) -> None:
    import phlo.backup.engine as backup

    monkeypatch.setattr(
        backup, "verify_backup", lambda path: backup.VerifyResult(path.name, path, False, ("bad",))
    )
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--confirm", BACKUP_ID, "--keep-current"])
    assert result.exit_code == 1 and "damaged" in result.output
    assert engine.create == [] and engine.restore == []


def test_status_says_how_far_back_and_whether_it_was_checked(engine, tmp_path: Path) -> None:
    set_dir = tmp_path / ".phlo" / "backups" / BACKUP_ID
    (set_dir / "manifest.json").write_text(
        json.dumps({**_manifest(), "backup_id": BACKUP_ID, "files": []}), encoding="utf-8"
    )
    (tmp_path / "phlo.yaml").write_text(
        "name: demo\nbackup:\n  retention: {keep_days: 14}\n", encoding="utf-8"
    )
    before = json.loads(CliRunner().invoke(backup_group, ["status", "--json"]).stdout)["data"]
    assert before["backups"][0]["checked"] is None
    assert (before["keep_days"], before["remote"]) == (14, None)
    assert CliRunner().invoke(backup_group, ["verify", BACKUP_ID]).exit_code == 0
    after = json.loads(CliRunner().invoke(backup_group, ["status", "--json"]).stdout)["data"]
    assert after["backups"][0]["checked"]["ok"] is True
    assert "checked, and whole" in CliRunner().invoke(backup_group, ["status"]).output


def test_a_project_without_containers_can_be_backed_up(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        "name: demo\ninfrastructure:\n  container_backend: none\n", encoding="utf-8"
    )
    result = CliRunner().invoke(backup_group, ["status"])
    assert result.exit_code == 0 and "phlo backup create" in result.output


def test_a_preview_repeats_that_the_current_data_is_to_be_kept(monkeypatch, tmp_path: Path) -> None:
    import phlo.backup.engine as backup

    manifest = {
        "created_at": "2026-12-08T10:00:00+00:00",
        "parts": {"postgres": {}, "volumes": {}, "project": {}},
    }
    monkeypatch.setattr(backup, "resolve_backup", lambda _root, _backup: tmp_path)
    monkeypatch.setattr(
        backup,
        "verify_backup",
        lambda path: backup.VerifyResult(BACKUP_ID, path, True, manifest=manifest),
    )

    kept = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--keep-current"])
    plain = CliRunner().invoke(restore_cmd, [BACKUP_ID])

    assert f"--confirm {BACKUP_ID} --keep-current" in kept.output
    assert "--keep-current" not in plain.output


def test_data_of_a_process_beside_containers_is_not_left_out(
    engine: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the backup started an empty container of a database that ran as a process."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    def service(*volumes: str) -> SimpleNamespace:
        return SimpleNamespace(compose={"volumes": list(volumes)})

    monkeypatch.setattr(
        ServiceDiscovery,
        "discover",
        lambda _self: {"database": service("data:/var/lib/data"), "web": service("../:/app")},
    )
    state = tmp_path / ".phlo" / "native-processes.json"
    state.write_text(json.dumps({"web": {"pid": os.getpid()}}))
    assert CliRunner().invoke(backup_group, ["create"]).exit_code == 0

    state.write_text(json.dumps({"database": {"pid": os.getpid()}}))
    refused = CliRunner().invoke(backup_group, ["create"])
    assert refused.exit_code == 1
    assert "cannot back up or restore while database run as processes" in refused.output
    assert len(engine.create) == 1


def test_point_in_time_recovery_without_containers_changes_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    settings = "name: demo\ninfrastructure:\n  container_backend: none\n"
    (tmp_path / "phlo.yaml").write_text(settings, encoding="utf-8")

    result = CliRunner().invoke(backup_group, ["pitr", "enable"])

    assert result.exit_code == 1 and "phlo backup schedule enable" in result.output
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8") == settings


def test_a_set_kept_elsewhere_is_restored_by_its_path(tmp_path, monkeypatch) -> None:
    from phlo.cli.commands.backup import _restore_name

    monkeypatch.chdir(tmp_path)
    assert _restore_name(tmp_path / ".phlo" / "backups" / BACKUP_ID) == BACKUP_ID
    assert _restore_name(Path("/mnt/my disk") / BACKUP_ID) == f"'/mnt/my disk/{BACKUP_ID}'"


@pytest.mark.parametrize(
    ("options", "said"),
    [
        (["--table", "raw.a", "--table", "raw.b", "--as", "raw.c"], "one --table"),
        (["--table", "raw.a", "--no-restart"], "--no-restart"),
        (["--as", "raw.c"], "--table"),
    ],
)
def test_options_that_do_not_go_with_one_table_are_refused(engine, options, said) -> None:
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, *options])
    assert result.exit_code == 2 and said in result.output
    assert not engine.restore


def test_a_preview_of_one_table_says_what_it_replaces(engine, monkeypatch) -> None:
    from phlo.backup import tables
    from phlo.cli.commands import backup_tables

    monkeypatch.setattr(backup_tables, "_open_beside", lambda _root: (object(), True))
    monkeypatch.setattr(tables, "read_set", lambda *_args, **_options: _manifest())
    rows = {"raw.a": 1, "raw.b": None}
    monkeypatch.setattr(tables, "check_targets", lambda *_args: {"rows": rows})
    result = CliRunner().invoke(restore_cmd, [BACKUP_ID, "--table", "raw.a", "--table", "raw.b"])
    assert result.exit_code == 0, result.output
    assert "raw.a   is replaced; it has 1 row now" in result.output
    assert "  raw.b   comes back" in result.output
    assert f"--table raw.a --table raw.b --confirm {BACKUP_ID}" in result.output


def test_a_recorded_list_of_tables_needs_no_copy_of_the_backup(
    engine, tmp_path, monkeypatch
) -> None:
    from phlo.backup import engine as backups
    from phlo.backup import tables
    from phlo.cli.commands import backup_tables

    def refused(_root):
        raise AssertionError("the backup was opened")

    monkeypatch.setattr(backup_tables, "_open_beside", refused)
    monkeypatch.setattr(backups, "resolve_backup", lambda *_args: tmp_path)
    monkeypatch.setattr(tables, "read_set", lambda *_args, **_options: {"tables": ["raw.a"]})
    result = CliRunner().invoke(backup_tables.backup_tables, [BACKUP_ID])
    assert result.exit_code == 0 and "raw.a" in result.output, result.output
