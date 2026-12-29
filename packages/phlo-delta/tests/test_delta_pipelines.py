"""Whole-operation behavioral tests for Delta table writes, deletes, schema changes, and retention.

Drives ``DeltaResource``, ``DeltaSchemaMigrator``, and retention helpers against real local
Delta Lake tables in ``tmp_path``, verifying exact row counts, version history, rollback,
vacuum, and that every refusal leaves the table unchanged.
"""

from __future__ import annotations

import inspect
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import TableExport
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.exceptions import PhloConfigError

from phlo_delta import retention as delta_retention
from phlo_delta.resource import DeltaResource
from phlo_delta.schema_migrator import DeltaSchemaMigrator
from phlo_delta.settings import DeltaSettings


@pytest.fixture
def local_delta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeltaResource:
    """Configure DeltaSettings to store real Delta tables on local disk in tmp_path."""
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir(parents=True, exist_ok=True)
    settings = DeltaSettings(
        delta_warehouse_path=str(warehouse),
        delta_s3_endpoint="http://localhost:9000",
        delta_s3_access_key="test-key",
        delta_s3_secret_key="test-secret",
    )
    monkeypatch.setattr("phlo_delta.tables.get_settings", lambda: settings)
    monkeypatch.setattr("phlo_delta.resource.get_settings", lambda: settings)
    monkeypatch.setattr("phlo_delta.retention.get_settings", lambda: settings)
    monkeypatch.setattr("phlo_delta.resource.announce_file_table", lambda **kw: False)
    return DeltaResource()


def _write_parquet(path: Path, schema: pa.Schema, rows: dict[str, list[Any]]) -> Path:
    pq.write_table(pa.table(rows, schema=schema), path)
    return path


def test_delta_full_write_merge_overwrite_delete_compact_rollback_and_vacuum_lifecycle(
    local_delta: DeltaResource, tmp_path: Path
) -> None:
    schema = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            pa.field("name", pa.string(), nullable=True),
            pa.field("amount", pa.int64(), nullable=True),
        ]
    )

    # 1. Create table and verify initial state.
    table = local_delta.ensure_table(table_name="raw.events", schema=schema)
    assert table is not None
    assert local_delta.get_table("raw.events") is not None
    assert local_delta.count_rows(table_name="raw.events") == 0

    # 2. Empty parquet append is a no-op with exact zero stats.
    empty_pq = _write_parquet(
        tmp_path / "empty.parquet", schema, {"id": [], "name": [], "amount": []}
    )
    empty_res = local_delta.append_parquet(table_name="raw.events", data_path=empty_pq)
    assert empty_res == {"rows_inserted": 0, "rows_deleted": 0}
    assert local_delta.count_rows(table_name="raw.events") == 0

    # 3. Append initial rows and verify exact return stats.
    batch1 = _write_parquet(
        tmp_path / "batch1.parquet",
        schema,
        {"id": [1, 2], "name": ["alice", "bob"], "amount": [10, 20]},
    )
    append_res = local_delta.append_parquet(table_name="raw.events", data_path=batch1)
    assert append_res == {"rows_inserted": 2, "rows_deleted": 0}
    assert local_delta.count_rows(table_name="raw.events") == 2
    v_after_append = local_delta.list_snapshots(table_name="raw.events", limit=5)[0]["version"]

    # 4. Merge upsert: duplicate key without order_by is refused; with order_by="amount" last wins.
    batch2 = _write_parquet(
        tmp_path / "batch2.parquet",
        schema,
        {"id": [2, 2, 3], "name": ["bob-old", "bob-new", "carol"], "amount": [21, 25, 30]},
    )
    with pytest.raises(ValueError, match="deduplication_order_by"):
        local_delta.merge_parquet(table_name="raw.events", data_path=batch2, unique_key="id")
    assert local_delta.count_rows(table_name="raw.events") == 2

    merge_res = local_delta.merge_parquet(
        table_name="raw.events",
        data_path=batch2,
        unique_key="id",
        deduplication_order_by="amount",
    )
    assert merge_res == {"rows_inserted": 1, "rows_updated": 1, "rows_deleted": 0}
    assert local_delta.count_rows(table_name="raw.events") == 3
    merged_rows = sorted(
        local_delta.get_table("raw.events").to_pyarrow_table(engine="datafusion").to_pylist(),
        key=lambda r: r["id"],
    )
    assert merged_rows == [
        {"id": 1, "name": "alice", "amount": 10},
        {"id": 2, "name": "bob-new", "amount": 25},
        {"id": 3, "name": "carol", "amount": 30},
    ]

    # 5. Delete rows matching predicate.
    del_res = local_delta.delete_rows(table_name="raw.events", predicate="id = 1")
    assert del_res == {"rows_deleted": -1}
    assert local_delta.count_rows(table_name="raw.events") == 2

    # 6. Overwrite replaces all rows and returns exact stats.
    batch3 = _write_parquet(
        tmp_path / "batch3.parquet",
        schema,
        {"id": [99], "name": ["replaced"], "amount": [999]},
    )
    ow_res = local_delta.overwrite_parquet(table_name="raw.events", data_path=batch3)
    assert ow_res == {"rows_inserted": 1, "rows_deleted": 0}
    assert local_delta.count_rows(table_name="raw.events") == 1

    # 7. Export and import rows round-trip: refuses overwrite when replace=False, succeeds with replace=True.
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    exported = local_delta.export_table(table_name="raw.events", directory=export_dir)
    with pytest.raises(PhloConfigError, match="already has 1 rows"):
        local_delta.import_table(export=exported, replace=False)
    imported = local_delta.import_table(export=exported, replace=True)
    assert imported == {"rows_inserted": 1, "rows_deleted": 1}
    assert local_delta.count_rows(table_name="raw.events") == 1

    # 7. Compact preserves rows and returns compaction metrics.
    compact_res = local_delta.compact(table_name="raw.events")
    assert "compaction" in compact_res
    assert local_delta.count_rows(table_name="raw.events") == 1

    # 8. Rollback restores the earlier snapshot version and its exact rows.
    rb_res = local_delta.rollback_to_snapshot(table_name="raw.events", snapshot_id=v_after_append)
    assert rb_res == {"rolled_back_to": v_after_append}
    assert local_delta.count_rows(table_name="raw.events") == 2

    # 9. Vacuum returns files_removed count.
    vac_res = local_delta.vacuum(table_name="raw.events", retain_hours=168)
    assert vac_res["files_removed"] == 0
    assert isinstance(vac_res["removed_files"], list)


