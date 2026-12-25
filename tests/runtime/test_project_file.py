"""phlo.yaml split over several files: read as one, and changed where a setting is."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from phlo.config.committed_project import read_committed_document
from phlo.config.project import ProjectConfigError, load_project_model
from phlo.config.project_file import (
    FileChange,
    ProjectFileError,
    project_file_names,
    project_file_stamps,
    read_project_document,
    read_project_files,
    settings_or_empty,
    write_changes,
    write_project_document,
)

MAIN = """\
# The shop.
name: shop
include:
  - config/*.yaml
services:
  trino:
    enabled: true
"""
ALERTS = """\
# Who hears about failures.
alerts:
  slack: true  # the team channel
"""


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


@pytest.fixture
def project(tmp_path: Path) -> Path:
    more = "services:\n  trino:\n    port: 8081\n"
    return _write(
        tmp_path,
        {"phlo.yaml": MAIN, "config/alerts.yaml": ALERTS, "config/services.yaml": more},
    )


def test_the_files_are_one_document(project: Path) -> None:
    assert read_project_document(project) == {
        "name": "shop",
        "services": {"trino": {"enabled": True, "port": 8081}},
        "alerts": {"slack": True},
    }
    assert project_file_names(project) == [
        "phlo.yaml",
        "config/alerts.yaml",
        "config/services.yaml",
    ]


def test_a_change_goes_to_the_file_with_the_setting(project: Path) -> None:
    document = read_project_document(project)
    document["alerts"] = {"slack": False, "email": True}
    document["services"]["trino"]["port"] = 9000

    changes = write_project_document(project, document)

    assert [change.path for change in changes] == ["config/alerts.yaml", "config/services.yaml"]
    assert (project / "phlo.yaml").read_text() == MAIN
    assert (project / "config/alerts.yaml").read_text().startswith("# Who hears")
    assert read_project_document(project) == document


def test_a_new_block_goes_to_the_main_file_and_a_new_key_to_its_block(project: Path) -> None:
    document = read_project_document(project)
    document["alerts"]["email"] = True
    document["backup"] = {"online": True}

    write_project_document(project, document)

    assert "email: true" in (project / "config/alerts.yaml").read_text()
    main = (project / "phlo.yaml").read_text()
    assert main.startswith(MAIN)
    assert "backup:" in main


def test_a_removed_setting_leaves_its_file(project: Path) -> None:
    document = read_project_document(project)
    del document["alerts"]

    changes = write_project_document(project, document)

    assert [change.path for change in changes] == ["config/alerts.yaml"]
    assert read_project_document(project) == document


def test_nothing_is_written_when_nothing_changes(project: Path) -> None:
    files = read_project_files(project)
    assert files.changed(files.document) == []


@pytest.mark.parametrize(
    ("main", "more", "message"),
    [
        ("name: a\n", "name: b\n", "name is set in both phlo.yaml and more.yaml"),
        ("wap: {enabled: true}\n", "wap: {enabled: true}\n", r"wap\.enabled is set in both"),
        ("", "include: [b.yaml]\n", "more.yaml: only phlo.yaml can include other files"),
        ("", "format_version: 1\n", "more.yaml: format_version belongs in phlo.yaml"),
        ("", "- a\n", "more.yaml root must be a mapping"),
        ("", "a: [\n", "more.yaml contains invalid YAML"),
    ],
)
def test_files_that_do_not_fit_together_are_named(
    tmp_path: Path, main: str, more: str, message: str
) -> None:
    _write(tmp_path, {"phlo.yaml": f"include: [more.yaml]\n{main}", "more.yaml": more})
    with pytest.raises(ProjectFileError, match=message):
        read_project_files(tmp_path)
    assert settings_or_empty(tmp_path) == {}


@pytest.mark.parametrize(
    ("include", "message"),
    [
        ("[more.yaml]", "names more.yaml, and there is no such file"),
        ("['conf/*.yaml']", "there is no such file"),
        ("[../more.yaml]", "in this project"),
        ("[/etc/more.yaml]", "in this project"),
        ("[more.json]", "in this project"),
        ("['[ab].yaml']", "in this project"),
        ("more.yaml", "is a list of files"),
    ],
)
def test_an_include_that_names_no_file_here_is_refused(
    tmp_path: Path, include: str, message: str
) -> None:
    _write(tmp_path, {"phlo.yaml": f"include: {include}\n"})
    with pytest.raises(ProjectFileError, match=message):
        read_project_files(tmp_path)


def test_an_empty_included_file_holds_nothing(tmp_path: Path) -> None:
    _write(tmp_path, {"phlo.yaml": "include: [more.yaml]\nname: a\n", "more.yaml": "# later\n"})
    assert read_project_document(tmp_path) == {"name": "a"}


def test_wildcards_reach_the_folders_they_name(tmp_path: Path) -> None:
    files = {
        "phlo.yaml": "include: ['conf/**/*.yaml', 'one/*.yml']\n",
        "conf/a.yaml": "a: 1\n",
        "conf/deep/er/b.yaml": "b: 1\n",
        "one/c.yml": "c: 1\n",
        "one/deep/d.yml": "d: 1\n",
    }
    assert read_project_document(_write(tmp_path, files)) == {"a": 1, "b": 1, "c": 1}


def test_a_changed_included_file_changes_the_stamps(project: Path) -> None:
    before = project_file_stamps(project)
    (project / "config/alerts.yaml").write_text(ALERTS + "backup: {}\n")
    assert project_file_stamps(project) != before


def _rule(table: str, user: str = "ann") -> dict[str, object]:
    return {"table": table, "users": [user], "row_filter": "true"}


def _rules(*tables: str) -> str:
    rows = [f"- {{table: {table}, users: [ann], row_filter: 'true'}}\n" for table in tables]
    return "access_policies:\n" + "".join(rows)


@pytest.fixture
def access(tmp_path: Path) -> Path:
    return _write(
        tmp_path,
        {
            "phlo.yaml": "name: shop\n" + _rules("s.a"),
            "access/tables/b.yaml": _rules("s.b"),
            "access/tables/more/c.yml": _rules("s.c"),
        },
    )


def test_table_rules_in_the_access_folder_are_added_together(access: Path) -> None:
    rules = read_project_document(access)["access_policies"]
    assert rules == [_rule("s.a"), _rule("s.b"), _rule("s.c")]


def test_a_changed_table_rule_stays_in_its_file(access: Path) -> None:
    rules = [_rule("s.a"), _rule("s.b", "bob"), _rule("s.new"), _rule("s.c")]

    changes = write_project_document(access, {"name": "shop", "access_policies": rules})

    assert [change.path for change in changes] == ["access/tables/b.yaml"]
    assert read_project_document(access)["access_policies"] == rules


def test_removing_every_table_rule_keeps_the_empty_list(access: Path) -> None:
    write_project_document(access, {"name": "shop", "access_policies": []})
    assert read_project_document(access) == {"name": "shop", "access_policies": []}


def test_a_commit_is_read_with_the_files_it_had(project: Path) -> None:
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=project, check=True)
    assert read_committed_document(project, "HEAD") == {}
    subprocess.run([*git, "add", "."], cwd=project, check=True)
    subprocess.run([*git, "commit", "-qm", "x"], cwd=project, check=True)
    before = read_project_document(project)
    (project / "config/alerts.yaml").unlink()
    (project / "config/other.yaml").write_text("backup: {online: true}\n")

    assert read_committed_document(project, "HEAD") == before


def test_changes_say_what_each_file_was(project: Path) -> None:
    document = read_project_document(project)
    document["name"] = "store"
    assert read_project_files(project).changed(document) == [
        FileChange("phlo.yaml", MAIN, MAIN.replace("name: shop", "name: store"))
    ]


def test_an_edit_made_in_the_meantime_is_not_written_over(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninclude: [more.yaml]\n")
    (tmp_path / "more.yaml").write_text("alerts: {a: 1}\n")
    changes = read_project_files(tmp_path).changed({"name": "store", "alerts": {"a": 2}})
    (tmp_path / "more.yaml").write_text("alerts: {a: 3}\n")

    with pytest.raises(ProjectFileError, match=r"more\.yaml was edited"):
        write_changes(tmp_path, changes)

    assert (tmp_path / "phlo.yaml").read_text().startswith("name: shop\n")


def test_a_wrong_setting_is_reported_with_its_file(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("wap: 3\ninclude: [more.yaml]\n")
    (tmp_path / "more.yaml").write_text("changes: {revue: optional}\n")
    with pytest.raises(ProjectConfigError) as refused:
        load_project_model(tmp_path)
    assert "wap" in str(refused.value) and "wap (in" not in str(refused.value)
    assert "changes.revue (in more.yaml)" in str(refused.value)


@pytest.mark.parametrize(
    ("link", "listed"),
    [
        ("more.yaml", "include: [more.yaml]\n"),
        ("config/more.yaml", "include: ['config/*.yaml']\n"),
        ("config", "include: ['config/*.yaml']\n"),
        ("config/deep", "include: ['config/**/*.yaml']\n"),
        ("access/tables/more.yaml", ""),
        ("access/tables", ""),
    ],
)
def test_a_link_out_of_the_project_is_refused(tmp_path: Path, link: str, listed: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "more.yaml").write_text("access_policies: []\n")
    root = tmp_path / "shop"
    (root / link).parent.mkdir(parents=True)
    (root / "phlo.yaml").write_text(listed)
    target = outside / "more.yaml" if link.endswith(".yaml") else outside
    (root / link).symlink_to(target)

    with pytest.raises(ProjectFileError, match="leads out of this project"):
        read_project_files(root)


