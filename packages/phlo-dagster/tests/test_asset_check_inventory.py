"""Tests the repository-local, bounded asset-check metadata export."""

from __future__ import annotations

import json
from types import SimpleNamespace

import dagster as dg
import pytest
from dagster._core.definitions.assets.definition.cacheable_assets_definition import (
    AssetsDefinitionCacheableData,
    CacheableAssetsDefinition,
)
from dagster._core.workspace.context import WorkspaceProcessContext
from dagster._core.workspace.load_target import CompositeTarget, PythonFileTarget
from dagster_graphql.test.utils import execute_dagster_graphql

from phlo_dagster.framework.asset_check_inventory import (
    INVENTORY_METADATA_KEY,
    MAX_CHECKS_PER_ASSET,
    add_asset_check_inventory,
)


def _repository(check_name: str, *, include_check_only_target: bool = False) -> dg.Definitions:
    key = dg.AssetKey(["shared"])
    assets = [dg.AssetSpec(key, metadata={"existing": "kept"})]
    if include_check_only_target:
        assets.append(dg.AssetSpec("check_only"))

    @dg.asset_check(asset=key, name=check_name, description=f"{check_name} check")
    def check() -> dg.AssetCheckResult:
        return dg.AssetCheckResult(passed=True)

    checks = [check]
    if include_check_only_target:

        @dg.asset_check(asset=dg.AssetKey("check_only"), name="check_only_check")
        def check_only() -> dg.AssetCheckResult:
            return dg.AssetCheckResult(passed=True)

        checks.append(check_only)
    return add_asset_check_inventory(dg.Definitions(assets=assets, asset_checks=checks))


def test_duplicate_key_repositories_keep_each_local_definition_complete() -> None:
    production = _repository("shared_check")
    staging = _repository("shared_check")
    another_staging = _repository("staging_only")

    production_graph = production.get_repository_def().asset_graph
    staging_graph = staging.get_repository_def().asset_graph
    another_staging_graph = another_staging.get_repository_def().asset_graph
    assert {key.name for key in production_graph.asset_check_keys} == {"shared_check"}
    assert {key.name for key in staging_graph.asset_check_keys} == {"shared_check"}
    assert {key.name for key in another_staging_graph.asset_check_keys} == {"staging_only"}

    production_inventory = (
        production.resolve_asset_graph().get(dg.AssetKey("shared")).metadata[INVENTORY_METADATA_KEY]
    )
    staging_inventory = (
        another_staging.resolve_asset_graph()
        .get(dg.AssetKey("shared"))
        .metadata[INVENTORY_METADATA_KEY]
    )
    assert production_inventory["complete"] is True
    assert production_inventory["checks"] == [
        {"name": "shared_check", "description": "shared_check check"}
    ]
    assert staging_inventory["checks"] == [
        {"name": "staging_only", "description": "staging_only check"}
    ]
    assert production.resolve_asset_graph().get(dg.AssetKey("shared")).metadata["existing"] == (
        "kept"
    )


def test_graphql_export_is_local_for_overlapping_repository_keys(tmp_path) -> None:
    targets = []
    for location, check_name in (
        ("iot_prod", "shared_check"),
        ("iot_staging_shared", "shared_check"),
        ("iot_staging_only", "staging_only"),
    ):
        directory = tmp_path / location
        directory.mkdir()
        source = directory / "definitions.py"
        source.write_text(
            f"""import dagster as dg
from phlo_dagster.framework.asset_check_inventory import add_asset_check_inventory

@dg.asset(
    key="shared",
    check_specs=[dg.AssetCheckSpec(name={check_name!r}, asset="shared", description={location!r})],
)
def shared():
    return 1

defs = add_asset_check_inventory(dg.Definitions(assets=[shared]))
""",
            encoding="utf-8",
        )
        targets.append(PythonFileTarget(str(source), "defs", str(directory), location))

    query = """query LocalInventory($includeLegacy: Boolean!) {
      repositoriesOrError {
        ... on RepositoryConnection {
          nodes {
            name
            location { name }
            assetNodes {
              assetKey { path }
              metadataEntries {
                label
                ... on JsonMetadataEntry { jsonString }
              }
              assetChecksOrError(limit: 100) @include(if: $includeLegacy) {
                ... on AssetChecks { checks { name description } }
              }
            }
          }
        }
      }
    }"""
    with (
        dg.instance_for_test() as instance,
        WorkspaceProcessContext(instance, CompositeTarget(targets)) as workspace,
    ):
        result = execute_dagster_graphql(
            workspace.create_request_context(), query, {"includeLegacy": False}
        )
    assert not result.errors, result.errors
    repositories = result.data["repositoriesOrError"]["nodes"]
    inventories = {}
    for repository in repositories:
        asset_node = next(
            node for node in repository["assetNodes"] if node["assetKey"]["path"] == ["shared"]
        )
        assert "assetChecksOrError" not in asset_node
        entry = next(
            item
            for item in asset_node["metadataEntries"]
            if item["label"] == INVENTORY_METADATA_KEY
        )
        inventories[repository["location"]["name"]] = json.loads(entry["jsonString"])
    assert inventories["iot_prod"]["checks"] == [
        {"name": "shared_check", "description": "iot_prod"}
    ]
    assert inventories["iot_staging_shared"]["checks"] == [
        {"name": "shared_check", "description": "iot_staging_shared"}
    ]
    assert inventories["iot_staging_only"]["checks"] == [
        {"name": "staging_only", "description": "iot_staging_only"}
    ]


