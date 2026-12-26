"""Tests for logical references: unresolved refs are looked up again, resolved
refs map to physical catalog.schema.table names via the registry."""

from __future__ import annotations

import pytest

from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import AssetSpec
from phlo.exceptions import PhloConfigError
from phlo.references import LogicalRelation, ref, source


@pytest.fixture
def loaded(monkeypatch: pytest.MonkeyPatch) -> CapabilityRegistry:
    registry = CapabilityRegistry()
    monkeypatch.setattr("phlo.references.get_capability_registry", lambda: registry)
    monkeypatch.setattr("phlo.references._discover_capabilities", lambda: None)
    return registry


def _orders(**metadata: str) -> AssetSpec:
    return AssetSpec(key="fct_orders", group=None, description=None, metadata=metadata)


def test_a_reference_finds_an_asset_that_is_loaded_after_it(loaded: CapabilityRegistry) -> None:
    relation = ref("fct_orders")
    assert relation.is_resolved is False
    assert repr(relation) == "LogicalRelation(asset_key='fct_orders')"

    loaded.register("asset", _orders(schema="gold", table="orders"))

    assert str(relation) == '"gold"."orders"'


def test_a_reference_without_a_table_says_what_to_do(loaded: CapabilityRegistry) -> None:
    relation = ref("fct_orders")
    with pytest.raises(PhloConfigError, match="No asset called 'fct_orders' is loaded") as error:
        str(relation)
    assert "inside the function" in str(error.value)

    loaded.register("asset", _orders())
    with pytest.raises(PhloConfigError, match="does not say which table it writes"):
        relation.render()


def test_ref_resolves_dbt_model_metadata_from_registry() -> None:
    registry = CapabilityRegistry()
    registry.register(
        "asset",
        AssetSpec(
            key="fct_orders",
            group="gold",
            description=None,
            kinds={"dbt", "table"},
            metadata={
                "catalog": "iceberg",
                "schema": "analytics",
                "table": "fct_orders_v2",
                "relation": '"iceberg"."analytics"."fct_orders_v2"',
            },
        ),
    )

    relation = ref("fct_orders", registry=registry, discover=False)

    assert relation == LogicalRelation(
        asset_key="fct_orders",
        catalog="iceberg",
        schema="analytics",
        table="fct_orders_v2",
        relation='"iceberg"."analytics"."fct_orders_v2"',
        metadata={
            "catalog": "iceberg",
            "schema": "analytics",
            "table": "fct_orders_v2",
            "relation": '"iceberg"."analytics"."fct_orders_v2"',
        },
    )
    assert relation.is_resolved is True
    assert str(relation) == '"iceberg"."analytics"."fct_orders_v2"'


def test_source_uses_dbt_source_asset_key_mapping() -> None:
    registry = CapabilityRegistry()
    registry.register(
        "asset",
        AssetSpec(
            key="raw.orders",
            group="raw",
            description=None,
            kinds={"dbt", "table"},
            metadata={"database": "iceberg", "namespace": "raw", "table_name": "orders"},
        ),
    )

    relation = source("raw", "orders", registry=registry, discover=False)

    assert relation.asset_key == "raw.orders"
    assert relation.catalog == "iceberg"
    assert relation.schema == "raw"
    assert relation.table == "orders"
    assert relation.render() == '"iceberg"."raw"."orders"'


def test_render_quotes_catalog_schema_table_identifiers() -> None:
    relation = LogicalRelation(
        asset_key="orders",
        catalog="iceberg",
        schema="sales data",
        table='orders"2026',
    )

    assert relation.render() == '"iceberg"."sales data"."orders""2026"'


def test_top_level_ref_and_source_are_public_exports() -> None:
    import phlo

    assert "ref" in phlo.__all__
    assert "source" in phlo.__all__
    assert phlo.ref("orders", discover=False) == ref("orders", discover=False)
    assert phlo.source("raw", "orders", discover=False) == source("raw", "orders", discover=False)


def test_a_loaded_table_keeps_the_schema_it_is_written_to() -> None:
    registry = CapabilityRegistry()
    registry.register(
        "asset",
        AssetSpec(
            key="dlt_orders",
            group="raw",
            description=None,
            metadata={"table_name": "orders", "phlo/relation": "raw.orders"},
        ),
    )

    assert ref("dlt_orders", registry=registry, discover=False).render() == '"raw"."orders"'
