"""Iceberg declares and implements the retention capability on a real (SQL) catalogue."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pyarrow as pa
import pytest
from phlo.capabilities import RetentionTableStore, TableRemovalStore
from phlo.exceptions import PhloConfigError
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import (
    DateType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
    TimestamptzType,
)

from phlo_iceberg.plugin import IcebergResourceProvider
from phlo_iceberg.resource import IcebergResource
from phlo_iceberg.retention import retention_predicate

CUTOFF = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    sql = SqlCatalog(
        "retention", uri=f"sqlite:///{tmp_path / 'c.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog", "retention"):
        monkeypatch.setattr(
            f"phlo_iceberg.{module}.get_catalog", lambda ref="main": sql, raising=False
        )
    sql.create_namespace("raw")
    monkeypatch.setattr(IcebergResource, "inventory_owned_prefix", _local_inventory)
    yield sql
    sql.engine.dispose()


def _local_inventory(self, *, location: str, retention_cutoff: datetime, page_size: int = 1000):
    """A complete inventory of a ``file://`` warehouse, standing in for the S3 listing."""
    from phlo.capabilities import InventoryObject, ObjectInventory

    root = Path(urlsplit(location).path)
    objects = tuple(
        InventoryObject(
            identity=path.as_uri(),
            size_bytes=path.stat().st_size,
            modified_at=datetime.fromtimestamp(path.stat().st_mtime, UTC),
            checksum_or_version=None,
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )
    return ObjectInventory(
        prefix=location,
        retention_cutoff=retention_cutoff,
        objects=objects,
        page_count=1,
        continuation_exhausted=True,
        complete=True,
        digest=str(len(objects)),
    )


def _table(catalog, column_type):
    schema = Schema(NestedField(1, "id", LongType()), NestedField(2, "ts", column_type))
    return catalog.create_table("raw.events", schema=schema)


def _append(table, arrow_type, stamps):
    table.append(
        pa.table(
            {"id": pa.array(range(len(stamps)), pa.int64()), "ts": pa.array(stamps, arrow_type)}
        )
    )


def _days_ago(days: int) -> datetime:
    return datetime(2026, 12, 3, 12, 0, tzinfo=UTC) - timedelta(days=days)


def test_the_plugin_declares_the_capability_and_the_store_implements_it() -> None:
    [spec] = IcebergResourceProvider().get_table_stores()
    assert spec.support.supports_row_delete is True
    assert spec.support.supports_snapshot_expiry is True
    assert isinstance(spec.provider, RetentionTableStore)


@pytest.mark.parametrize(
    ("field_type", "expected"),
    [
        (TimestamptzType(), "ts < '2026-11-03T12:00:00+00:00'"),
        (TimestampType(), "ts < '2026-11-03T12:00:00'"),
        (DateType(), "ts < '2026-11-03'"),
    ],
)
def test_the_cutoff_literal_is_formatted_for_the_column_type(field_type, expected) -> None:
    schema = Schema(NestedField(1, "ts", field_type))
    assert retention_predicate(schema, "ts", CUTOFF) == expected


def test_a_non_temporal_or_missing_column_is_refused() -> None:
    schema = Schema(NestedField(1, "name", StringType()))
    with pytest.raises(PhloConfigError, match="not a date or timestamp"):
        retention_predicate(schema, "name", CUTOFF)
    with pytest.raises(PhloConfigError, match="not in the table"):
        retention_predicate(schema, "missing", CUTOFF)


@pytest.mark.parametrize(
    ("field_type", "arrow_type", "stamps"),
    [
        (
            TimestamptzType(),
            pa.timestamp("us", tz="UTC"),
            [_days_ago(90), _days_ago(45), _days_ago(1)],
        ),
        (
            TimestampType(),
            pa.timestamp("us"),
            [d.replace(tzinfo=None) for d in (_days_ago(90), _days_ago(45), _days_ago(1))],
        ),
        (
            DateType(),
            pa.date32(),
            [date(2026, 9, 4), date(2026, 10, 19), date(2026, 12, 2)],
        ),
    ],
)
def test_rows_older_than_the_window_are_counted_then_deleted(
    catalog, field_type, arrow_type, stamps
) -> None:
    table = _table(catalog, field_type)
    _append(table, arrow_type, stamps)
    store = IcebergResource()

    count = store.count_rows_older_than(table_name="raw.events", column="ts", cutoff=CUTOFF)
    assert count == 2
    assert catalog.load_table("raw.events").scan().count() == 3

    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=CUTOFF) == {
        "rows_deleted": 2
    }
    remaining = catalog.load_table("raw.events").scan().to_arrow().to_pydict()
    assert remaining["id"] == [2]