_DELTA_REFUSAL_OPERATIONS = (
    "observe_table_state",
    "list_table_names",
    "describe_table",
    "ensure_table",
    "append_parquet",
    "merge_parquet",
    "overwrite_parquet",
    "delete_rows",
    "compact",
    "count_rows",
    "export_table",
    "import_table",
    "count_rows_older_than",
    "delete_rows_older_than",
    "expire_history",
)


def test_delta_override_ref_table_covers_every_method() -> None:
    methods_with_ref = {
        name
        for name, member in inspect.getmembers(DeltaResource, predicate=inspect.isfunction)
        if not name.startswith("_") and "override_ref" in inspect.signature(member).parameters
    }
    assert methods_with_ref == set(_DELTA_REFUSAL_OPERATIONS)


@pytest.mark.parametrize("operation", _DELTA_REFUSAL_OPERATIONS)
def test_delta_unsupported_override_ref_refuses_and_changes_nothing(
    local_delta: DeltaResource, tmp_path: Path, operation: str
) -> None:
    schema = pa.schema([("id", pa.int64())])
    local_delta.ensure_table(table_name="raw.guarded", schema=schema)
    pq_path = _write_parquet(tmp_path / "one.parquet", schema, {"id": [1]})
    local_delta.append_parquet(table_name="raw.guarded", data_path=pq_path)
    version_before = local_delta.list_snapshots(table_name="raw.guarded", limit=1)[0]["version"]
    export = TableExport(
        table_name="raw.guarded",
        schema=schema,
        files=(pq_path,),
        rows=1,
        partition_spec=(),
    )
    cutoff = datetime(2026, 12, 1, tzinfo=UTC)

    with pytest.raises(
        PhloConfigError,
        match="Delta table_store does not support refs; got override_ref='dev-branch'",
    ):
        if operation == "observe_table_state":
            local_delta.observe_table_state(table_name="raw.guarded", override_ref="dev-branch")
        elif operation == "list_table_names":
            local_delta.list_table_names(override_ref="dev-branch")
        elif operation == "describe_table":
            local_delta.describe_table(table_name="raw.guarded", override_ref="dev-branch")
        elif operation == "ensure_table":
            local_delta.ensure_table(
                table_name="raw.guarded", schema=schema, override_ref="dev-branch"
            )
        elif operation == "append_parquet":
            local_delta.append_parquet(
                table_name="raw.guarded", data_path=pq_path, override_ref="dev-branch"
            )
        elif operation == "merge_parquet":
            local_delta.merge_parquet(
                table_name="raw.guarded",
                data_path=pq_path,
                unique_key="id",
                override_ref="dev-branch",
            )
        elif operation == "overwrite_parquet":
            local_delta.overwrite_parquet(
                table_name="raw.guarded", data_path=pq_path, override_ref="dev-branch"
            )
        elif operation == "delete_rows":
            local_delta.delete_rows(
                table_name="raw.guarded", predicate="id = 1", override_ref="dev-branch"
            )
        elif operation == "compact":
            local_delta.compact(table_name="raw.guarded", override_ref="dev-branch")
        elif operation == "count_rows":
            local_delta.count_rows(table_name="raw.guarded", override_ref="dev-branch")
        elif operation == "export_table":
            local_delta.export_table(
                table_name="raw.guarded", directory=tmp_path, override_ref="dev-branch"
            )
        elif operation == "import_table":
            local_delta.import_table(export=export, override_ref="dev-branch")
        elif operation == "count_rows_older_than":
            local_delta.count_rows_older_than(
                table_name="raw.guarded", column="id", cutoff=cutoff, override_ref="dev-branch"
            )
        elif operation == "delete_rows_older_than":
            local_delta.delete_rows_older_than(
                table_name="raw.guarded", column="id", cutoff=cutoff, override_ref="dev-branch"
            )
        elif operation == "expire_history":
            local_delta.expire_history(
                table_name="raw.guarded", older_than_hours=24, override_ref="dev-branch"
            )

    assert local_delta.count_rows(table_name="raw.guarded") == 1
    assert (
        local_delta.list_snapshots(table_name="raw.guarded", limit=1)[0]["version"]
        == version_before
    )


