"""What `phlo backup` and `phlo migrate` print, and the code they end with.

Someone reads these words at a bad moment, and a script reads the code. What does the work
is faked, since its own tests cover it.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from click.testing import CliRunner, Result

from phlo.cli.commands import backup as backup_commands
from phlo.cli.main import cli


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(*arguments: str) -> Result:
    return CliRunner().invoke(cli, list(arguments))


def _data(result: Result) -> Any:
    return json.loads(result.stdout)["data"]


# -- backup ----------------------------------------------------------------------------------


def test_a_backup_that_someone_uploads(project, monkeypatch) -> None:
    store = SimpleNamespace(
        config=SimpleNamespace(bucket="s3://b"), prefix="shop", upload=lambda _: ["slow"]
    )
    whole = SimpleNamespace(ok=True, problems=())
    monkeypatch.setattr(backup_commands, "_remote_store", lambda: store)
    monkeypatch.setattr("phlo.backup.engine.resolve_backup", lambda *_: Path("/b/set1"))
    monkeypatch.setattr("phlo.backup.engine.verify_backup", lambda _: whole)
    assert (
        _run("backup", "push", "set1").output
        == """\
Uploading set1
✓ Backup set1 is uploaded

  Bucket   s3://b/shop
"""
    )
    said = _data(_run("backup", "push", "set1", "--json"))
    assert said == {"backup_id": "set1", "warnings": ["slow"]}

    whole.ok, whole.problems = False, ("a file is missing",)
    refused = _run("backup", "push", "set1")
    assert refused.exit_code == 1 and "a file is missing" in refused.output


def test_the_backups_kept_elsewhere(project, monkeypatch) -> None:
    rows = [{"backup_id": "far"}]
    store = SimpleNamespace(list_backups=lambda: rows)
    monkeypatch.setattr(backup_commands, "_remote_store", lambda: store)
    assert _data(_run("backup", "list", "--remote", "--json")) == {"backups": rows}
    assert _data(_run("backup", "list", "--json")) == {"backups": []}


@pytest.mark.parametrize("ok", [True, False])
def test_a_check_of_a_backup_for_a_script(project, monkeypatch, ok) -> None:
    found = SimpleNamespace(
        backup_id="set1", path=Path("/b/set1"), ok=ok, problems=() if ok else ("bad sum",)
    )
    monkeypatch.setattr("phlo.backup.engine.resolve_backup", lambda *_: found.path)
    monkeypatch.setattr("phlo.backup.engine.verify_backup", lambda _: found)
    result = _run("backup", "verify", "set1", "--json")
    said = json.loads(result.stdout)
    assert result.exit_code == (0 if ok else 1)
    assert (said["data"]["ok"], said["errors"]) == (ok, [] if ok else ["bad sum"])
    assert said.get("reason_code") == (None if ok else "backup_invalid")


def test_a_backup_on_its_schedule(project, monkeypatch) -> None:
    record: dict[str, Any] = {"status": "success", "backup_id": "set1", "mode": "online"}
    monkeypatch.setattr("phlo.backup.schedule.run_job", lambda *_, **__: record)
    monkeypatch.setattr(backup_commands, "_services", lambda: None)
    assert (
        _run("backup", "run").output
        == """\
Making the scheduled backup
✓ Scheduled backup set1 is made

  Kind   online
"""
    )
    record["prune"] = {"local": {"deleted": ["old1", "old2"]}}
    assert _run("backup", "run").output.endswith("  Deleted old ones   old1, old2\n")
    assert _data(_run("backup", "run", "--json"))["backup_id"] == "set1"
    record.update(status="skipped", error="another one runs")
    assert (
        _run("backup", "run").output
        == """\
Making the scheduled backup
! The backup was left out

  Why   another one runs
