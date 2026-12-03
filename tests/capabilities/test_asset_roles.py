"""Asset roles are read from declarations, never from the engine that built them."""

from __future__ import annotations

from phlo.capabilities.asset_roles import (
    asset_type,
    is_ingestion,
    is_transform,
    landed_tables,
    supports_full_refresh,
    tag_list_declares,
)
from phlo.capabilities.specs import AssetSpec


def _asset(**kwargs) -> AssetSpec:
    return AssetSpec(key="any.asset", group=None, description=None, **kwargs)


def test_stage_comes_from_tags_then_metadata_whatever_the_kinds() -> None:
    assert is_ingestion(_asset(kinds={"anything"}, tags={"asset_type": "ingestion"}))
    assert is_transform(_asset(metadata={"asset_type": "transform"}))
    assert asset_type(_asset(kinds={"dlt", "dbt"})) is None
    assert not is_ingestion(_asset(kinds={"dlt"}))


def test_full_refresh_must_be_declared_supported() -> None:
    assert supports_full_refresh(_asset(tags={"phlo/full_refresh": "supported"}))
    assert not supports_full_refresh(_asset(kinds={"dbt"}))
    assert not supports_full_refresh(_asset(tags={"phlo/full_refresh": "no"}))


def test_landed_tables_reads_single_and_multiple_declarations() -> None:
    assert landed_tables(_asset(metadata={"table_name": "orders"})) == ["orders"]
    assert landed_tables(
        _asset(metadata={"table_name": "a", "output_tables": ["b", "a", "", 3]})
    ) == ["a", "b"]
    assert landed_tables(_asset()) == []


def test_tag_list_declares_matches_orchestrator_tag_lists() -> None:
    tags = [{"key": "phlo/full_refresh", "value": "supported"}, "junk"]
    assert tag_list_declares(tags, "phlo/full_refresh", "supported")
    assert not tag_list_declares(tags, "asset_type", "ingestion")
    assert not tag_list_declares(None, "asset_type", "ingestion")