def test_a_missing_table_is_a_lookup_error_so_it_is_skipped(catalog) -> None:
    with pytest.raises(LookupError, match="does not exist"):
        IcebergResource().count_rows_older_than(table_name="raw.absent", column="ts", cutoff=CUTOFF)


def test_history_expiry_plans_without_executing(catalog) -> None:
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=24 * 30, dry_run=True
    )
    assert result["status"] in {"noop", "planned"}
    assert result["snapshots_expired"] == 0


def test_history_expiry_below_the_safe_floor_is_planned_not_blocked(catalog) -> None:
    # A retention window is an explicit user choice: below the safe floor it is
    # warned about and planned, not refused.
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=24, dry_run=True
    )
    assert result["status"] in {"noop", "planned"}


def test_generic_expiry_below_the_safe_floor_is_planned_with_a_warning(catalog, caplog) -> None:
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    result = IcebergResource().expire_snapshots(
        table_name="raw.events", retention_hours=24, retain_last=1, dry_run=True
    )
    assert result["status"] in {"noop", "planned"}
    assert "iceberg_retention_below_safe_floor" in caplog.text


def test_generic_orphan_cleanup_below_the_safe_floor_is_not_refused(catalog) -> None:
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    result = IcebergResource().cleanup_orphan_files(
        table_name="raw.events", retention_hours=24, dry_run=True
    )
    assert (result.get("failure") or {}).get("code") != "retention_floor_violation"


def test_a_non_positive_window_is_still_refused(catalog) -> None:
    result = IcebergResource().expire_snapshots(
        table_name="raw.events", retention_hours=0, retain_last=1, dry_run=True
    )
    assert result["failure"]["code"] == "retention_floor_violation"


