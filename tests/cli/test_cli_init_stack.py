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
from phlo.cli.templates.stacks import (
    STACKS,
    current_stack,
    switch_capabilities,
    switch_extras,
)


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


def test_dbos_runs_in_a_service_of_the_lakehouse_stack(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(
        cli, ["init", str(project), "--orchestrator", "dbos", "--stack", "lakehouse"]
    )
    assert result.exit_code == 0, result.output
    assert "phlo services start" in result.output
    dependencies = (project / "pyproject.toml").read_text(encoding="utf-8")
    assert '"phlo[lakehouse-core,dbos' in dependencies
    config = yaml.safe_load((project / "phlo.yaml").read_text(encoding="utf-8"))
    assert config["env"]["PHLO_ORCHESTRATOR"] == "dbos"
    assert config["services"]["dbos-worker"] == {"enabled": True}
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "dbos-worker" in readme and "Dagster" not in readme


def _pyproject(extras: str) -> str:
    return f'[project]\nname = "x"\ndependencies = ["phlo[{extras}]>=0.20", "phlo-dlt"]\n'


@pytest.mark.parametrize("extras", ["ducklake,files", "airflow,ducklake-core"])
def test_switching_extras_there_and_back_leaves_the_text_as_it_was(extras: str) -> None:
    small, big = STACKS["ducklake"], STACKS["lakehouse"]
    text = _pyproject(extras)
    assert current_stack(text) is small
    both = switch_extras(text, small, big, keep_source=True)
    assert current_stack(both) is None
    moved = switch_extras(text, small, big, keep_source=False)
    assert current_stack(moved) is big
    assert ">=0.20" in moved and "phlo-dlt" in moved
    assert switch_extras(moved, big, small, keep_source=False) == text


def test_switching_providers_keeps_comments_and_other_choices() -> None:
    small, big = STACKS["ducklake"], STACKS["lakehouse"]
    text = (
        "name: shop  # ours\n"
        "capabilities:\n"
        "  defaults:\n"
        "    table_store: ducklake\n"
        "    catalog: ducklake\n"
        "    query_engine: duckdb\n"
        "    orchestrator: airflow\n"
        "# keep me\n"
        "schedules: {}\n"
    )
    moved = switch_capabilities(text, small, big)
    assert "# ours" in moved and "# keep me" in moved
    assert yaml.safe_load(moved)["capabilities"]["defaults"] == {
        **big.capabilities,
        "orchestrator": "airflow",
    }
    assert yaml.safe_load(switch_capabilities(moved, big, small)) == yaml.safe_load(text)


def test_switching_a_project_that_chose_no_providers_selects_the_new_ones() -> None:
    small, big = STACKS["ducklake"], STACKS["lakehouse"]
    moved = switch_capabilities("name: shop\n", big, small)
    assert yaml.safe_load(moved)["capabilities"]["defaults"] == small.capabilities


def test_switching_refuses_a_provider_of_another_stack() -> None:
    text = "capabilities:\n  defaults:\n    table_store: delta\n"
    with pytest.raises(ValueError, match="table_store: delta"):
        switch_capabilities(text, STACKS["lakehouse"], STACKS["ducklake"])
