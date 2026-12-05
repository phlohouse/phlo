"""Iceberg declares and implements the retention capability on a real (SQL) catalog."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pytest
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

from phlo.capabilities import RetentionTableStore
from phlo.exceptions import PhloConfigError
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
    yield sql
    sql.engine.dispose()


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

    def __init__(self, *, candidates: int, plan_status: str = "planned") -> None:
        self.candidates = candidates
        self.plan_status = plan_status
        self.calls: list[dict] = []

    def expire_snapshots(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["dry_run"] and self.plan_status != "planned":
            return {"status": self.plan_status, "failure": {"message": "catalog unreachable"}}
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
    assert result == {"status": "succeeded", "snapshots_expired": 3, "detail": None}
    plan_call, execute_call = stub.calls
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
    assert result == {"status": "planned", "snapshots_expired": 2}
    assert len(stub.calls) == 1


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
        "detail": "catalog unreachable",
    }
    assert len(resource.calls) == 1