"""
    )


def test_a_failed_backup_on_its_schedule_tells_someone(project, monkeypatch) -> None:
    told: list[Any] = []

    def fail(*_: Any, **__: Any) -> None:
        raise RuntimeError("the disk is full")

    monkeypatch.setattr("phlo.backup.schedule.run_job", fail)
    monkeypatch.setattr(backup_commands, "_services", lambda: None)
    monkeypatch.setattr(
        backup_commands, "_alert_backup_failed", lambda said, *, command: told.append(said)
    )
    result = _run("backup", "run")
    assert result.exit_code == 1 and "The disk is full" in result.output
    assert told == ["the disk is full"]


@pytest.mark.parametrize("apply", [False, True])
def test_what_goes_and_what_stays(project, monkeypatch, apply) -> None:
    policies: list[Any] = []
    result = {
        "local": {"keep": {"new": ["newest", "7 days"]}, "delete": ["old"]},
        "remote": {"keep": {}, "delete": ["far", "held"], "locked": {"held": "until May"}},
        "wal": {"postgres": "3 files"},
    }

    def prune(_root: Path, policy: Any, *, apply: bool, store: Any, progress: Any) -> Any:
        policies.append((policy.keep_last, policy.remote, apply, store))
        return result

    monkeypatch.setattr("phlo.backup.prune.prune", prune)
    monkeypatch.setattr(backup_commands, "_remote_store", lambda: "store")
    options = ["--keep-last", "1", "--remote", *(["--apply"] if apply else [])]
    said = _run("backup", "prune", *options).output
    if apply:
        assert (
            said
            == """\
Backup  Where   What     Why
new     local   stays    newest; 7 days
old     local   deleted  -
far     remote  deleted  -
held    remote  locked   -

  WAL archive of postgres   3 files

✓ 2 backups deleted
"""
        )
    else:
        assert (
            said
            == """\
Backup  Where   What      Why
new     local   stays     newest; 7 days
old     local   would go  -
far     remote  would go  -
held    remote  locked    -

  WAL archive of postgres   3 files

Nothing was deleted: this only looked.

  phlo backup prune --apply   delete them
"""
        )
    assert policies == [(1, True, apply, "store")]
    envelope = json.loads(_run("backup", "prune", *options, "--json").stdout)
    assert envelope["data"] == result
    assert (envelope["status"] == "planned") is not apply


def test_a_schedule_is_put_in_and_taken_out(project, monkeypatch) -> None:
    monkeypatch.setattr("phlo.backup.schedule.check_environment", lambda _: None)
    monkeypatch.setattr(
        "phlo.backup.schedule.install",
        lambda _root, when: SimpleNamespace(scheduler="cron", entry=f"{when} phlo"),
    )
    monkeypatch.setattr("phlo.backup.schedule.remove", lambda _: True)

    said = _run("backup", "schedule", "enable")
    assert "  When   0 2 * * *, host local time\n  By     cron\n" in said.output
    assert "  Kept   every one" in said.output
    assert yaml.safe_load(Path("phlo.yaml").read_text())["backup"] == {"schedule": "0 2 * * *"}

    options = ("--cron", "0 4 * * *", "--keep-days", "9")
    said = _run("backup", "schedule", "enable", *options)
    assert "  Kept   every one" not in said.output
    kept = {"schedule": "0 4 * * *", "retention": {"keep_days": 9}}
    assert yaml.safe_load(Path("phlo.yaml").read_text())["backup"] == kept
    again = _data(_run("backup", "schedule", "enable", "--json"))
    assert again == {"schedule": "0 4 * * *", "scheduler": "cron", "entry": "0 4 * * * phlo"}

    wrong = _run("backup", "schedule", "enable", "--cron", "soon")
    assert wrong.exit_code == 1 and wrong.output.startswith("✗ ")

    assert _run("backup", "schedule", "disable").output == "✓ The backup schedule is off\n"
    assert "schedule" not in yaml.safe_load(Path("phlo.yaml").read_text()).get("backup", {})
    monkeypatch.setattr("phlo.backup.schedule.remove", lambda _: False)
    assert (
        _run("backup", "schedule", "disable").output == "✓ Nothing changed: there was no schedule\n"
    )
    assert _data(_run("backup", "schedule", "disable", "--json")) == {"removed": False}


def test_how_the_schedule_stands(project, monkeypatch) -> None:
    report: dict[str, Any] = {"state": "off", "installed": False, "why_not": None}
    monkeypatch.setattr("phlo.backup.overview.schedule_report", lambda *_: report)
    assert (
        "phlo backup schedule enable   turn one on" in _run("backup", "schedule", "status").output
    )
    report["why_not"] = "there is no cron here"
    assert (
        _run("backup", "schedule", "status").output
        == "There is no backup schedule: there is no cron here.\n"
    )
    report.update(
        state="failing",
        installed=True,
        schedule="0 2 * * *",
        scheduler="cron",
        next_run="tomorrow",
        last_run={"status": "failed", "finished_at": "today", "backup_id": "s1", "error": "full"},
        problem="The last backup failed.",
    )
    assert (
        _run("backup", "schedule", "status").output
        == """\