class _StubResource:
    """Records the plan and execute calls ``expire_history`` makes."""

    def __init__(self, *, candidates: int, plan_status: str = "planned", orphans: int = 0) -> None:
        self.candidates = candidates
        self.orphans = orphans
        self.plan_status = plan_status
        self.calls: list[dict] = []

    def expire_snapshots(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["dry_run"] and self.plan_status != "planned":
            return {"status": self.plan_status, "failure": {"message": "catalogue unreachable"}}
        if kwargs["dry_run"]:
            return {
                "status": "planned",
                "plan_token": "tok",
                "planned": {
                    "before_snapshot_id": 7,
                    "candidate_snapshots": list(range(self.candidates)),
                },
            }
        return {"status": "succeeded"}

    def cleanup_orphan_files(self, **kwargs):
        self.calls.append({"orphans": True, **kwargs})
        if kwargs["dry_run"]:
            return {
                "status": "planned" if self.orphans else "noop",
                "plan_token": "orphan-tok",
                "planned": {
                    "before_snapshot_id": 7,
                    "candidate_files": [{"path": str(i)} for i in range(self.orphans)],
                    "affected_bytes": self.orphans * 10,
                },
            }
        return {"status": "succeeded", "affected": {"deleted_files": self.orphans}}


def test_execution_is_bound_to_the_plan_it_just_read(catalog, monkeypatch) -> None:
    from phlo.capabilities import MaintenanceExecutorSpec, register_capability
    from phlo.capabilities.registry import get_capability_registry

    from phlo_iceberg import retention

    class Executor:
        def for_ref(self, ref):
            return ("executor-for", ref)

    registry = get_capability_registry()
    registry.clear("maintenance_executor")
    register_capability(
        "maintenance_executor", MaintenanceExecutorSpec(name="any", provider=Executor())
    )
    try:
        stub = _StubResource(candidates=3)
        result = retention.expire_history(
            stub, table_name="raw.events", older_than_hours=720, dry_run=False, ref="main"
        )
    finally:
        registry.clear("maintenance_executor")
    assert result == {
        "status": "succeeded",
        "snapshots_expired": 3,
        "files_removed": 0,
        "bytes_removed": 0,
        "detail": None,
    }
    plan_call, execute_call, orphan_plan = stub.calls
    assert orphan_plan["orphans"] is True and orphan_plan["dry_run"] is True
    assert plan_call["dry_run"] is True
    assert execute_call["dry_run"] is False
    assert execute_call["confirmation_token"] == "tok"
    assert execute_call["expected_snapshot_id"] == 7
    assert execute_call["executor"] == ("executor-for", "main")
    assert execute_call["retention_hours"] == 720


def test_a_dry_run_never_executes(catalog) -> None:
    from phlo_iceberg import retention

    stub = _StubResource(candidates=2)
    result = retention.expire_history(
        stub, table_name="raw.events", older_than_hours=720, dry_run=True, ref="main"
    )
    assert result == {
        "status": "planned",
        "snapshots_expired": 2,
        "files_removed": 0,
        # Their files count as in use while the snapshots are there.
        "bytes_removed": None,
        "detail": None,
    }
    assert all(call["dry_run"] for call in stub.calls)


def test_no_executor_capability_blocks_execution(catalog) -> None:
    from phlo.capabilities.registry import get_capability_registry

    from phlo_iceberg import retention

    get_capability_registry().clear("maintenance_executor")
    result = retention.expire_history(
        _StubResource(candidates=1),
        table_name="raw.events",
        older_than_hours=720,
        dry_run=False,
        ref="main",
    )
    assert result["status"] == "blocked"
    assert "maintenance_executor" in result["detail"]


def test_a_failed_expiry_plan_is_reported_as_failed_not_noop(catalog) -> None:
    from phlo_iceberg import retention

    resource = _StubResource(candidates=0, plan_status="failed")
    result = retention.expire_history(
        resource, table_name="raw.events", older_than_hours=720, dry_run=True, ref="main"
    )
    assert result == {
        "status": "failed",
        "snapshots_expired": 0,
        "files_removed": 0,
        "bytes_removed": 0,
        "detail": "catalogue unreachable",
    }
    assert all(call["dry_run"] for call in resource.calls)


def test_blocked_snapshot_expiry_still_removes_unreferenced_files(catalog) -> None:
    from phlo.capabilities.registry import get_capability_registry

    from phlo_iceberg import retention

    get_capability_registry().clear("maintenance_executor")
    stub = _StubResource(candidates=1, orphans=3)
    result = retention.expire_history(
        stub, table_name="raw.events", older_than_hours=720, dry_run=False, ref="main"
    )
    assert result["status"] == "blocked"
    assert result["files_removed"] == 3
    assert "maintenance_executor" in result["detail"]


def test_unreferenced_files_are_removed_with_their_own_confirmed_plan(catalog) -> None:
    from phlo_iceberg import retention

    stub = _StubResource(candidates=0, orphans=4)
    result = retention.expire_history(
        stub, table_name="raw.events", older_than_hours=720, dry_run=False, ref="main"
    )
    assert result == {
        "status": "succeeded",
        "snapshots_expired": 0,
        "files_removed": 4,
        "bytes_removed": 40,
        "detail": None,
    }
    orphan_execute = stub.calls[-1]
    assert orphan_execute["orphans"] is True
    assert orphan_execute["dry_run"] is False
    assert orphan_execute["confirmation_token"] == "orphan-tok"
    assert orphan_execute["expected_snapshot_id"] == 7


def test_history_expiry_removes_files_no_snapshot_reaches_on_a_real_catalog(
    catalog, monkeypatch
) -> None:
    # An overwrite leaves the first data file unreferenced once its snapshot is
    # gone; files are only removed when older than the window.
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    first = {
        e.data_file.file_path
        for e in table.current_snapshot().manifests(table.io)[0].fetch_manifest_entry(table.io)
    }
    table.overwrite(
        pa.table(
            {
                "id": pa.array([5], pa.int64()),
                "ts": pa.array([_days_ago(0)], pa.timestamp("us", tz="UTC")),
            }
        )
    )
    table = catalog.load_table("raw.events")
    table.maintenance.expire_snapshots().by_ids(
        [
            s.snapshot_id
            for s in table.snapshots()
            if s.snapshot_id != table.current_snapshot().snapshot_id
        ]
    ).commit()
    old = datetime.now(UTC) - timedelta(days=60)
    for path in Path(urlsplit(table.location()).path).rglob("*"):
        if path.is_file():
            os.utime(path, (old.timestamp(), old.timestamp()))

    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=24 * 30, dry_run=False
    )

    assert result["status"] == "succeeded"
    assert result["files_removed"] >= 1
    for path in first:
        assert not Path(urlsplit(path).path).exists()
    reloaded = catalog.load_table("raw.events")
    assert reloaded.scan().to_arrow().column("id").to_pylist() == [5]


