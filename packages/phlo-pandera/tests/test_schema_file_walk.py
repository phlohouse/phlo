"""Tests the schema file walk that Pandera schema discovery imports from."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo_pandera.cli_schema_utils import _schema_files

if TYPE_CHECKING:
    from pathlib import Path


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return path


def test_the_walk_finds_what_the_glob_found_without_build_output(tmp_path: Path) -> None:
    root = tmp_path / "domains"
    wanted = {
        _touch(root / "schemas" / "orders.py"),
        _touch(root / "ingestion" / "crm" / "schemas" / "customers.py"),
        _touch(root / "transforms" / "dbt" / "schemas" / "marts.py"),
    }
    (root / "transforms" / "dbt" / "dbt_project.yml").write_text("name: demo\n")
    for skipped in (
        root / "transforms" / "dbt" / "target" / "schemas" / "compiled.py",
        root / "transforms" / "dbt" / "logs" / "schemas" / "log.py",
        root / "transforms" / "dbt" / "dbt_packages" / "utils" / "schemas" / "x.py",
        root / ".venv" / "lib" / "schemas" / "vendored.py",
        root / "schemas" / "__pycache__" / "schemas" / "cached.py",
        root / "node_modules" / "schemas" / "js.py",
    ):
        _touch(skipped)
    _touch(root / "schemas" / "notes.txt")
    _touch(root / "schemas" / "nested" / "deeper.py")

    assert set(_schema_files(root)) == wanted
    glob_found = set(root.glob("**/schemas/*.py"))
    assert wanted <= glob_found


def test_a_target_directory_outside_a_dbt_project_is_still_searched(tmp_path: Path) -> None:
    schema = _touch(tmp_path / "domains" / "target" / "schemas" / "orders.py")

    assert _schema_files(tmp_path / "domains") == [schema]


def test_the_search_root_itself_is_not_a_schemas_directory(tmp_path: Path) -> None:
    root = tmp_path / "schemas"
    _touch(root / "top.py")
    nested = _touch(root / "schemas" / "nested.py")

    assert _schema_files(root) == [nested]
    assert set(root.glob("**/schemas/*.py")) == {nested}


def test_a_symlink_cycle_does_not_loop_the_walk(tmp_path: Path) -> None:
    root = tmp_path / "domains"
    schema = _touch(root / "ingestion" / "schemas" / "orders.py")
    (root / "ingestion" / "loop").symlink_to(root, target_is_directory=True)

    assert _schema_files(root) == [schema]