! Backups are failing

  When      0 2 * * *, host local time
  By        cron
  Next      tomorrow
  Last      failed at today (s1)
  Error     full
  Problem   The last backup failed.
"""
    )
    assert _data(_run("backup", "schedule", "status", "--json")) == report


class _Stack:
    running: tuple[str, ...] = ()
    ups: list[list[str]] = []

    def __init__(self, _root: Path) -> None: ...

    def running_services(self) -> tuple[str, ...]:
        return self.running

    def up(self, names: list[str]) -> None:
        self.ups.append(names)


@pytest.fixture
def stack(project, monkeypatch) -> type[_Stack]:
    class Stack(_Stack):
        ups: list[list[str]] = []

    monkeypatch.setattr("phlo.backup.stack.ComposeStack", Stack)
    monkeypatch.setattr("phlo.cli.commands.services.utils._regenerate_compose", lambda *_: None)
    monkeypatch.setattr("phlo.config.project.runs_without_containers", cache(lambda _: False))
    monkeypatch.setattr("phlo.plugins.compose.backup.pitr_capable", lambda _: ["postgres"])
    return Stack


def test_recovery_to_a_moment_is_turned_on_and_off(stack) -> None:
    said = _run("backup", "pitr", "enable").output
    assert "  Archives   postgres\n" in said
    assert "with the next phlo services start" in said
    assert yaml.safe_load(Path("phlo.yaml").read_text())["backup"]["pitr"] is True
    assert stack.ups == []

    stack.running = ("postgres", "trino")
    said = _run("backup", "pitr", "enable").output
    assert stack.ups == [["postgres"]] and "next phlo services start" not in said
    assert "archiving is off" in _run("backup", "pitr", "disable").output
    assert "pitr" not in (yaml.safe_load(Path("phlo.yaml").read_text()).get("backup") or {})
    assert _data(_run("backup", "pitr", "disable", "--json"))["enabled"] is False


def test_recovery_to_a_moment_needs_a_service_that_can(stack, monkeypatch) -> None:
    monkeypatch.setattr("phlo.plugins.compose.backup.pitr_capable", lambda _: [])
    refused = _run("backup", "pitr", "enable")
    assert refused.exit_code == 1 and "No installed service" in refused.output
    assert Path("phlo.yaml").read_text() == "name: shop\n"


def test_how_far_back_recovery_reaches(stack, monkeypatch) -> None:
    archive = {
        "segments": 4,
        "size_kb": 64,
        "last_archived_wal": "0004",
        "last_archived_time": "now",
        "failed_count": 2,
        "last_failed_wal": "0003",
    }
    sets = [
        {"readable": True, "pitr_base": ["postgres"], "created_at": "new"},
        {"readable": True, "pitr_base": ["postgres"], "created_at": "old"},
        {"readable": True, "created_at": "older"},
        {"readable": False, "pitr_base": ["postgres"], "created_at": "broken"},
    ]
    monkeypatch.setattr("phlo.backup.capabilities.pitr_services", lambda _: {"postgres": "/wal"})
    monkeypatch.setattr("phlo.backup.pitr.archive_status", lambda *_: archive)
    monkeypatch.setattr("phlo.backup.engine.list_backups", lambda _: sets)
    assert (
        _run("backup", "pitr", "status").output
        == """\
postgres  archive /wal
  It is not running.
"""
    )
    stack.running = ("postgres",)
    assert (
        _run("backup", "pitr", "status").output
        == """\
postgres  archive /wal
  Segments        4 (64 KB)
  Last archived   0004 at now
  Failures        2, last 0003
  Goes back to    old (2 base backups)
