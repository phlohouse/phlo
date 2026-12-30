"""A project's local DuckLake files are named as backup state."""

from __future__ import annotations

from importlib.metadata import entry_points
from typing import TYPE_CHECKING

import pytest

from phlo_ducklake.project_state import state_paths

if TYPE_CHECKING:
    from pathlib import Path

DUCKLAKE_CONFIG = "name: p\ncapabilities:\n  defaults:\n    table_store: ducklake\n"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("DUCKLAKE_CATALOG", "DUCKLAKE_DATA_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(DUCKLAKE_CONFIG)
    return tmp_path


def test_default_lake_is_one_directory(project: Path) -> None:
    assert state_paths(project) == (".phlo/ducklake",)


def test_projects_without_ducklake_keep_nothing(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: p\n")
    assert state_paths(project) == ()


def test_catalogue_and_data_elsewhere_in_the_project(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DUCKLAKE_CATALOG", "sqlite:lake/meta/catalog.sqlite")
    monkeypatch.setenv("DUCKLAKE_DATA_PATH", "lake-data")
    assert state_paths(project) == ("lake-data", "lake/meta")


def test_remote_catalogue_and_data_are_not_project_files(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DUCKLAKE_CATALOG", "postgres:host=db dbname=lake")
    monkeypatch.setenv("DUCKLAKE_DATA_PATH", "s3://bucket/lake")
    assert state_paths(project) == ()


def test_registered_as_project_state() -> None:
    names = {item.name: item.value for item in entry_points(group="phlo.project_state")}
    assert names["ducklake"] == "phlo_ducklake.project_state:state_paths"


def test_a_new_pond_is_described_before_it_has_a_database_password(project: Path) -> None:
    config = project / "phlo.yaml"
    config.write_text(
        config.read_text(encoding="utf-8") + "\nenv:\n  DUCKLAKE_CATALOG: postgres\n",
        encoding="utf-8",
    )
    assert state_paths(project) == (".phlo/ducklake/data",)
