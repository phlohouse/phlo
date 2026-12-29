"""
End-to-end tests for pipeline discovery and definitions building.

Builds real definitions from user-project layouts using temporary directories;
no external services are required.
"""

from pathlib import Path
from unittest.mock import patch

from dagster import Definitions
from phlo_dagster.framework.definitions import build_definitions
from phlo_dagster.framework.discovery import discover_user_pipelines

from phlo.exceptions import PhloConfigError


def _collect_asset_names(defs: Definitions) -> list[str]:
    names: list[str] = []
    for asset in list(defs.assets or []):
        if hasattr(asset, "keys"):
            names.extend(str(key) for key in asset.keys)  # type: ignore[attr-defined]
        elif hasattr(asset, "key"):
            names.append(asset.key.to_string())  # type: ignore[attr-defined]
    return names


def test_discover_empty_pipelines_directory(tmp_path):
    """Test discovering pipelines from empty directory."""
    domains_path = Path(tmp_path) / "domains"
    domains_path.mkdir()

    # Should return Definitions (may have dbt/publishing assets from config)
    defs = discover_user_pipelines(domains_path, clear_registries=True)

    assert isinstance(defs, Definitions)
    # Assets may include auto-discovered dbt/publishing assets from project config


def test_discover_pipelines_falls_back_when_orchestrator_plugin_missing(tmp_path):
    """Test discovery falls back to local Dagster adapter when entry-point lookup fails."""
    domains_path = Path(tmp_path) / "domains"
    domains_path.mkdir()

    with patch(
        "phlo_dagster.framework.assembly.get_active_orchestrator",
        side_effect=PhloConfigError("Orchestrator adapter 'dagster' is not installed."),
    ):
        defs = discover_user_pipelines(domains_path, clear_registries=True)

    assert isinstance(defs, Definitions)


def test_discover_pipelines_with_simple_asset(tmp_path):
    """Test discovering a simple ingestion pipeline."""
    domains_path = Path(tmp_path) / "domains"
    domains_path.mkdir()

    # Create a simple pipeline file
    ingestion_dir = domains_path / "ingestion"
    ingestion_dir.mkdir()
    (ingestion_dir / "__init__.py").write_text("")

    # Create a simple ingestion pipeline
    pipeline_content = '''"""
Simple test pipeline.
"""

from phlo_dlt import phlo_ingestion
from dlt.sources.rest_api import rest_api
from pandera.pandas import DataFrameModel


class TestSchema(DataFrameModel):
    id: str


@phlo_ingestion(
    table_name="test_data",
    unique_key="id",
    group="test",
    validation_schema=TestSchema,
)
def test_pipeline(partition_date: str):
    """Test pipeline for discovery."""
    source = rest_api(
        client={
            "base_url": "https://api.example.com",
        },
        resources=[
            {
                "name": "test",
                "endpoint": {"path": "test"},
            }
        ],
    )
    return source
'''
    (ingestion_dir / "test_pipeline.py").write_text(pipeline_content)

    # Discover pipelines
    defs = discover_user_pipelines(domains_path, clear_registries=True)

    # Should find the asset
    assert isinstance(defs, Definitions)
    assets = list(defs.assets or [])
    assert len(assets) > 0

    # Check that the asset has the correct name
    asset_names = _collect_asset_names(defs)

    assert any("dlt_test_data" in name for name in asset_names)


def test_build_definitions_with_user_pipelines(tmp_path):
    """Test building complete definitions with user pipelines."""
    domains_path = Path(tmp_path) / "domains"
    domains_path.mkdir()

    # Create minimal pipeline structure
    (domains_path / "__init__.py").write_text("")

    # Build definitions (should work even with empty pipelines)
    defs = build_definitions(domains_path=domains_path)

    assert isinstance(defs, Definitions)
    # Should at least have resources
    assert defs.resources is not None


def test_discover_pipelines_collects_plain_dagster_assets(tmp_path):
    """Test pipeline discovery includes module-level Dagster @asset definitions."""
    domains_path = Path(tmp_path) / "domains"
    publishing_dir = domains_path / "publishing"
    publishing_dir.mkdir(parents=True)
    (domains_path / "__init__.py").write_text("")
    (publishing_dir / "__init__.py").write_text("")
    (publishing_dir / "events.py").write_text(
        """
from dagster import asset

@asset(group_name="publishing")
def publish_demo_marts():
    return {"rows": 1}
"""
    )

    defs = discover_user_pipelines(domains_path, clear_registries=True)

    assert isinstance(defs, Definitions)
    asset_names = _collect_asset_names(defs)
    assert any("publish_demo_marts" in name for name in asset_names)


def test_discover_pipelines_collects_asset_jobs_and_partitioned_schedules(tmp_path):
    """Jobs from define_asset_job and partitioned schedules load like assets do."""
    domains_path = Path(tmp_path) / "domains"
    publishing_dir = domains_path / "publishing"
    publishing_dir.mkdir(parents=True)
    (domains_path / "__init__.py").write_text("")
    (publishing_dir / "__init__.py").write_text("")
    (publishing_dir / "daily.py").write_text(
        """
import dagster as dg

daily = dg.DailyPartitionsDefinition(start_date="2026-01-01")

@dg.asset(partitions_def=daily)
def daily_rows():
    return 1

daily_job = dg.define_asset_job("daily_job", selection=["daily_rows"])
daily_schedule = dg.build_schedule_from_partitioned_job(daily_job)
"""
    )

    defs = discover_user_pipelines(domains_path, clear_registries=True)

    repository = defs.get_repository_def()
    assert repository.has_job("daily_job")
    assert [schedule.job_name for schedule in repository.schedule_defs] == ["daily_job"]


def test_build_definitions_without_domains_path(tmp_path):
    """Test that build_definitions handles missing pipelines gracefully."""
    non_existent = Path(tmp_path) / "nonexistent"

    # Should not raise, just log warning
    defs = build_definitions(domains_path=non_existent)

    assert isinstance(defs, Definitions)


def test_cli_init_command_structure(tmp_path):
    """Test that phlo init creates correct project structure."""
    from phlo.cli.main import _create_project_structure

    project_dir = Path(tmp_path) / "test-project"

    _create_project_structure(
        project_dir, "test-project", "basic", "lake", "dbt", orchestrator="dagster"
    )

    # Check that all expected files/directories exist
    assert (project_dir / "domains").is_dir()
    assert (project_dir / "domains" / "__init__.py").exists()
    assert (project_dir / "dbt").is_dir()
    assert (project_dir / "dbt" / "dbt_project.yml").exists()
    assert (project_dir / "tests").is_dir()
    assert (project_dir / "pyproject.toml").exists()
    assert (project_dir / ".env.example").exists()
    assert (project_dir / ".gitignore").exists()
    assert (project_dir / "README.md").exists()

    # Check pyproject.toml content
    pyproject_content = (project_dir / "pyproject.toml").read_text()
    assert 'name = "test-project"' in pyproject_content
    assert '"phlo[lake,dagster]"' in pyproject_content


def test_cli_init_minimal_template(tmp_path):
    """Test that minimal template doesn't create dbt structure."""
    from phlo.cli.main import _create_project_structure

    project_dir = Path(tmp_path) / "minimal-project"

    _create_project_structure(
        project_dir, "minimal-project", "minimal", "lake", "dbt", orchestrator="dagster"
    )

    # It has a place for domains, and no dbt project
    assert (project_dir / "domains").is_dir()
    assert not (project_dir / "dbt").exists()
