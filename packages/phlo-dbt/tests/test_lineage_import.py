"""Tests for dbt manifest lineage import helpers.

Covers edge extraction from manifest nodes, persistence of assets and columns
into the sink, the skip path when no sink is configured, and the same-name
heuristic used to derive column-level lineage.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from phlo_dbt.lineage_import import (
    collect_asset_lineage,
    extract_column_lineage,
    import_manifest_lineage,
)


def test_collect_asset_lineage_returns_edges_and_targets() -> None:
    manifest = {
        "nodes": {
            "model.demo.dim_pokemon": {
                "resource_type": "model",
                "schema": "gold",
                "name": "dim_pokemon",
                "depends_on": {"nodes": ["model.demo.stg_pokemon", "source.demo.raw_pokemon"]},
            },
            "model.demo.stg_pokemon": {
                "resource_type": "model",
                "schema": "silver",
                "name": "stg_pokemon",
                "depends_on": {"nodes": ["source.demo.raw_pokemon"]},
            },
        },
        "sources": {
            "source.demo.raw_pokemon": {
                "resource_type": "source",
                "source_name": "raw",
                "name": "pokemon",
            }
        },
    }

    edges, asset_keys = collect_asset_lineage(manifest)

    assert edges == [
        ("stg_pokemon", "dim_pokemon"),
        ("raw.pokemon", "dim_pokemon"),
        ("raw.pokemon", "stg_pokemon"),
    ]
    assert asset_keys == ["dim_pokemon", "stg_pokemon"]


def test_import_manifest_lineage_persists_assets_and_columns(monkeypatch, tmp_path) -> None:
    manifest_path = tmp_path / "target" / "manifest.json"
    manifest_path.parent.mkdir(parents=True)
    manifest = {
        "nodes": {
            "model.demo.dim_pokemon": {
                "resource_type": "model",
                "schema": "gold",
                "name": "dim_pokemon",
                "depends_on": {"nodes": ["model.demo.stg_pokemon"]},
                "columns": {"id": {}, "name": {}},
            },
            "model.demo.stg_pokemon": {
                "resource_type": "model",
                "schema": "silver",
                "name": "stg_pokemon",
                "depends_on": {"nodes": []},
                "columns": {"id": {}, "name": {}, "type": {}},
            },
        },
        "sources": {},
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    sink = SimpleNamespace()
    sink_calls: list[tuple[list[tuple[str, str]], list[str] | None, dict[str, object] | None]] = []
    column_calls: list[list[dict[str, object]]] = []
    sink.record_asset_edges = lambda edges, *, asset_keys=None, metadata=None, tags=None: (
        sink_calls.append((edges, asset_keys, metadata)) or len(edges)
    )
    sink.record_column_lineage = lambda mappings: column_calls.append(mappings) or len(mappings)
    monkeypatch.setattr("phlo_dbt.lineage_import._discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo_dbt.lineage_import._resolve_capability",
        lambda capability_type: (
            SimpleNamespace(name="phlo-lineage", provider=sink)
            if capability_type == "lineage_sink"
            else None
        ),
    )

    summary = import_manifest_lineage(manifest_path)

    assert summary == {"asset_edges": 1, "column_mappings": 2}
    assert sink_calls == [
        (
            [("stg_pokemon", "dim_pokemon")],
            ["dim_pokemon", "stg_pokemon"],
            {"source": "dbt", "manifest_path": str(manifest_path)},
        )
    ]
    assert column_calls == [
        [
            {
                "source_asset": "silver.stg_pokemon",
                "source_column": "id",
                "target_asset": "gold.dim_pokemon",
                "target_column": "id",
                "source_type": "dbt_heuristic",
            },
            {
                "source_asset": "silver.stg_pokemon",
                "source_column": "name",
                "target_asset": "gold.dim_pokemon",
                "target_column": "name",
                "source_type": "dbt_heuristic",
            },
        ]
    ]


def test_import_manifest_lineage_skips_when_no_sink(monkeypatch, tmp_path) -> None:
    manifest_path = tmp_path / "target" / "manifest.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps({"nodes": {}, "sources": {}}), encoding="utf-8")

    monkeypatch.setattr("phlo_dbt.lineage_import._discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo_dbt.lineage_import._resolve_capability",
        lambda capability_type: None,
    )

    assert import_manifest_lineage(manifest_path) == {"asset_edges": 0, "column_mappings": 0}


def test_extract_column_lineage_uses_same_name_heuristic() -> None:
    manifest = {
        "nodes": {
            "model.demo.dim_pokemon": {
                "resource_type": "model",
                "schema": "gold",
                "name": "dim_pokemon",
                "depends_on": {"nodes": ["model.demo.stg_pokemon"]},
                "columns": {"id": {}, "name": {}, "generation": {}},
            },
            "model.demo.stg_pokemon": {
                "resource_type": "model",
                "schema": "silver",
                "name": "stg_pokemon",
                "depends_on": {"nodes": []},
                "columns": {"id": {}, "name": {}, "type": {}},
            },
        }
    }

    assert extract_column_lineage(manifest) == [
        {
            "source_asset": "silver.stg_pokemon",
            "source_column": "id",
            "target_asset": "gold.dim_pokemon",
            "target_column": "id",
            "source_type": "dbt_heuristic",
        },
        {
            "source_asset": "silver.stg_pokemon",
            "source_column": "name",
            "target_asset": "gold.dim_pokemon",
            "target_column": "name",
            "source_type": "dbt_heuristic",
        },
    ]


def test_collect_asset_relations_names_models_and_sources_by_their_tables() -> None:
    from phlo_dbt.lineage_import import collect_asset_relations

    manifest = {
        "nodes": {
            "model.p.stg": {
                "resource_type": "model",
                "name": "stg",
                "schema": "silver",
                "alias": "stg_orders",
            },
            "test.p.t": {"resource_type": "test", "name": "t", "schema": "silver"},
        },
        "sources": {
            "source.p.raw.orders": {
                "resource_type": "source",
                "name": "orders",
                "schema": "raw",
                "identifier": "orders_v1",
            }
        },
    }
    translator = SimpleNamespace(get_asset_key=lambda props: f"key_{props['name']}")
    assert collect_asset_relations(manifest, translator=translator) == {
        "key_stg": "silver.stg_orders",
        "key_orders": "raw.orders_v1",
    }


def test_unnamed_source_is_the_asset_that_writes_its_table(monkeypatch) -> None:
    from phlo.capabilities.registry import CapabilityRegistry
    from phlo.capabilities.specs import AssetSpec

    from phlo_dbt.lineage_import import collect_tables_read

    registry = CapabilityRegistry()
    registry.register(
        "asset",
        AssetSpec(
            key="any_load",
            group=None,
            description=None,
            metadata={"output_tables": ["raw.orders_v1", "raw.refunds_v1"]},
        ),
    )
    monkeypatch.setattr("phlo.capabilities.registry._GLOBAL_REGISTRY", registry)
    manifest = {
        "nodes": {
            "model.p.stg": {
                "resource_type": "model",
                "name": "stg",
                "schema": "silver",
                "depends_on": {"nodes": ["source.p.shop.orders", "source.p.shop.items"]},
            },
            "model.p.refunds": {
                "resource_type": "model",
                "name": "refunds",
                "schema": "silver",
                "depends_on": {"nodes": ["source.p.shop.refunds"]},
            },
        },
        "sources": {
            f"source.p.shop.{name}": {
                "resource_type": "source",
                "source_name": "shop",
                "name": name,
                "schema": "raw",
                "identifier": f"{name}_v1",
            }
            for name in ("orders", "items", "refunds")
        },
    }

    edges, _ = collect_asset_lineage(manifest)

    assert edges == [("any_load", "stg"), ("shop.items", "stg"), ("any_load", "refunds")]
    # One load writes both tables, so each reader says which one it read.
    assert collect_tables_read(manifest) == {
        "stg": {"any_load": ["raw.orders_v1"], "shop.items": ["raw.items_v1"]},
        "refunds": {"any_load": ["raw.refunds_v1"]},
    }
