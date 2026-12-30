"""`phlo init --transform phlo-transform` and the image builds that carry its engine."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.main import cli
from phlo.config.transformation import active_transformation_provider

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("installed_once")


@pytest.mark.parametrize(
    ("stack", "extra"),
    [("lake", "phlo[lake,dagster,transform]"), ("puddle", "phlo[puddle,dbos,transform]")],
)
def test_phlo_transform_project(tmp_path: Path, stack: str, extra: str) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(
        cli,
        [
            "init",
            str(project),
            "--template",
            "csv-batch",
            "--stack",
            stack,
            "--transform",
            "phlo-transform",
        ],
    )
    assert result.exit_code == 0, result.output
    dependencies = tomllib.loads((project / "pyproject.toml").read_text())["project"][
        "dependencies"
    ]
    assert extra in dependencies
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    assert config["env"]["PHLO_TRANSFORMATION_PROVIDER"] == "phlo-transform"
    assert active_transformation_provider(project) == "transform"
    workspace = tomllib.loads((project / "phlo.toml").read_text())
    assert workspace["transform"]["default_materialization"] == "table"
    assert not (project / "transforms").exists() and (project / "domains").is_dir()


def test_dbt_is_the_default_on_lake(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--stack", "lake"])
    assert result.exit_code == 0, result.output
    assert '"phlo[lake,dagster]"' in (project / "pyproject.toml").read_text()
    assert not (project / "phlo.toml").exists()
    assert "env" not in yaml.safe_load((project / "phlo.yaml").read_text())


@pytest.mark.parametrize(
    "existing",
    [
        "env:\n  KEEP: one\nname: demo\n",
        "name: demo\nenv:  # template settings\n  KEEP: one\n",
        "name: demo\nenv:",
    ],
)
def test_transform_env_joins_an_existing_env_block(existing: str) -> None:
    from phlo.cli.templates.stacks import _with_env

    config = yaml.safe_load(_with_env(existing, "PHLO_TRANSFORMATION_PROVIDER", "phlo-transform"))
    assert config["env"]["PHLO_TRANSFORMATION_PROVIDER"] == "phlo-transform"
    if "KEEP" in existing:
        assert config["env"]["KEEP"] == "one"


def test_transform_env_refuses_an_inline_env_value() -> None:
    from phlo.cli.templates.stacks import _with_env

    with pytest.raises(ValueError, match="inline env"):
        _with_env("env: {KEEP: one}\n", "OTHER", "two")
