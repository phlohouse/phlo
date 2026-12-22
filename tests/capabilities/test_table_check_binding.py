"""A check declared against a table runs with the asset that writes it."""

import pytest

from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec


def _writer(key: str, relation: str) -> AssetSpec:
    return AssetSpec(key=key, group=None, description=None, metadata={"phlo/relation": relation})


def _bound_key(assets: list[AssetSpec], **check: str) -> str:
    registry = CapabilityRegistry()
    for asset in assets:
        registry.register("asset", asset)
    registry.register("check", AssetCheckSpec(name="not_null", **check))
    return registry.list("check")[0].asset_key


@pytest.mark.parametrize("table", ["raw.events", 'iceberg."raw"."events"', "events"])
def test_check_moves_to_the_asset_that_writes_its_table(table: str) -> None:
    assets = [_writer("dlt_events", "raw.events")]

    assert _bound_key(assets, asset_key="events", table=table) == "dlt_events"


@pytest.mark.parametrize(
    "assets",
    [
        [],
        [_writer("dlt_events", "bronze.events")],
        [_writer("dlt_events", "raw.events"), _writer("sling_events", "raw.events")],
    ],
    ids=["no writer", "other schema", "two writers"],
)
def test_check_keeps_its_key_without_exactly_one_writer(assets: list[AssetSpec]) -> None:
    assert _bound_key(assets, asset_key="events", table="raw.events") == "events"


def test_explicit_asset_key_is_never_moved() -> None:
    assert _bound_key([_writer("dlt_events", "raw.events")], asset_key="report") == "report"