def test_delta_schema_migrator_and_retention_cutoff_handling(
    local_delta: DeltaResource, tmp_path: Path
) -> None:
    schema = pa.schema(
        [
            pa.field("id", pa.int32(), nullable=False),
            pa.field("created_at", pa.timestamp("us", tz="UTC"), nullable=True),
        ]
    )
    local_delta.ensure_table(table_name="raw.evolve", schema=schema)
    pq_path = _write_parquet(
        tmp_path / "init.parquet",
        schema,
        {
            "id": [1, 2],
            "created_at": [
                datetime(2019, 6, 1, tzinfo=UTC),
                datetime(2026, 6, 1, tzinfo=UTC),
            ],
        },
    )
    local_delta.append_parquet(table_name="raw.evolve", data_path=pq_path)

    migrator = DeltaSchemaMigrator()
    desired = NormalizedSchema(
        fields=[
            FieldSpec(name="id", dtype="int64", nullable=False),
            FieldSpec(name="created_at", dtype="timestamptz", nullable=True),
            FieldSpec(name="extra", dtype="string", nullable=True),
        ]
    )
    plan = migrator.diff_schema(table_name="raw.evolve", desired=desired)
    change_types = {c.change_type for c in plan.changes}
    assert "add" in change_types
    assert plan.requires_approval is False

    # Naive retention cutoff is refused without modifying rows; timezone-aware cutoff deletes old row.
    naive_cutoff = datetime(2020, 1, 1, 0, 0, 0)  # noqa: DTZ001  # reason: intentionally naive datetime to test timezone-aware cutoff refusal
    with pytest.raises(ValueError, match="timezone-aware"):
        delta_retention.delete_rows_older_than(
            table_name="raw.evolve", column="created_at", cutoff=naive_cutoff
        )
    assert local_delta.count_rows(table_name="raw.evolve") == 2

    aware_cutoff = datetime(2020, 1, 1, 0, 0, 0, tzinfo=UTC)
    assert (
        delta_retention.count_rows_older_than(
            table_name="raw.evolve", column="created_at", cutoff=aware_cutoff
        )
        == 1
    )
    deleted = delta_retention.delete_rows_older_than(
        table_name="raw.evolve", column="created_at", cutoff=aware_cutoff
    )
    assert deleted["rows_deleted"] == 1
    assert local_delta.count_rows(table_name="raw.evolve") == 1

    # expire_history refuses negative retention window and returns noop when nothing expired.
    with pytest.raises(PhloConfigError, match="non-negative"):
        delta_retention.expire_history(table_name="raw.evolve", older_than_hours=-1, dry_run=True)
    dry = delta_retention.expire_history(
        table_name="raw.evolve", older_than_hours=168, dry_run=True
    )
    assert dry == {"status": "noop", "snapshots_expired": 0}
    assert local_delta.count_rows(table_name="raw.evolve") == 1


