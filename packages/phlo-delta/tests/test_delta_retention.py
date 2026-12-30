"""Retention on Delta tables: count, delete and vacuum by age on a real local table."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from phlo.exceptions import PhloConfigError

from phlo_delta import retention
from phlo_delta.resource import DeltaResource

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=40)
CUTOFF = NOW - timedelta(days=30)


@pytest.fixture
def warehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        retention, "_resolve_table_uri", lambda name: str(tmp_path / name.replace(".", "/"))
    )
    monkeypatch.setattr(
        retention, "get_settings", lambda: SimpleNamespace(get_storage_options=dict)
    )
    table = pa.table(
        {
            "id": [1, 2],
            "ts": pa.array([OLD, NOW], pa.timestamp("us", tz="UTC")),
            "naive": pa.array(
                [OLD.replace(tzinfo=None), NOW.replace(tzinfo=None)], pa.timestamp("us")
            ),
            "day": pa.array([OLD.date(), NOW.date()], pa.date32()),
            "iso": [OLD.date().isoformat(), NOW.date().isoformat()],
            "amount": [1.0, 2.0],
        }
    )
    write_deltalake(str(tmp_path / "raw" / "events"), table)
    return tmp_path


@pytest.mark.parametrize("column", ["ts", "naive", "day", "iso"])
def test_counts_rows_by_the_columns_own_type(warehouse: Path, column: str) -> None:
    store = DeltaResource()
    assert store.count_rows_older_than(table_name="raw.events", column=column, cutoff=CUTOFF) == 1


def test_deletes_old_rows_and_vacuums_them_away(warehouse: Path) -> None:
    store = DeltaResource()
    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=CUTOFF) == {
        "rows_deleted": 1
    }
    path = str(warehouse / "raw" / "events")
    assert DeltaTable(path).to_pyarrow_table(engine="datafusion").column("id").to_pylist() == [2]
    # The old row is still readable by time travel until history is expired.
    assert DeltaTable(path, version=0).to_pyarrow_table(engine="datafusion").num_rows == 2

    planned = store.expire_history(table_name="raw.events", older_than_hours=0, dry_run=True)
    assert planned["status"] == "planned"
    assert "would be removed" in planned["detail"]
    done = store.expire_history(table_name="raw.events", older_than_hours=0, dry_run=False)
    assert done["status"] == "succeeded"
    with pytest.raises(Exception):  # noqa: B017  # reason: delta-rs raises its own I/O error type
        DeltaTable(path, version=0).to_pyarrow_table(engine="datafusion")
    # Running again is harmless; the surviving row is untouched.
    store.expire_history(table_name="raw.events", older_than_hours=0, dry_run=False)
    assert DeltaTable(path).to_pyarrow_table(engine="datafusion").column("id").to_pylist() == [2]


def test_no_history_to_expire_is_a_noop(warehouse: Path) -> None:
    assert DeltaResource().expire_history(
        table_name="raw.events", older_than_hours=0, dry_run=True
    ) == {"status": "noop", "snapshots_expired": 0}


def test_nothing_to_delete_leaves_the_table_alone(warehouse: Path) -> None:
    store = DeltaResource()
    early = NOW - timedelta(days=400)
    assert store.count_rows_older_than(table_name="raw.events", column="ts", cutoff=early) == 0
    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=early) == {
        "rows_deleted": 0
    }


def test_missing_table_is_a_lookup_error(warehouse: Path) -> None:
    with pytest.raises(LookupError):
        DeltaResource().count_rows_older_than(table_name="raw.missing", column="ts", cutoff=CUTOFF)


def test_rejects_a_non_date_column_and_unknown_column(warehouse: Path) -> None:
    store = DeltaResource()
    with pytest.raises(PhloConfigError, match="not a date or timestamp"):
        store.count_rows_older_than(table_name="raw.events", column="amount", cutoff=CUTOFF)
    with pytest.raises(PhloConfigError, match="not in the table"):
        store.count_rows_older_than(table_name="raw.events", column="nope", cutoff=CUTOFF)


def test_rejects_branch_refs(warehouse: Path) -> None:
    with pytest.raises(PhloConfigError, match="does not support refs"):
        DeltaResource().count_rows_older_than(
            table_name="raw.events", column="ts", cutoff=CUTOFF, override_ref="dev"
        )


def test_rejects_negative_retention_hours(warehouse: Path) -> None:
    with pytest.raises(PhloConfigError, match="non-negative"):
        DeltaResource().expire_history(table_name="raw.events", older_than_hours=-1, dry_run=True)


def test_text_that_is_not_an_iso_date_deletes_nothing(warehouse: Path) -> None:
    path = str(warehouse / "raw" / "bookings")
    write_deltalake(path, pa.table({"day": ["2020-01-01", None, "2026-12-01T10:00:00"]}))
    store = DeltaResource()
    assert store.count_rows_older_than(table_name="raw.bookings", column="day", cutoff=CUTOFF) == 1
    write_deltalake(path, pa.table({"day": ["25/12/2026"]}), mode="append")
    for run in (store.count_rows_older_than, store.delete_rows_older_than):
        with pytest.raises(PhloConfigError, match=r"raw\.bookings\.day has 1 value\(s\)"):
            run(table_name="raw.bookings", column="day", cutoff=CUTOFF)
    assert DeltaTable(path).count() == 4
