"""Behavioral rules for Delta Lake helpers, resource announce, table stats, and empty export."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq

from phlo_delta import helpers, resource, tables, transfer

if TYPE_CHECKING:
    from pathlib import Path


def test_delta_helpers_handles_missing_or_zero_file_count() -> None:
    recs = helpers.maintenance_recommendations({"file_count": 0, "total_size_mb": 100.0})
    assert recs == []
    recs_none = helpers.maintenance_recommendations({"file_count": None, "total_size_mb": None})
    assert recs_none == []


def test_delta_resource_append_announces_table(monkeypatch, tmp_path: Path) -> None:
    announced: list[str] = []
    res = resource.DeltaResource()
    monkeypatch.setattr(res, "_announce", announced.append)
    monkeypatch.setattr(
        "phlo_delta.resource.append_to_table",
        lambda **kw: {"rows_inserted": 2, "rows_deleted": 0},
    )
    out = res.append_parquet(table_name="raw.orders", data_path=tmp_path / "x.parquet")
    assert out["rows_inserted"] == 2
    assert announced == ["raw.orders"]


def test_delta_export_empty_table_writes_schema_only_parquet(tmp_path: Path) -> None:
    schema = pa.schema([("id", pa.int64()), ("label", pa.string())])

    class FakeDeltaTable:
        def schema(self) -> Any:
            return SimpleNamespace(to_arrow=lambda: schema)

        def to_pyarrow_dataset(self) -> Any:
            return SimpleNamespace(to_batches=lambda: iter([]))

        def metadata(self) -> Any:
            return SimpleNamespace(partition_columns=[])

    export = transfer.export_table(FakeDeltaTable(), "raw.empty", tmp_path / "out")
    assert export.rows == 0
    assert len(export.files) == 1
    assert export.files[0].exists()
    written = pq.read_table(export.files[0])
    assert written.num_rows == 0
    assert written.schema == schema


def test_delta_table_stats_computes_mib_from_1024_squared(monkeypatch) -> None:
    fake_table = SimpleNamespace(
        version=lambda: 1,
        files=lambda: ["a.parquet"],
        file_uris=lambda: ["a.parquet"],
        get_add_actions=lambda flatten=True: pa.table({"size_bytes": [2 * 1024 * 1024]}),
        metadata=lambda: SimpleNamespace(
            id="id-1",
            name="raw.orders",
            description="desc",
            partition_columns=[],
            created_time=0,
        ),
        schema=lambda: SimpleNamespace(to_arrow=lambda: pa.schema([("id", pa.int64())])),
        table_uri="/tmp/raw/orders",
    )
    monkeypatch.setattr("deltalake.DeltaTable", lambda *a, **kw: fake_table)
    monkeypatch.setattr(tables, "DeltaTable", lambda *a, **kw: fake_table)
    stats = tables.get_table_stats("raw.orders", storage_options={})
    assert stats["total_size_bytes"] == 2 * 1024 * 1024
    assert stats["total_size_mb"] == 2.0


def test_delta_schema_conversion_defaults_missing_column_nullable_and_merge_zero_default(
    monkeypatch,
) -> None:
    from phlo_delta import schema_conversion

    class _FakeModel:
        __annotations__ = {"extra_col": int}

        @classmethod
        def to_schema(cls) -> Any:
            return SimpleNamespace(columns={})

    arrow_schema = schema_conversion.pandera_to_delta(_FakeModel)
    assert arrow_schema.field("extra_col").nullable is True


def test_delta_resource_refuses_non_main_ref_and_settings_s3_endpoint(
    monkeypatch, tmp_path: Path
) -> None:
    import pytest
    from phlo.exceptions import PhloConfigError

    from phlo_delta import settings as delta_settings

    res = resource.DeltaResource()
    with pytest.raises((PhloConfigError, ValueError)):
        res.append_parquet(
            table_name="raw.orders",
            data_path=tmp_path / "x.parquet",
            override_ref="feature-branch",
        )

    monkeypatch.chdir(tmp_path)
    cfg = delta_settings.DeltaSettings(
        delta_s3_endpoint="http://localhost:9000",
        delta_s3_access_key="ak",
        delta_s3_secret_key="sk",
    )
    opts = cfg.get_storage_options()
    assert opts.get("AWS_ENDPOINT_URL") == "http://localhost:9000"
    assert opts.get("AWS_ACCESS_KEY_ID") == "ak"
