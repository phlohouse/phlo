"""`phlo init --transform phlo-transform` and the image builds that carry its engine."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services import utils as services_utils
from phlo.cli.main import cli
from phlo.config.transformation import active_transformation_provider
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery


@pytest.mark.parametrize(
    ("stack", "extra"),
    [("lakehouse", "phlo[defaults,transform]"), ("ducklake", "phlo[ducklake,transform]")],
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
    assert config["env"] == {"PHLO_TRANSFORMATION_PROVIDER": "phlo-transform"}
    assert active_transformation_provider(project) == "transform"
    workspace = tomllib.loads((project / "phlo.toml").read_text())
    assert workspace["transform"]["default_materialization"] == "table"
    assert (project / "transforms").is_dir()


def test_dbt_stays_the_default(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project)])
    assert result.exit_code == 0, result.output
    assert '"phlo[defaults]"' in (project / "pyproject.toml").read_text()
    assert not (project / "phlo.toml").exists()
    assert "env" not in yaml.safe_load((project / "phlo.yaml").read_text())


def test_providers_supply_image_build_args(monkeypatch: pytest.MonkeyPatch) -> None:
    class Provider:
        def get_image_build_args(self) -> dict[str, str]:
            return {"PHLO_TRANSFORM_REF": "a" * 40, "EMPTY": ""}

    class Broken:
        def get_image_build_args(self) -> dict[str, str]:
            raise RuntimeError("boom")

    class EntryPoint:
        def __init__(self, name: str, plugin: type) -> None:
            self.name = name
            self.plugin = plugin

        def load(self):
            return self.plugin

    monkeypatch.setattr(
        "importlib.metadata.entry_points",
        lambda group: [EntryPoint("broken", Broken), EntryPoint("transform", Provider)],
    )
    assert services_utils.provider_image_build_args() == {"PHLO_TRANSFORM_REF": "a" * 40}
    # phlo.yaml env: wins over the provider.
    assert services_utils.apply_provider_image_build_args({"PHLO_TRANSFORM_REF": "mine"}) == {
        "PHLO_TRANSFORM_REF": "mine"
    }


def _service() -> ServiceDefinition:
    return ServiceDefinition(
        name="dagster-code",
        description="test",
        image="ghcr.io/phlohouse/phlo-dagster:0.19.0",
        build={
            "context": ".",
            "dockerfile": "dagster/Dockerfile",
            "args": {"PHLO_TRANSFORM_REF": "${PHLO_TRANSFORM_REF:-}"},
            "local_args": ["PHLO_TRANSFORM_REF"],
        },
    )


@pytest.mark.parametrize(("value", "pulls"), [("", True), ("a" * 40, False)])
def test_a_set_local_build_arg_builds_the_image_here(
    tmp_path: Path, value: str, pulls: bool
) -> None:
    config = ComposeGenerator(ServiceDiscovery())._service_image_config(
        _service(), tmp_path, {"PHLO_TRANSFORM_REF": value}
    )
    assert ("image" in config) is pulls
    assert "local_args" not in config["build"]
    assert config["build"]["args"] == {"PHLO_TRANSFORM_REF": "${PHLO_TRANSFORM_REF:-}"}


def test_engine_images_declare_the_transform_build() -> None:
    """Every image built from the Dagster or API Dockerfile can carry the engine."""
    root = Path(__file__).resolve().parents[2] / "packages"
    for manifest in (
        root / "phlo-dagster/src/phlo_dagster/service.yaml",
        root / "phlo-dagster/src/phlo_dagster/dagster-code.yaml",
        root / "phlo-dagster/src/phlo_dagster/dagster-daemon.yaml",
        root / "phlo-api/src/phlo_api/service.yaml",
    ):
        build = yaml.safe_load(manifest.read_text())["build"]
        assert build["local_args"] == ["PHLO_TRANSFORM_REF"], manifest
        assert "PHLO_TRANSFORM_REF" in build["args"], manifest
    for dockerfile in (
        root / "phlo-dagster/src/phlo_dagster/Dockerfile",
        root / "phlo-api/src/phlo_api/Dockerfile",
    ):
        text = dockerfile.read_text()
        assert "AS phlo-transform-build" in text
        assert "COPY --from=phlo-transform-build /opt/phlo-transform/bin/ /usr/local/bin/" in text


@pytest.mark.parametrize(
    "existing",
    [
        "env:\n  KEEP: one\nname: demo\n",
        "name: demo\nenv:  # template settings\n  KEEP: one\n",
        "name: demo\nenv:",
    ],
)
def test_transform_env_joins_an_existing_env_block(existing: str) -> None:
    from phlo.cli.templates.stacks import _with_transform_env

    config = yaml.safe_load(_with_transform_env(existing))
    assert config["env"]["PHLO_TRANSFORMATION_PROVIDER"] == "phlo-transform"
    if "KEEP" in existing:
        assert config["env"]["KEEP"] == "one"


def test_transform_env_refuses_an_inline_env_value() -> None:
    from phlo.cli.templates.stacks import _with_transform_env

    with pytest.raises(ValueError, match="inline env"):
        _with_transform_env("env: {KEEP: one}\n")