def test_a_table_can_be_removed_from_one_ref(catalog) -> None:
    store = IcebergResource(ref="main")
    assert isinstance(store, TableRemovalStore)
    catalog.create_table("raw.events", Schema(NestedField(1, "id", LongType())))
    assert store.drop_table(table_name="raw.events") is True
    assert not catalog.table_exists("raw.events")
    assert store.drop_table(table_name="raw.events") is False


def _old_file(table, name: str) -> Path:
    path = Path(urlsplit(table.location()).path) / "data" / name
    path.write_bytes(b"left behind")
    long_ago = (datetime.now(UTC) - timedelta(days=60)).timestamp()
    os.utime(path, (long_ago, long_ago))
    return path


def test_a_table_that_is_written_all_the_time_is_still_cleaned(catalog, monkeypatch) -> None:
    """A load that lands between the plan and the deletion keeps its own files."""
    table = _table(catalog, TimestamptzType())
    stamps = pa.timestamp("us", tz="UTC")
    _append(table, stamps, [_days_ago(1)])
    orphan = _old_file(table, "orphan.parquet")
    list_files = IcebergResource.inventory_owned_prefix

    def list_while_a_load_lands(self, **kwargs):
        _append(catalog.load_table("raw.events"), stamps, [_days_ago(1)])
        return list_files(self, **kwargs)

    monkeypatch.setattr(IcebergResource, "inventory_owned_prefix", list_while_a_load_lands)
    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=720, dry_run=False
    )

    assert (result["status"], result["files_removed"]) == ("succeeded", 1), result
    assert not orphan.exists()
    assert catalog.load_table("raw.events").scan().count() == 3


def test_a_table_with_more_old_files_than_one_batch_is_cleaned(catalog, monkeypatch) -> None:
    monkeypatch.setattr("phlo_iceberg.resource._DELETE_BATCH", 4)
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    orphans = [_old_file(table, f"orphan-{index}.parquet") for index in range(11)]

    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=720, dry_run=False
    )

    assert (result["status"], result["files_removed"]) == ("succeeded", 11), result
    assert not [path for path in orphans if path.exists()]


def test_no_number_of_files_or_bytes_stops_retention(catalog) -> None:
    """Fixed limits meant that the largest tables kept what they had to lose."""

    class Huge(_StubResource):
        def cleanup_orphan_files(self, **kwargs):
            result = super().cleanup_orphan_files(**kwargs)
            if kwargs["dry_run"]:
                result["planned"].update(affected_objects=200_000, affected_bytes=1 << 42)
                return result
            assert kwargs["max_affected_objects"] >= 200_000
            assert kwargs["max_affected_bytes"] >= 1 << 42
            return result

    from phlo_iceberg import retention

    result = retention.expire_history(
        Huge(candidates=0, orphans=3),
        table_name="raw.events",
        older_than_hours=720,
        dry_run=False,
        ref="main",
    )
    assert result["files_removed"] == 3


def test_files_of_a_table_that_never_got_a_snapshot_are_cleaned(catalog) -> None:
    table = _table(catalog, TimestamptzType())
    (Path(urlsplit(table.location()).path) / "data").mkdir()
    orphan = _old_file(table, "orphan.parquet")

    result = IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=720, dry_run=False
    )

    assert result["status"] == "succeeded", result
    assert not orphan.exists()


def _aged(path: Path, hours: float) -> Path:
    then = (datetime.now(UTC) - timedelta(hours=hours)).timestamp()
    os.utime(path, (then, then))
    return path


def _age_all(table, hours: float) -> None:
    for path in Path(urlsplit(table.location()).path).rglob("*"):
        if path.is_file():
            _aged(path, hours)


def _clean(hours: int) -> dict:
    return IcebergResource().expire_history(
        table_name="raw.events", older_than_hours=hours, dry_run=False
    )