def test_a_link_inside_the_project_is_followed(tmp_path: Path) -> None:
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "names.yaml").write_text("name: shop\n")
    (tmp_path / "config").symlink_to("shared")
    (tmp_path / "phlo.yaml").write_text("include: ['config/*.yaml']\n")

    write_changes(tmp_path, read_project_files(tmp_path).changed({"name": "store"}))

    assert (tmp_path / "shared" / "names.yaml").read_text() == "name: store\n"


def test_a_file_that_cannot_be_written_leaves_the_others_as_they_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninclude: [more.yaml]\n")
    (tmp_path / "more.yaml").write_text("alerts: {a: 1}\n")
    changes = read_project_files(tmp_path).changed({"name": "store", "alerts": {"a": 2}})
    write = Path.write_text

    def full(path: Path, text: str, **options: str) -> int:
        if "a: 2" in text:
            raise OSError("no space left")
        return write(path, text, **options)

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(OSError, match="no space left"):
        write_changes(tmp_path, changes)

    assert (tmp_path / "phlo.yaml").read_text().startswith("name: shop\n")
    assert (tmp_path / "more.yaml").read_text() == "alerts: {a: 1}\n"


@pytest.mark.parametrize(
    "above",
    ["---\n", "# About this file\n\n---\n", "%YAML 1.1\n---\n", "\ufeff", "\ufeff---  # start\n"],
)
def test_comments_stay_below_the_start_of_the_document(tmp_path: Path, above: str) -> None:
    text = f"{above}name: shop  # ours\n\n# Runs\nwap:\n  enabled: true  # for now\n"
    (tmp_path / "phlo.yaml").write_text(text, encoding="utf-8")
    document = read_project_document(tmp_path)
    document["wap"]["enabled"] = False
    write_project_document(tmp_path, document)
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8") == text.replace("true", "false")


