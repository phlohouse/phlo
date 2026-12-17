"""Entry-point registration and decorator-asset exposure."""

from __future__ import annotations

import re

from importlib.metadata import entry_points
from pathlib import Path

import pytest

from phlo import transform
from phlo.plugins.discovery import discover_plugins, get_global_registry
from phlo_transform.plugin import TransformAssetProvider, TransformProvider


@pytest.fixture(autouse=True)
def _clean_registries():
    transform.clear_transform_assets()
    get_global_registry().clear()
    yield
    transform.clear_transform_assets()
    get_global_registry().clear()


def test_package_registers_all_transform_entry_points() -> None:
    asset_entry = next(
        entry_point
        for entry_point in entry_points(group="phlo.plugins.assets")
        if entry_point.name == "transform"
    )
    provider_entry = next(
        entry_point
        for entry_point in entry_points(group="phlo.plugins.transformation_providers")
        if entry_point.name == "transform"
    )
    cli_entry = next(
        entry_point
        for entry_point in entry_points(group="phlo.plugins.cli")
        if entry_point.name == "transform"
    )

    assert asset_entry.load() is TransformAssetProvider
    assert provider_entry.load() is TransformProvider
    assert cli_entry.load()().metadata.name == "transform"


def test_providers_report_transform_metadata() -> None:
    assert TransformProvider().metadata.name == "transform"
    assert TransformAssetProvider().metadata.name == "transform"
    assert TransformProvider().metadata.homepage == "https://github.com/phlohouse/phlo-transform"


def test_sql_decorator_registers_without_manual_plugin_setup() -> None:
    @transform.sql(table="silver.orders", depends_on=["bronze.orders"])
    def orders() -> str:
        return "select * from bronze.orders"

    assets = TransformProvider().get_asset_retriever()()

    assert [asset.key for asset in assets] == ["transform_silver_orders"]
    assert assets[0].metadata["sql"] == "select * from bronze.orders"


def test_asset_provider_exposes_declared_assets() -> None:
    @transform.sql(table="gold.orders")
    def orders() -> str:
        return "select * from silver.orders"

    assets = list(TransformAssetProvider().get_assets())

    assert [asset.key for asset in assets] == ["transform_gold_orders"]


def test_phlo_discovers_transform_providers() -> None:
    discover_plugins(plugin_type="asset_provider", auto_register=True)
    discover_plugins(plugin_type="transformation_provider", auto_register=True)
    registry = get_global_registry()

    assert isinstance(registry.get("asset_provider", "transform"), TransformAssetProvider)
    assert isinstance(registry.get("transformation_provider", "transform"), TransformProvider)


def test_engine_is_built_into_the_images_only_when_the_project_uses_it(
    tmp_path, monkeypatch
) -> None:
    from phlo.plugins.compose.image_build import contributed_build_args, render_dockerfile
    from phlo_transform.binary import ENGINE_IMAGE, ENGINE_REVISION
    from phlo_transform.image_build import image_build

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_ROOT", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: p\n")
    assert image_build(tmp_path) is None

    (tmp_path / "phlo.toml").write_text("[transform]\n")
    contribution = image_build(tmp_path)
    assert contribution is not None
    assert contribution.extension_points == ("phlo-runtime",)
    # Nothing is compiled by default; setting the argument compiles that commit.
    assert contributed_build_args([contribution])["PHLO_TRANSFORM_REF"] == "${PHLO_TRANSFORM_REF:-}"
    # The pinned engine image is addressed by revision and digest.
    assert ENGINE_IMAGE.startswith(f"ghcr.io/phlohouse/phlo-transform-engine:{ENGINE_REVISION}@")
    assert re.fullmatch(r".*@sha256:[0-9a-f]{64}", ENGINE_IMAGE)
    dockerfile = (
        Path(__file__).resolve().parents[2] / "phlo-dagster/src/phlo_dagster/Dockerfile"
    ).read_text()
    rendered = render_dockerfile(dockerfile, [contribution])
    assert f"FROM {ENGINE_IMAGE} AS phlo-transform-prebuilt" in rendered
    assert "FROM phlo-runtime-base AS phlo-transform-build" in rendered
    assert rendered.index("AS phlo-transform-build") < rendered.index("AS runtime")
    prebuilt = "COPY --from=phlo-transform-prebuilt /phlo-transform /usr/local/bin/phlo-transform"
    compiled = "COPY --from=phlo-transform-build /opt/phlo-transform/bin/ /usr/local/bin/"
    approved = "COPY --from=phlo-transform-approved /opt/phlo-transform-approved/ /usr/local/bin/"
    # Later copies win: a compiled or approved engine replaces the pinned one.
    assert rendered.index(prebuilt) < rendered.index(compiled) < rendered.index(approved)
    assert rendered.index("AS runtime") < rendered.index("RUN phlo-transform --version")


def test_engine_state_is_registered_as_project_state() -> None:
    names = {item.name: item.value for item in entry_points(group="phlo.project_state")}
    assert names["transform"] == "phlo_transform.image_build:state_paths"


def test_the_engine_build_is_registered_for_images() -> None:
    names = {item.value for item in entry_points(group="phlo.image_builds")}
    assert "phlo_transform.image_build:image_build" in names


def test_state_paths_follow_each_workspace(tmp_path, monkeypatch) -> None:
    from phlo_transform.image_build import state_paths

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_TRANSFORM_ROOT", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: p\n")
    # Not using phlo-transform: nothing to keep.
    assert state_paths(tmp_path) == ()
    (tmp_path / "phlo.toml").write_text("[transform]\n")
    # The engine's state store travels with the tables it describes in a backup.
    assert state_paths(tmp_path) == (".phlo/transform",)
    (tmp_path / "phlo.toml").unlink()
    workspace = tmp_path / "workflows" / "transforms" / "native"
    workspace.mkdir(parents=True)
    (workspace / "phlo.toml").write_text("[transform]\n")
    assert state_paths(tmp_path) == ("workflows/transforms/native/.phlo/transform",)

    monkeypatch.setenv("PHLO_TRANSFORM_ROOT", "workflows/transforms/native")
    assert state_paths(tmp_path) == ("workflows/transforms/native/.phlo/transform",)
