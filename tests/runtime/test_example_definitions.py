"""Structural tests for Dagster definitions built from the market-data example."""

from pathlib import Path

import pytest

from tests.support import isolated_workflows_imports

_repository_root = Path(__file__).resolve().parents[2]
_workflows_path = _repository_root / "examples/lakehouses/market-data-fx/workflows"


@pytest.fixture(scope="module")
def example_defs():
    """Build the market-data example Definitions once when this module runs."""
    from phlo_dagster.framework.definitions import build_definitions

    # Another project's workflows may still be imported from the test file before this one.
    with isolated_workflows_imports():
        yield build_definitions(workflows_path=_workflows_path)


class TestDefinitionsStructure:
    """Validate the assembled Definitions object is wired correctly."""

    def test_definitions_have_assets_and_core_resources(self, example_defs):
        """Core resources (trino) are present alongside discovered assets."""
        from dagster import ResourceDefinition

        assets = list(example_defs.assets or [])
        assert assets, "expected at least one asset"
        resources = example_defs.resources or {}
        assert isinstance(resources.get("trino"), ResourceDefinition)
        assert isinstance(resources.get("table_store"), ResourceDefinition)

    def test_asset_keys_are_unique(self, example_defs):
        """Every asset key appears exactly once (no duplicates)."""
        assets = list(example_defs.assets or [])
        seen: list[str] = []
        for asset in assets:
            if hasattr(asset, "keys"):
                seen.extend(str(k) for k in asset.keys)
            else:
                k = getattr(asset, "key", None)
                if k:
                    seen.append(str(k))
        assert len(seen) == len(set(seen)), (
            f"duplicate asset keys: {[k for k in seen if seen.count(k) > 1]}"
        )