def test_a_changed_value_keeps_its_comment_and_its_letters(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: 'a # b'  # not c\ndescription:  # nothing yet\nenv:  # shared\n  A: 1\n",
        encoding="utf-8",
    )
    write_project_document(tmp_path, {"name": "café", "description": "Café", "env": {"B": "2"}})
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8") == (
        "name: café  # not c\ndescription: Café  # nothing yet\nenv:  # shared\n  B: '2'\n"
    )


def test_windows_line_ends_stay(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_bytes(b"name: a\r\n# why\r\ntimezone: UTC\r\n")
    write_project_document(tmp_path, {"name": "b", "timezone": "UTC"})
    assert (tmp_path / "phlo.yaml").read_bytes() == b"name: b\r\n# why\r\ntimezone: UTC\r\n"


def test_a_name_that_is_there_twice_is_refused(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("env:\n  A: 1\n  B: 2\n  A: 3\n", encoding="utf-8")
    with pytest.raises(ProjectFileError, match="A is set twice.*\n.*line 4"):
        read_project_document(tmp_path)


def test_a_key_shared_with_an_anchor_may_be_set_again(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "x: &base {a: 1, b: 2}\ny:\n  <<: *base\n  a: 3\n", encoding="utf-8"
    )
    assert read_project_document(tmp_path)["y"] == {"a": 3, "b": 2}


def test_an_include_may_start_with_a_dot(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("include: [./config/*.yaml]\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "a.yaml").write_text("name: shop\n", encoding="utf-8")
    assert read_project_document(tmp_path) == {"name": "shop"}


def test_a_file_in_another_encoding_is_named(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("include: [a.yaml]\n", encoding="utf-8")
    (tmp_path / "a.yaml").write_bytes("name: café\n".encode("latin-1"))
    with pytest.raises(ProjectFileError, match="a.yaml is not UTF-8 text"):
        read_project_document(tmp_path)
