"""An asset that reads a table runs after the assets that declare they write it."""

from typing import Any

import pytest

from phlo.capabilities.asset_roles import EXTERNAL_DEPS_METADATA_KEY, READS_METADATA
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import AssetSpec


def _asset(key: str, **fields: Any) -> AssetSpec:
    return AssetSpec(key=key, group=None, description=None, **fields)


def _read(
    reads: dict[str, str | None], *writers: AssetSpec, deps: tuple[str, ...] = ()
) -> AssetSpec:
    """Return the reader as the registry lists it, registered before what it reads."""
    registry = CapabilityRegistry()
    for asset in (_asset("model", reads=reads, deps=list(deps)), *writers):
        registry.register("asset", asset)
    return next(asset for asset in registry.list("asset") if asset.key == "model")


@pytest.mark.parametrize(
    "metadata",
    [
        {"phlo/relation": "raw.orders"},
        {"phlo/relation": 'iceberg."raw"."ORDERS"'},
        {"output_tables": ["raw.customers", "raw.orders"]},
        {"phlo/relation": "raw.events", "rejected_rows_table": "raw.orders"},
    ],
    ids=["one table", "quoted, with a catalogue", "several tables", "rejected rows"],
)
def test_reader_depends_on_the_asset_that_writes_the_table(metadata: dict[str, object]) -> None:
    model = _read({"raw.orders": None}, _asset("any_loader", metadata=metadata), deps=("stg",))

    assert model.deps == ["stg", "any_loader"]
    assert model.metadata[READS_METADATA] == {"raw.orders": ["any_loader"]}
    assert EXTERNAL_DEPS_METADATA_KEY not in model.metadata


def test_reader_depends_on_every_asset_that_writes_the_table() -> None:
    north = _asset("north", metadata={"phlo/relation": "raw.orders"})
    south = _asset("south", metadata={"phlo/relation": "raw.orders"})

    assert _read({"raw.orders": None}, north, south).deps == ["north", "south"]


def test_same_table_name_in_another_schema_is_another_table() -> None:
    other = _asset("other", metadata={"phlo/relation": "bronze.orders"})

    assert _read({"raw.orders": None}, other).deps == []


def test_table_that_nothing_writes_falls_back_to_the_given_key() -> None:
    model = _read({"raw.orders": "shop.orders", "raw.items": None})

    assert model.deps == ["shop.orders"]
    # The graph check warns about it, as it does for any key no asset has.
    assert model.metadata[EXTERNAL_DEPS_METADATA_KEY] == ["shop.orders"]


def test_given_key_that_names_an_asset_wins() -> None:
    named = _asset("shop.orders")
    writer = _asset("loader", metadata={"phlo/relation": "raw.orders"})

    assert _read({"raw.orders": "shop.orders"}, named, writer).deps == ["shop.orders"]


def test_asset_does_not_depend_on_itself() -> None:
    registry = CapabilityRegistry()
    registry.register(
        "asset",
        _asset("model", reads={"gold.a": None}, metadata={"phlo/relation": "gold.a"}),
    )

    assert registry.list("asset")[0].deps == []