def test_check_only_nonmaterializable_target_is_included() -> None:
    definitions = _repository("shared_check", include_check_only_target=True)
    graph = definitions.resolve_asset_graph()
    inventory = graph.get(dg.AssetKey("check_only")).metadata[INVENTORY_METADATA_KEY]
    assert inventory["checks"] == [{"name": "check_only_check", "description": None}]


def test_inventory_preserves_resource_bindings_on_assets() -> None:
    query_resource = object()

    @dg.asset(required_resource_keys={"query"})
    def example_asset(context):
        return context.resources.query

    @dg.asset(required_resource_keys={"query"})
    def another_asset(context):
        return context.resources.query

    definitions = dg.Definitions(
        assets=[example_asset, another_asset],
        resources={"query": query_resource},
        metadata={"owner": "data-platform"},
    )
    definitions.resolve_asset_graph()

    with_inventory = add_asset_check_inventory(definitions)

    asset_defs = with_inventory.resolve_asset_graph().assets_defs
    assert len(asset_defs) == 2
    assert all(
        asset.resource_defs["query"].resource_fn(None) is query_resource for asset in asset_defs
    )
    assert with_inventory.resources["query"] is query_resource
    assert with_inventory.metadata["owner"].value == "data-platform"


def test_inventory_preserves_prebound_resource_definitions() -> None:
    query_resource = object()

    @dg.asset(required_resource_keys={"query"})
    def example_asset(context):
        return context.resources.query

    definitions = dg.Definitions(
        assets=[
            example_asset.with_resources(
                {
                    "query": dg.ResourceDefinition.hardcoded_resource(query_resource),
                    "io_manager": dg.mem_io_manager,
                }
            )
        ]
    )
    with_inventory = add_asset_check_inventory(definitions)
    asset = next(
        asset for asset in with_inventory.resolve_asset_graph().assets_defs if asset.has_keys
    )
    assert asset.resource_defs["query"].resource_fn(None) is query_resource


