"""A dbt project's views are created without running its tables."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo_dbt.plugin import DbtTransformationProvider

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "dbt"
    (root / "models").mkdir(parents=True)
    (root / "dbt_project.yml").write_text(
        "name: shop\nversion: '1.0'\nprofile: shop\nmodel-paths: [models]\n"
    )
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\ncapabilities:\n  defaults:\n"
        "    {table_store: ducklake, catalog: ducklake, query_engine: duckdb}\n"
    )
    monkeypatch.setenv("DBT_PROJECT_DIR", str(root))
    monkeypatch.setenv("DBT_PROFILES_DIR", str(root))
    monkeypatch.setenv("DBT_TARGET", "dev")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return root


def _model(project: Path, name: str, kind: str, sql: str) -> None:
    text = f"{{{{ config(materialized='{kind}') }}}}\n{sql}\n"
    (project / "models" / f"{name}.sql").write_text(text)


@pytest.mark.integration
def test_views_are_created_and_a_broken_one_is_named(project: Path) -> None:
    _model(project, "facts", "table", "select 1 as id")
    _model(project, "good", "view", "select 1 as id")
    _model(project, "above", "view", "select id from {{ ref('good') }}")
    _model(project, "bad", "view", "select no_such_column from {{ ref('good') }}")
    built = {view.name: view.error for view in DbtTransformationProvider().get_view_builder()()}

    assert built["good"] is None and built["above"] is None
    assert "no_such_column" in built["bad"]
    assert set(built) == {"good", "above", "bad"}


@pytest.mark.integration
def test_a_project_without_views_builds_nothing(project: Path) -> None:
    _model(project, "facts", "table", "select 1 as id")
    assert DbtTransformationProvider().get_view_builder()() == []


def test_the_tables_dbt_builds_on_the_way_are_its_own() -> None:
    provider = DbtTransformationProvider()
    assert provider.is_working_table("gold.sales__dbt_tmp")
    assert provider.is_working_table("gold.sales__dbt_backup")
    assert not provider.is_working_table("gold.sales")
