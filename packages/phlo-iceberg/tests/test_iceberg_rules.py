"""Behavioral rules for Iceberg schema alignment, conversion, migration, history, storage, tables and evidence."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from phlo_iceberg import (
    evidence,
    helpers,
    history,
    history_adoption,
    plugin,
    resource,
    schema_alignment,
    schema_conversion,
    schema_migrator,
    storage,
    tables,
)
from phlo_iceberg.schema_conversion import SchemaConversionError


def test_iceberg_history_rejects_non_finite_floats() -> None:
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="non-finite"):
            history._validate_value(bad, "id", is_hash=False)


def test_iceberg_schema_conversion_rejects_dict_fields() -> None:
    with pytest.raises(SchemaConversionError, match="Dicts are not supported"):
        schema_conversion._map_type("meta", dict[str, str])


def test_iceberg_schema_alignment_checks_struct_length_and_required_nulls() -> None:
    s1 = pa.struct([("a", pa.int64())])
    s2 = pa.struct([("a", pa.int64()), ("b", pa.string())])
    assert schema_alignment._compatible_type(s1, s2) is False

    target = pa.schema([pa.field("id", pa.int64(), nullable=False)])
    bad_table = pa.table({"id": pa.array([1, None], type=pa.int64())})
    with pytest.raises(ValueError, match="null"):
        schema_alignment._align_arrow_table_to_target_schema(
            bad_table, target, table_name="raw.orders"
        )


def test_iceberg_schema_migrator_refuses_unapproved_breaking_plan() -> None:
    migrator = schema_migrator.IcebergSchemaMigrator()
    plan = SimpleNamespace(
        table_name="raw.orders",
        requires_approval=True,
        changes=[],
    )
    with pytest.raises(ValueError, match="requires approval"):
        migrator.apply_plan(plan=plan, approved=False)


def test_iceberg_storage_requires_parse_location_and_fs_by_scheme() -> None:
    from phlo.capabilities.maintenance import MaintenancePreconditionError

    for io_obj in (
        SimpleNamespace(parse_location=lambda x: x),
        SimpleNamespace(fs_by_scheme=lambda x: x),
        SimpleNamespace(),
    ):
        with pytest.raises(MaintenancePreconditionError, match="recursive object listing"):
            storage.list_storage_files(io_obj, "s3://bucket/path")


def test_iceberg_tables_expire_snapshots_refuses_both_days_and_hours() -> None:
    with pytest.raises(ValueError, match="not both"):
        tables.expire_snapshots("raw.orders", older_than_days=7, older_than_hours=24)


def test_iceberg_evidence_marks_incomplete_only_when_success_and_after_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[dict[str, Any]] = []
    monkeypatch.setattr(
        evidence,
        "emit_observation",
        lambda **kw: emitted.append(kw["resources"][0]["metadata"]),
    )

    ctx = {"project_id": "shop", "run_id": "r1"}
    evidence.emit_mutation(
        context=ctx,
        operation="append",
        table_name="raw.orders",
        ref="main",
        status="success",
        before={"state": "available", "snapshot_id": 1},
        after={"state": "unavailable"},
    )
    assert emitted[-1]["evidence_completeness"] == "incomplete"

    evidence.emit_mutation(
        context=ctx,
        operation="append",
        table_name="raw.orders",
        ref="main",
        status="success",
        before={"state": "available", "snapshot_id": 1},
        after={"state": "available", "snapshot_id": 2},
    )
    assert emitted[-1].get("evidence_completeness") != "incomplete"


def test_iceberg_plugin_declares_snapshots_schema_evolution_and_time_travel() -> None:
    specs = plugin.IcebergResourceProvider().get_table_stores()
    assert specs[0].support.supports_snapshots is True
    assert specs[0].support.supports_schema_evolution is True
    assert specs[0].support.supports_time_travel is True


def test_iceberg_resource_drop_table_ref_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_refs: list[str] = []
    monkeypatch.setattr(
        "phlo_iceberg.tables.delete_table", lambda name, ref="main": seen_refs.append(ref)
    )
    res = resource.IcebergResource(ref="dev")
    res.drop_table(table_name="raw.orders")
    res.drop_table(table_name="raw.orders", override_ref="staging")
    assert seen_refs == ["dev", "staging"]


def test_iceberg_resource_complete_inventory_formats_modified_at() -> None:
    ts = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    observed = {
        "s3://b/a": SimpleNamespace(
            identity="a",
            path="s3://b/a",
            size_bytes=10,
            modified_at=ts,
            checksum_or_version="v1",
        ),
        "s3://b/b": SimpleNamespace(
            identity="b",
            path="s3://b/b",
            size_bytes=20,
            modified_at=None,
            checksum_or_version="v2",
        ),
    }
    inv = resource._complete_inventory("s3://b/", ts, observed, 1)
    by_path = {obj.path: obj for obj in inv.objects}
    assert by_path["s3://b/a"].modified_at == ts
    assert by_path["s3://b/b"].modified_at is None


def test_iceberg_history_adoption_rejects_concurrent_metadata_change(monkeypatch) -> None:
    from phlo.capabilities.history import HistoryPolicy

    calls = 0

    class FakeCatalog:
        def load_table(self, name: str) -> Any:
            nonlocal calls
            calls += 1
            loc = "s3://bucket/meta/v1.json" if calls == 1 else "s3://bucket/meta/v2.json"
            return SimpleNamespace(metadata_location=loc, schema=lambda: None, properties={})

    monkeypatch.setattr(history_adoption, "get_catalog", lambda ref="main": FakeCatalog())
    monkeypatch.setattr(history_adoption, "_policy_properties", lambda schema, policy: {})
    monkeypatch.setattr(history_adoption, "_validate", lambda *a, **kw: {"compatible": True})
    with pytest.raises(ValueError, match="Table revision changed during validation"):
        history_adoption.adopt_history_table(
            "raw.orders",
            HistoryPolicy(entity_key="id", version_key="ver", payload_hash_column="row_hash"),
            expected_metadata_location="s3://bucket/meta/v1.json",
            operation_id="op-1",
            operator="alice",
            reason="migrate",
        )


def test_iceberg_helpers_handles_missing_file_count() -> None:
    recs = helpers.maintenance_recommendations(
        {"file_count": None, "snapshot_count": 0, "total_size_mb": 0}
    )
    assert isinstance(recs, list)


def test_iceberg_helpers_partition_transform_and_recommendations() -> None:
    with pytest.raises(ValueError, match="transform"):
        helpers.temporal_partition("ts", "decade")

    small_many = helpers.maintenance_recommendations(
        {"file_count": 200, "snapshot_count": 1, "total_size_mb": 200.0}
    )
    assert any("compact" in r.lower() or "small" in r.lower() for r in small_many)

    large_many = helpers.maintenance_recommendations(
        {"file_count": 200, "snapshot_count": 1, "total_size_mb": 200 * 128.0}
    )
    assert not any("small" in r.lower() for r in large_many)


def test_iceberg_schema_alignment_duplicate_columns_and_utc_timezone_aliases() -> None:
    target = pa.schema([("a", pa.int64())])
    dup = pa.Table.from_arrays([pa.array([1]), pa.array([2])], names=["a", "a"])
    with pytest.raises(ValueError, match="Duplicate source column names"):
        schema_alignment._align_arrow_table_to_target_schema(dup, target, table_name="raw.orders")

    assert (
        schema_alignment._compatible_type(
            pa.timestamp("us", tz="UTC"), pa.timestamp("us", tz="+00:00")
        )
        is True
    )
    assert (
        schema_alignment._compatible_type(
            pa.timestamp("us", tz="UTC"), pa.timestamp("us", tz="America/New_York")
        )
        is False
    )


def test_iceberg_history_adoption_refuses_non_main_ref_and_retention_zero_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo.capabilities.history import HistoryPolicy

    from phlo_iceberg import retention

    monkeypatch.setattr(
        history_adoption,
        "_require_direct_write",
        lambda ref: (
            (_ for _ in ()).throw(ValueError("direct write required")) if ref != "main" else None
        ),
    )
    with pytest.raises(ValueError, match="direct write required"):
        history_adoption.adopt_history_table(
            "raw.orders",
            HistoryPolicy(entity_key="id", version_key="ver", payload_hash_column="h"),
            expected_metadata_location="s3://b/v1.json",
            operation_id="op-1",
            operator="alice",
            reason="test",
            ref="feature-branch",
        )

    bounds = retention._limits_of({"affected_objects": None, "affected_bytes": None})
    assert bounds == {"max_affected_objects": 0, "max_affected_bytes": 0}


def test_iceberg_tables_list_snapshots_handles_present_and_missing_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snap_with = SimpleNamespace(
        snapshot_id=1,
        parent_snapshot_id=None,
        timestamp_ms=1_700_000_000_000,
        summary=SimpleNamespace(
            operation=SimpleNamespace(value="append"),
            additional_properties={"added-records": "10"},
        ),
    )
    snap_without = SimpleNamespace(
        snapshot_id=2,
        parent_snapshot_id=1,
        timestamp_ms=1_700_000_001_000,
        summary=None,
    )
    fake_table = SimpleNamespace(snapshots=lambda: [snap_with, snap_without])
    monkeypatch.setattr(
        tables, "get_catalog", lambda ref="main": SimpleNamespace(load_table=lambda n: fake_table)
    )
    rows = tables.list_table_snapshots("raw.orders")
    by_id = {r["snapshot_id"]: r for r in rows}
    assert by_id[1]["operation"] == "append"
    assert by_id[1]["summary"] == {"added-records": "10"}
    assert by_id[2]["operation"] is None
    assert by_id[2]["summary"] == {}


def test_iceberg_helpers_boundary_history_unhashable_expire_zero_and_additive_policy() -> None:
    # Exact boundary: file_count == 1 does not trigger compaction; 2 does.
    at_1 = helpers.maintenance_recommendations(
        {"file_count": 1, "snapshot_count": 1, "total_size_mb": 1.0}
    )
    at_2 = helpers.maintenance_recommendations(
        {"file_count": 2, "snapshot_count": 1, "total_size_mb": 2.0}
    )
    assert "consider_compaction" not in at_1
    assert "consider_compaction" in at_2

    # Unhashable key value (list) is rejected by hash(value).
    with pytest.raises(ValueError, match="scalar values"):
        history._validate_value([1, 2], "id", is_hash=False)

    # expire_snapshots refuses older_than_days == 0 and older_than_hours == 0.
    with pytest.raises(ValueError):
        tables.expire_snapshots("raw.orders", older_than_days=0)
    with pytest.raises(ValueError):
        tables.expire_snapshots("raw.orders", older_than_hours=0)

    # _format_duration_hours returns "1d" for 24h and "12h" for 12h.
    if hasattr(resource, "_format_duration_hours"):
        assert resource._format_duration_hours(24) == "1d"
        assert resource._format_duration_hours(12) == "12h"