"""
    )
    sets.clear()
    assert "it needs a backup to start from" in _run("backup", "pitr", "status").output
    [row] = _data(_run("backup", "pitr", "status", "--json"))["services"]
    assert (row["segments"], row["oldest_base"], row["base_backups"]) == (4, None, 0)
    monkeypatch.setattr("phlo.backup.capabilities.pitr_services", lambda _: {})
    assert "phlo backup pitr enable" in _run("backup", "pitr", "status").output


# -- migrate ---------------------------------------------------------------------------------


def test_a_migration_spec_that_is_wrong(project, monkeypatch) -> None:
    monkeypatch.setattr("phlo.cli.commands.migrate.load_migration_spec", lambda _: "spec")
    problems: list[str] = []
    monkeypatch.setattr(
        "phlo.cli.commands.migrate.MigrationExecutor",
        lambda: SimpleNamespace(validate=lambda *_, **__: problems),
    )
    assert "✓ a.yaml is valid" in _run("migrate", "validate", "a.yaml").output
    good = _run("migrate", "validate", "a.yaml", "--json")
    assert good.exit_code == 0 and _data(good) == {"spec": "a.yaml", "valid": True, "errors": []}
    problems.append("no table")
    bad = _run("migrate", "validate", "a.yaml")
    assert bad.exit_code == 1 and "no table" in bad.output
    bad = _run("migrate", "validate", "a.yaml", "--json")
    assert bad.exit_code == 1 and _data(bad)["errors"] == ["no table"]


def test_no_migrations_yet(project, monkeypatch) -> None:
    assert "No migration specs found" in _run("migrate", "list").output
    assert _data(_run("migrate", "list", "--json")) == {"specs": []}
    monkeypatch.setattr("phlo.cli.commands.migrate.read_migration_history", lambda **_: [])
    assert "No data migration has run here" in _run("migrate", "status").output


@pytest.mark.parametrize(
    ("state", "said"),
    [
        (
            "current",
            """\
Migrating phlo's metadata database
✓ phlo's metadata database is up to date already
""",
        ),
        (
            "migrated",
            """\
Migrating phlo's metadata database
✓ Migrated phlo's metadata database

  Backup   s1, made first
""",
        ),
    ],
)
def test_the_metadata_schema_is_brought_up_to_date(project, monkeypatch, state, said) -> None:
    result = {"state": state, "backup_id": "s1"}
    monkeypatch.setattr("phlo.cli.commands.migrate._database_context", lambda _: None)
    monkeypatch.setattr("phlo.upgrade.engine.migrate_metadata_schema", lambda _: result)
    assert _run("migrate", "database", "apply").output == said


def test_a_failed_schema_migration_says_what_to_do(project, monkeypatch) -> None:
    from phlo.upgrade.engine import UpgradeError

    def fail(_: Any) -> None:
        raise UpgradeError("the store is newer", hint="upgrade phlo")

    monkeypatch.setattr("phlo.cli.commands.migrate._database_context", lambda _: None)
    monkeypatch.setattr("phlo.upgrade.engine.migrate_metadata_schema", fail)
    refused = _run("migrate", "database", "apply")
    assert refused.exit_code == 1
    assert "✗ The store is newer\n  Next: upgrade phlo" in refused.output


def _report(**changes: Any) -> SimpleNamespace:
    facts = {
        "loads": 5,
        "new_loads": 5,
        "assets": 2,
        "orchestrator": "dagster",
        "runs": 3,
        "path": ".phlo/history",
        "new_records": 7,
        **changes,
    }
    return SimpleNamespace(**facts, to_dict=lambda: facts)


def test_the_history_that_goes_along_to_another_stack(project, monkeypatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(
        "phlo.operations.run_history.save_history",
        lambda name, *, if_any: asked.append((name, if_any)) or _report(),
    )
    monkeypatch.setattr("phlo.operations.run_history.restore_history", lambda _: _report())
    assert _run("migrate", "history", "save", "--local", "--if-any").output == (
        """\
✓ Saved the history of 2 assets

  From    dagster
  Loads   5
  Runs    3, with their evidence
  File    .phlo/history
"""
    )
    assert asked == [(None, True)]
    assert _run("migrate", "history", "load", "--local").output == (
        """\
✓ Gave dagster the saved history

  Loads   5 of 5
  Runs    3, with 7 new evidence records
"""
    )
    monkeypatch.setattr(
        "phlo.operations.run_history.restore_history", lambda _: _report(new_loads=2)
    )
    assert "  Loads   2 of 5; it had the rest already" in (
        _run("migrate", "history", "load", "--local").output
    )
    assert _data(_run("migrate", "history", "load", "--local", "--json"))["new_loads"] == 2


@pytest.mark.parametrize("status", [0, 4])
def test_the_history_is_read_where_the_orchestrator_runs(project, monkeypatch, status) -> None:
    ran: list[Any] = []

    def run(child: list[str], *, orchestrator: str | None) -> int:
        ran.append((child, orchestrator))
        return status

    monkeypatch.setattr("phlo.cli.commands.exports.run_in_orchestrator", run)
    result = _run("migrate", "history", "save", "--orchestrator", "airflow", "--if-any")
    assert result.exit_code == status
    assert ("add --local" in result.output) is (status != 0)
    child = "phlo migrate history save --local --orchestrator airflow --if-any"
    assert ran == [(child.split(), "airflow")]
