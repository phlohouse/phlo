"""phlo.yaml format versions: checked rewrites that keep comments, and how reads treat them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click.testing import CliRunner

import phlo.config.project as project_config
from phlo.cli.main import cli
from phlo.cli.templates.project_config import PHLO_CONFIG_TEMPLATE
from phlo.config.migrations import (
    CURRENT_FORMAT_VERSION,
    STEPS,
    ConfigFormatError,
    ConfigMigration,
    ConfigStep,
    plan_config_migration,
)
from phlo.config.project import ProjectConfigError, load_project_model

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _fresh_config_cache(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(project_config, "_read_older_format_in_memory", False)
    load_project_model.cache_clear()
    yield
    load_project_model.cache_clear()


def _plan(text: str, **options: Any) -> ConfigMigration:
    return plan_config_migration({"phlo.yaml": text}, **options)


def _after(migration: ConfigMigration) -> str:
    [change] = migration.changes
    assert change.path == "phlo.yaml"
    return change.after


def test_a_setting_is_renamed_in_the_file_that_has_it() -> None:
    files = {
        "phlo.yaml": "include: [more.yaml]\nname: demo\n",
        "more.yaml": "regulated_mode: true\n",
    }

    migration = plan_config_migration(files)

    assert {change.path: change.after for change in migration.changes} == {
        "phlo.yaml": "format_version: 2\ninclude: [more.yaml]\nname: demo\n",
        "more.yaml": "regulated: true\n",
    }
    assert "more.yaml (migrated)" in migration.diff()


def test_the_rename_keeps_comments_and_layout() -> None:
    text = "# phlo project configuration\n---\nname: demo  # ours\n\nregulated_mode: true # pilot\nservices: {}\n"

    migration = _plan(text)

    assert migration.blockers == []
    assert _after(migration) == (
        "# phlo project configuration\n---\nformat_version: 2\nname: demo  # ours\n\n"
        "regulated: true # pilot\nservices: {}\n"
    )
    assert [step["name"] for step in migration.steps] == ["regulated_mode-to-regulated"]


def test_a_file_no_step_changes_only_gains_the_format_number() -> None:
    migration = _plan("# mine\nname: demo\n")

    assert migration.pending
    assert migration.steps == []
    assert _after(migration) == "# mine\nformat_version: 2\nname: demo\n"


def test_a_file_already_using_both_keys_alike_loses_the_old_one() -> None:
    migration = _plan("regulated: true\nregulated_mode: true\n")
    assert yaml.safe_load(_after(migration)) == {"regulated": True, "format_version": 2}


@pytest.mark.parametrize(
    ("text", "blocker"),
    [
        ("regulated: true\nregulated_mode: false\n", "disagree"),
        ("regulated_mode: 'yes'\n", "must be true or false"),
    ],
)
def test_what_the_rewrite_cannot_decide_is_a_blocker(text: str, blocker: str) -> None:
    migration = _plan(text)
    assert blocker in " ".join(migration.blockers)
    assert migration.changes == []
    assert migration.to_dict()["state"] == "blocked"


def test_a_text_edit_that_changes_anything_else_is_refused() -> None:
    sloppy = ConfigStep(
        version=2,
        name="sloppy",
        summary="drop the old key",
        transform=lambda document: {k: v for k, v in document.items() if k != "old"},
        edit=lambda text, _document: text.replace("old: 1\n", "").replace("keep: 2", "keep: 3"),
    )

    migration = _plan("old: 1\nkeep: 2\n", steps=(sloppy,))

    assert migration.steps == []
    assert "could not be rewritten without changing other settings" in migration.blockers[0]
    assert migration.changes == []


def test_a_current_file_needs_nothing_and_a_newer_one_is_refused() -> None:
    assert not _plan(f"format_version: {CURRENT_FORMAT_VERSION}\n").pending
    with pytest.raises(ConfigFormatError, match="written by a newer phlo"):
        _plan("format_version: 99\n")
    with pytest.raises(ConfigFormatError, match="positive whole number"):
        _plan("format_version: two\n")


def test_new_projects_are_written_in_the_current_format() -> None:
    document = yaml.safe_load(PHLO_CONFIG_TEMPLATE.format(name="demo", description="d"))
    assert document["format_version"] == CURRENT_FORMAT_VERSION == max(s.version for s in STEPS)


def test_reads_accept_an_older_file_that_means_the_same(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\nregulated: true\n")
    assert load_project_model(tmp_path).regulated is True


def test_reads_refuse_an_older_file_that_needs_rewriting_and_a_newer_one(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\nregulated_mode: true\n")
    with pytest.raises(ProjectConfigError, match="phlo migrate config --write"):
        load_project_model(tmp_path)

    load_project_model.cache_clear()
    (tmp_path / "phlo.yaml").write_text("format_version: 3\nname: demo\n")
    with pytest.raises(ProjectConfigError, match="written by a newer phlo"):
        load_project_model(tmp_path)


def test_upgrade_review_reads_the_rewritten_form_in_memory_only(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\nregulated_mode: true\n")
    with project_config.read_older_format_in_memory():
        assert load_project_model(tmp_path).regulated is True
    assert (tmp_path / "phlo.yaml").read_text() == "name: demo\nregulated_mode: true\n"

    # Outside the block the cached in-memory form is gone and the file is refused again.
    with pytest.raises(ProjectConfigError, match="phlo migrate config --write"):
        load_project_model(tmp_path)


def test_migrate_config_shows_then_writes_with_a_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    original = "# mine\nname: demo\nregulated_mode: true\n"
    (tmp_path / "phlo.yaml").write_text(original)
    (tmp_path / "phlo.yaml").chmod(0o640)
    runner = CliRunner()

    shown = runner.invoke(cli, ["migrate", "config"])
    assert shown.exit_code == 1, shown.output
    assert "+regulated: true" in shown.output
    assert "Nothing was changed" in shown.output
    assert (tmp_path / "phlo.yaml").read_text() == original

    refused = runner.invoke(cli, ["migrate", "config", "--write", "--expect-sha256", "0" * 64])
    assert refused.exit_code == 1
    assert "changed since the upgrade was planned" in refused.output
    assert (tmp_path / "phlo.yaml").read_text() == original

    written = runner.invoke(cli, ["migrate", "config", "--write"])
    assert written.exit_code == 0, written.output
    assert (tmp_path / "phlo.yaml").read_text() == (
        "# mine\nformat_version: 2\nname: demo\nregulated: true\n"
    )
    assert (tmp_path / "phlo.yaml").stat().st_mode & 0o777 == 0o640
    (backup,) = (tmp_path / ".phlo" / "config-backups").iterdir()
    assert backup.read_text() == original
    assert backup.name.startswith("phlo.yaml.format-1.")

    again = runner.invoke(cli, ["migrate", "config"])
    assert again.exit_code == 0
    assert "already format 2" in again.output


def test_migrate_config_lists_blockers_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("regulated: true\nregulated_mode: false\n")

    result = CliRunner().invoke(cli, ["migrate", "config", "--write"])

    assert result.exit_code == 1
    assert "disagree" in result.output
    assert not (tmp_path / ".phlo").exists()
