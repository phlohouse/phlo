"""`phlo init --stack` picks the providers a new project installs and selects."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services.utils import (
    DEFAULT_API_EXTRAS,
    api_provider_extras,
    installed_query_engines,
)
from phlo.cli.main import cli


@pytest.mark.parametrize("template", ["minimal", "basic", "csv-batch"])
def test_ducklake_stack_selects_ducklake_and_duckdb(tmp_path: Path, template: str) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(
        cli, ["init", str(project), "--template", template, "--stack", "ducklake"]
    )
    assert result.exit_code == 0, result.output
    dependencies = tomllib.loads((project / "pyproject.toml").read_text())["project"][
        "dependencies"
    ]
    assert "phlo[ducklake]" in dependencies
    assert "phlo[defaults]" not in dependencies
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    assert config["capabilities"]["defaults"] == {
        "table_store": "ducklake",
        "catalog": "ducklake",
        "query_engine": "duckdb",
    }
    assert api_provider_extras(config) == "dagster,dlt,ducklake,duckdb"


def test_default_stack_is_unchanged(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--template", "basic"])
    assert result.exit_code == 0, result.output
    assert '"phlo[defaults]"' in (project / "pyproject.toml").read_text()
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    assert config["capabilities"]["defaults"] == {"table_store": "iceberg", "query_engine": "trino"}


def test_unknown_stack_is_refused(tmp_path: Path) -> None:
    result = CliRunner().invoke(cli, ["init", str(tmp_path / "p"), "--stack", "cloud"])
    assert result.exit_code != 0
    assert "cloud" in result.output


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (None, DEFAULT_API_EXTRAS),
        ({}, DEFAULT_API_EXTRAS),
        ({"capabilities": {"defaults": {"query_engine": "clickhouse"}}}, None),
    ],
)
def test_api_provider_extras(config: dict | None, expected: str | None) -> None:
    extras = api_provider_extras(config)
    if expected is not None:
        assert extras == expected
    else:
        # Unselected families keep their defaults; the chosen engine replaces Trino.
        assert extras.split(",")[:2] == ["dagster", "dlt"]
        assert "clickhouse" in extras.split(",")
        assert "trino" not in extras.split(",")


def test_api_provider_extras_add_installed_query_engines() -> None:
    config = {"capabilities": {"defaults": {"table_store": "iceberg", "query_engine": "trino"}}}
    extras = api_provider_extras(config, ("duckdb", "trino", "unknown")).split(",")
    assert extras[-1] == "duckdb"
    assert extras.count("trino") == 1
    assert "unknown" not in extras


def test_installed_query_engines_asks_each_plugin() -> None:
    # The development environment installs these engine plugins.
    assert {"duckdb", "trino"} <= set(installed_query_engines())
