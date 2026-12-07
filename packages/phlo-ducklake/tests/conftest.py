"""A throwaway DuckLake in a temporary project for every test."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings


@pytest.fixture
def lake_settings(tmp_path: Path) -> DuckLakeSettings:
    settings = DuckLakeSettings(_project_root=tmp_path)
    settings._lake_root = tmp_path
    # Reuse one extension download across tests and runs.
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return settings


@pytest.fixture
def store(lake_settings: DuckLakeSettings) -> DuckLakeResource:
    return DuckLakeResource(lake_settings)