def _backdate_delta_commit(table_dir: Path, version: int, when: datetime) -> None:
    """Backdate a Delta commit log entry and any parquet files it added/removed."""
    epoch_s = when.timestamp()
    epoch_ms = int(epoch_s * 1000)
    log_file = table_dir / "_delta_log" / f"{version:020d}.json"
    updated_lines: list[str] = []
    for raw_line in log_file.read_text(encoding="utf-8").splitlines():
        entry = json.loads(raw_line)
        if "commitInfo" in entry:
            entry["commitInfo"]["timestamp"] = epoch_ms
        if "remove" in entry:
            entry["remove"]["deletionTimestamp"] = epoch_ms
            removed_path = table_dir / entry["remove"]["path"]
            if removed_path.exists():
                os.utime(removed_path, (epoch_s, epoch_s))
        if "add" in entry:
            entry["add"]["modificationTime"] = epoch_ms
            added_path = table_dir / entry["add"]["path"]
            if added_path.exists():
                os.utime(added_path, (epoch_s, epoch_s))
        updated_lines.append(json.dumps(entry))
    log_file.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
    os.utime(log_file, (epoch_s, epoch_s))


def test_delta_expire_history_expires_only_versions_older_than_window(
    local_delta: DeltaResource, tmp_path: Path
) -> None:
    schema = pa.schema([("id", pa.int64())])
    local_delta.ensure_table(table_name="raw.hist", schema=schema)
    for idx in (1, 2, 3, 4):
        pq_path = _write_parquet(tmp_path / f"v{idx}.parquet", schema, {"id": [idx]})
        local_delta.overwrite_parquet(table_name="raw.hist", data_path=pq_path)

    table_dir = Path(local_delta.table_uri("raw.hist"))
    old_time = datetime.now(UTC) - timedelta(hours=48)
    # Versions 0 (create), 1 (overwrite 1), and 2 (overwrite 2, removing v1's file) are 48h old;
    # version 3 (overwrite 3) and version 4 (current) are recent (within the 24h window).
    for v in (0, 1, 2):
        _backdate_delta_commit(table_dir, v, old_time)

    parquet_before = sorted(p.name for p in table_dir.glob("*.parquet"))
    assert len(parquet_before) == 4

    # Dry run reports only the 3 versions older than 24h (v0, v1, v2) and removes nothing.
    dry = delta_retention.expire_history(table_name="raw.hist", older_than_hours=24, dry_run=True)
    assert dry["status"] == "planned"
    assert dry["snapshots_expired"] == 3
    assert sorted(p.name for p in table_dir.glob("*.parquet")) == parquet_before

    # Real run removes only the old unreferenced parquet file while keeping recent + current files.
    real = delta_retention.expire_history(table_name="raw.hist", older_than_hours=24, dry_run=False)
    assert real["status"] == "succeeded"
    assert real["snapshots_expired"] == 3
    parquet_after = sorted(p.name for p in table_dir.glob("*.parquet"))
    assert len(parquet_after) == 3
    assert local_delta.count_rows(table_name="raw.hist") == 1