def test_a_short_window_keeps_the_files_of_a_load_that_still_runs(catalog) -> None:
    """Three hours into the load, an hourly window used to take what it had written."""
    table = _table(catalog, TimestamptzType())
    stamps = pa.timestamp("us", tz="UTC")
    _append(table, stamps, [_days_ago(1)])
    with table.transaction() as load:
        _append(load, stamps, [_days_ago(1)])
        _age_all(table, 3)
        result = _clean(1)
    assert result["status"] in {"noop", "succeeded"}, result
    assert catalog.load_table("raw.events").scan().count() == 2


def test_a_file_no_version_had_goes_after_the_safe_floor(catalog) -> None:
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    young = _aged(_old_file(table, "young.parquet"), 6 * 24)
    old = _aged(_old_file(table, "old.parquet"), 8 * 24)

    plan = IcebergResource().cleanup_orphan_files(table_name="raw.events", retention_hours=1)
    assert plan["planned"]["uncommitted_files_kept"] == 1
    assert _clean(1)["files_removed"] == 1
    assert young.exists() and not old.exists()


def test_a_short_window_still_removes_what_an_earlier_version_had(catalog, monkeypatch) -> None:
    """The catalogue keeps the versions, and deleted rows are gone once the window is over."""
    from phlo_iceberg import live_files

    table = _table(catalog, TimestamptzType())
    stamps = pa.timestamp("us", tz="UTC")
    _append(table, stamps, [_days_ago(1)])
    before = table.metadata_location
    [file] = table.inspect.files()["file_path"].to_pylist()
    table.overwrite(table.scan().to_arrow().slice(0, 0))
    now = table.metadata_location
    _age_all(table, 3)
    newest = table.metadata.model_copy(
        update={"snapshots": [table.current_snapshot()], "metadata_log": []}
    )

    class Versions:
        def live_metadata_locations(self, *, table_location, since):
            recent = since > datetime.now(UTC) - timedelta(hours=3)
            return [now] if recent else [before, now]

    monkeypatch.setattr(live_files, "_catalog_live_providers", lambda: ([("v", Versions())], []))
    read = live_files._read_metadata
    monkeypatch.setattr(
        live_files, "_read_metadata", lambda io, at: newest if at == now else read(io, at)
    )
    load_table = catalog.load_table

    def load_newest(name):
        loaded = load_table(name)
        loaded.metadata = newest
        return loaded

    monkeypatch.setattr(catalog, "load_table", load_newest)
    result = IcebergResource().cleanup_orphan_files(table_name="raw.events", retention_hours=1)
    assert Path(urlsplit(file).path).as_uri() in {
        candidate["path"] for candidate in result["planned"]["candidate_files"]
    }


def test_a_cleanup_waits_until_an_old_version_is_back(catalog, tmp_path, monkeypatch) -> None:
    from phlo_iceberg.file_lock import table_files_lock

    (tmp_path / ".phlo").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr("phlo_iceberg.resource._CLEANUP_WAIT_SECONDS", 0.1)
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    old = _old_file(table, "old.parquet")

    with table_files_lock(table.location()):
        busy = _clean(720)
        refused = IcebergResource().cleanup_orphan_files(table_name="raw.events", dry_run=False)
    assert refused["failure"]["code"] == "table_files_busy"
    assert refused["failure"]["retryable"] is refused["retry_safe"] is True
    assert (busy["status"], old.exists()) == ("failed", True)
    assert "being brought back" in busy["detail"]
    assert _clean(720)["status"] == "succeeded"
    assert not old.exists()


def test_nobody_goes_back_to_an_old_version_while_files_are_deleted(
    catalog, tmp_path, monkeypatch
) -> None:
    from phlo_iceberg import old_versions
    from phlo_iceberg.file_lock import TableFilesBusy, table_files_lock

    (tmp_path / ".phlo").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    table = _table(catalog, TimestamptzType())
    _append(table, pa.timestamp("us", tz="UTC"), [_days_ago(1)])
    _old_file(table, "old.parquet")
    refused = []

    def delete(io, path):
        with (
            pytest.raises(TableFilesBusy),
            old_versions.whole_version(table.io, table.metadata_location),
        ):
            raise AssertionError("went back while files were deleted")
        refused.append(path)

    monkeypatch.setattr(
        old_versions, "table_files_lock", lambda at: table_files_lock(at, seconds=0)
    )
    monkeypatch.setattr(type(table.io), "delete", delete)
    assert _clean(720)["status"] == "succeeded"
    assert len(refused) == 1