def test_definitions_builder_resolves_assets_with_shared_resources(monkeypatch, tmp_path) -> None:
    from phlo_dagster.framework import definitions as builder

    query_resource = object()

    @dg.asset(required_resource_keys={"query"})
    def example_asset(context):
        return context.resources.query

    user_definitions = dg.Definitions(assets=[example_asset], resources={"query": query_resource})
    monkeypatch.setattr(builder, "setup_logging", lambda: None)
    monkeypatch.setattr(builder, "get_settings", lambda: SimpleNamespace(workflows_path=tmp_path))
    monkeypatch.setattr(
        builder,
        "get_process_settings",
        lambda: SimpleNamespace(phlo_observatory_environment=None),
    )
    monkeypatch.setattr(
        builder, "discover_user_workflows", lambda *_args, **_kwargs: user_definitions
    )
    monkeypatch.setattr(builder, "maybe_refresh_contracts", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(builder.assembly, "collect_dagster_extension_definitions", lambda: None)
    monkeypatch.setattr(builder, "_collect_wap_definitions", lambda: None)
    monkeypatch.setattr(builder, "_ensure_core_resources", lambda definitions: definitions)
    monkeypatch.setattr(builder, "_default_executor", lambda: None)
    monkeypatch.setattr(
        builder,
        "merge_definitions_with_duplicate_diagnostics",
        lambda *definitions: dg.Definitions.merge(*definitions),
    )

    definitions = builder.build_definitions()
    graph = definitions.resolve_asset_graph()
    asset = next(asset for asset in graph.assets_defs if asset.has_keys)

    assert asset.resource_defs["query"].resource_fn(None) is query_resource


def test_inline_asset_check_is_included_in_complete_inventory() -> None:
    @dg.asset(check_specs=[dg.AssetCheckSpec(name="inline_quality", asset="embedded")])
    def embedded() -> tuple[int, dg.AssetCheckResult]:
        return 1, dg.AssetCheckResult(passed=True)

    definitions = add_asset_check_inventory(dg.Definitions(assets=[embedded]))
    graph = definitions.resolve_asset_graph()
    assert {key.name for key in graph.asset_check_keys} == {"inline_quality"}
    inventory = graph.get(dg.AssetKey("embedded")).metadata[INVENTORY_METADATA_KEY]
    assert inventory["complete"] is True
    assert inventory["checks"] == [{"name": "inline_quality", "description": None}]


def test_resolved_cacheable_asset_checks_are_exported() -> None:
    class CacheableAssets(CacheableAssetsDefinition):
        def __init__(self) -> None:
            super().__init__("cacheable-test")

        def compute_cacheable_data(self) -> list[AssetsDefinitionCacheableData]:
            return [
                AssetsDefinitionCacheableData(keys_by_output_name={"result": dg.AssetKey("cached")})
            ]

        def build_definitions(self, data: list[AssetsDefinitionCacheableData]):
            del data
            return [dg.AssetsDefinition(specs=[dg.AssetSpec("cached")])]

    @dg.asset_check(asset=dg.AssetKey("cached"), name="cached_quality")
    def cached_quality() -> dg.AssetCheckResult:
        return dg.AssetCheckResult(passed=True)

    definitions = add_asset_check_inventory(
        dg.Definitions(assets=[CacheableAssets()], asset_checks=[cached_quality])
    )
    graph = definitions.resolve_asset_graph()
    inventory = graph.get(dg.AssetKey("cached")).metadata[INVENTORY_METADATA_KEY]
    assert inventory["complete"] is True
    assert inventory["checks"] == [{"name": "cached_quality", "description": None}]


def test_cacheable_single_key_without_output_map_is_not_duplicated() -> None:
    class SingleKeyCacheableAssets(CacheableAssetsDefinition):
        def __init__(self) -> None:
            super().__init__("single-key-cacheable-test")

        def compute_cacheable_data(self) -> list[AssetsDefinitionCacheableData]:
            return [AssetsDefinitionCacheableData(keys_by_output_name=None)]

        def build_definitions(self, data: list[AssetsDefinitionCacheableData]):
            del data
            return [dg.AssetsDefinition(specs=[dg.AssetSpec("cached_single")])]

    definitions = add_asset_check_inventory(dg.Definitions(assets=[SingleKeyCacheableAssets()]))

    graph = definitions.resolve_asset_graph()
    assert len(graph.assets_defs) == 1
    assert INVENTORY_METADATA_KEY in graph.get(dg.AssetKey("cached_single")).metadata


def test_source_asset_metadata_and_check_target_are_preserved() -> None:
    # Keep the deprecated input to verify compatibility with existing user definitions.
    with pytest.warns(DeprecationWarning, match=r"Class `SourceAsset` is deprecated"):
        source = dg.SourceAsset("source", metadata={"owner": "team"}, description="external")

    @dg.asset_check(asset=dg.AssetKey("source"), name="source_check")
    def source_check() -> dg.AssetCheckResult:
        return dg.AssetCheckResult(passed=True)

    definitions = add_asset_check_inventory(
        dg.Definitions(assets=[source], asset_checks=[source_check])
    )
    graph = definitions.resolve_asset_graph()
    source_node = graph.get(dg.AssetKey("source"))
    assert source_node.is_external
    assert source_node.description == "external"
    assert source_node.metadata["owner"] == "team"
    assert source_node.metadata[INVENTORY_METADATA_KEY]["checks"] == [
        {"name": "source_check", "description": None}
    ]
    assert definitions.get_repository_def().asset_graph.asset_check_keys == {
        dg.AssetCheckKey(dg.AssetKey("source"), "source_check")
    }


def test_inventory_marks_bounded_out_definitions_incomplete() -> None:
    key = dg.AssetKey("shared")
    checks = []
    for index in range(MAX_CHECKS_PER_ASSET + 1):

        @dg.asset_check(asset=key, name=f"check_{index:03}")
        def check() -> dg.AssetCheckResult:
            return dg.AssetCheckResult(passed=True)

        checks.append(check)
    definitions = add_asset_check_inventory(
        dg.Definitions(assets=[dg.AssetSpec(key)], asset_checks=checks)
    )
    graph = definitions.resolve_asset_graph()
    inventory = graph.get(dg.AssetKey("shared")).metadata[INVENTORY_METADATA_KEY]
    assert inventory["complete"] is False
    assert inventory["checks"] == []
