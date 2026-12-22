"""`phlo init --stack` picks the providers a new project installs and selects."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services.utils import (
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
    assert api_provider_extras(config) == "ducklake,duckdb"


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
        # Nothing selected: each data capability's family default.
        (None, "iceberg,nessie,trino"),
        ({}, "iceberg,nessie,trino"),
        # Unselected families keep their defaults; the chosen engine replaces Trino.
        (
            {"capabilities": {"defaults": {"query_engine": "clickhouse"}}},
            "iceberg,nessie,clickhouse",
        ),
        # An object store outside the stack brings its provider.
        ({"object_store": {"provider": "s3"}}, "iceberg,nessie,trino,s3"),
        # A provider phlo-api publishes no extra for is left out.
        ({"capabilities": {"defaults": {"query_engine": "unknown"}}}, "iceberg,nessie"),
    ],
)
def test_api_provider_extras(config: dict | None, expected: str) -> None:
    assert api_provider_extras(config) == expected


def test_api_provider_extras_follow_phlo_api_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new provider only needs a phlo-api extra of its name; none are listed in phlo."""
    from phlo.cli.commands.services import utils

    monkeypatch.setattr(utils, "published_api_extras", lambda: frozenset({"newstore"}))
    config = {"capabilities": {"defaults": {"table_store": "newstore"}}}
    assert api_provider_extras(config) == "newstore"


def test_api_provider_extras_add_installed_query_engines() -> None:
    config = {"capabilities": {"defaults": {"table_store": "iceberg", "query_engine": "trino"}}}
    extras = api_provider_extras(config, ("duckdb", "trino", "unknown")).split(",")
    assert extras[-1] == "duckdb"
    assert extras.count("trino") == 1
    assert "unknown" not in extras


def test_installed_query_engines_asks_each_plugin() -> None:
    # The development environment installs these engine plugins.
    assert {"duckdb", "trino"} <= set(installed_query_engines())


@pytest.mark.parametrize("template", ["minimal", "basic", "csv-batch"])
def test_dbos_projects_need_no_services(tmp_path: Path, template: str) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(
        cli, ["init", str(project), "--template", template, "--orchestrator", "dbos"]
    )
    assert result.exit_code == 0, result.output
    assert "phlo services" not in result.output
    dependencies = (project / "pyproject.toml").read_text(encoding="utf-8")
    assert '"phlo[ducklake-core,dbos' in dependencies
    config = yaml.safe_load((project / "phlo.yaml").read_text(encoding="utf-8"))
    assert config["env"]["PHLO_ORCHESTRATOR"] == "dbos"
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "phlo services" not in readme and "Dagster" not in readme
    assert "phlo worker" in readme


def test_airflow_readme_names_airflow(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--orchestrator", "airflow"])
    assert result.exit_code == 0, result.output
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "Airflow is available at" in readme and "Dagster" not in readme


def test_dbos_refuses_a_stack_reached_from_inside_docker(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli, ["init", str(tmp_path / "p"), "--orchestrator", "dbos", "--stack", "lakehouse"]
    )
    assert result.exit_code == 2
    assert "use --stack ducklake" in result.output
