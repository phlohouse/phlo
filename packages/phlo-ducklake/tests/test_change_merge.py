"""Change-detecting merge: unchanged rows are skipped, missing keys soft-deleted."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
from phlo.capabilities import ChangeMergeTableStore
from phlo.capabilities.change_merge import ChangeMergePolicy, require_change_merge_support

from phlo_ducklake import resource as resource_module

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from phlo_ducklake.resource import DuckLakeResource

SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("citations", pa.int64()),
        pa.field("_phlo_run_id", pa.string()),
    ]
)
POLICY = ChangeMergePolicy(
    change_detection=True, hash_exclude=("citations",), soft_delete=True, current_view=True
)


def _batch(tmp_path: Path, stem: str, rows: list[tuple[int, str, int]], run: str = "r") -> Path:
    path = tmp_path / f"{stem}.parquet"
    pq.write_table(
        pa.table(
            {
                "id": [r[0] for r in rows],
                "name": [r[1] for r in rows],
                "citations": [r[2] for r in rows],
                "_phlo_run_id": [run] * len(rows),
            }
        ),
        path,
    )
    return path


def _merge(store: DuckLakeResource, path: Path, policy: ChangeMergePolicy = POLICY) -> dict:
    return store.change_merge_parquet(
        table_name="raw.papers", data_path=path, unique_key="id", policy=policy
    )


def _rows(store: DuckLakeResource, sql: str) -> list[tuple]:
    with store.connect(read_only=True) as conn:
        return conn.execute(sql).fetchall()


def _snapshots(store: DuckLakeResource) -> int:
    return _rows(store, "SELECT count(*) FROM lake.snapshots()")[0][0]


def test_the_store_declares_the_policy(store: DuckLakeResource) -> None:
    assert isinstance(store, ChangeMergeTableStore)
    require_change_merge_support(store, POLICY)


def test_full_refetches_only_write_what_changed(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.papers", schema=SCHEMA)
    first = [(1, "a", 0), (2, "b", 0), (3, "c", 0)]
    assert _merge(store, _batch(tmp_path, "1", first, "r1")) == {
        "rows_inserted": 3,
        "rows_updated": 0,
        "rows_unchanged": 0,
        "rows_deleted": 0,
    }
    # The same rows again, with a noisy excluded column changed: nothing to commit.
    before = _snapshots(store)
    same = [(1, "a", 5), (2, "b", 9), (3, "c", 1)]
    assert _merge(store, _batch(tmp_path, "2", same, "r2"))["rows_unchanged"] == 3
    assert _snapshots(store) == before
    assert _rows(store, "SELECT DISTINCT _phlo_run_id FROM lake.raw.papers") == [("r1",)]

    # 2 changed, 3 vanished, 4 is new: one snapshot.
    third = [(1, "a", 0), (2, "B", 0), (4, "d", 0)]
    assert _merge(store, _batch(tmp_path, "3", third, "r3")) == {
        "rows_inserted": 1,
        "rows_updated": 1,
        "rows_unchanged": 1,
        "rows_deleted": 1,
    }
    assert _snapshots(store) == before + 1
    assert _rows(
        store, "SELECT id, name, _phlo_deleted_at IS NOT NULL FROM lake.raw.papers ORDER BY id"
    ) == [(1, "a", False), (2, "B", False), (3, "c", True), (4, "d", False)]
    # The current view hides deleted rows and the store's columns.
    assert _rows(store, "SELECT * FROM lake.raw_current.papers ORDER BY id") == [
        (1, "a", 0, "r1"),
        (2, "B", 0, "r3"),
        (4, "d", 0, "r3"),
    ]
    # A deleted key that comes back is live again.
    back = [(1, "a", 0), (2, "B", 0), (3, "c", 0), (4, "d", 0)]
    result = _merge(store, _batch(tmp_path, "4", back, "r4"))
    assert (result["rows_updated"], result["rows_deleted"]) == (1, 0)
    assert _rows(store, "SELECT count(*) FROM lake.raw_current.papers") == [(4,)]
    latest = _rows(store, "SELECT max(snapshot_id) FROM lake.snapshots()")[0][0]
    changes = _rows(
        store,
        f"SELECT change_type, count(*) FROM ducklake_table_changes('lake', 'raw', 'papers', "
        f"{latest}, {latest}) GROUP BY 1 ORDER BY 1",
    )
    # DuckLake's own change feed agrees: one row rewritten, nothing else.
    assert changes == [("update_postimage", 1), ("update_preimage", 1)]


def test_a_fresh_lake_can_be_read_before_the_first_write(store: DuckLakeResource) -> None:
    assert store.settings.local_catalog_missing()
    assert store.observe_table_schema(table_name="raw.papers") is None
    assert not store.settings.local_catalog_missing()


def test_drop_extra_hashes_only_the_columns_it_keeps(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.papers", schema=SCHEMA, schema_policy="drop_extra")
    path = tmp_path / "extra.parquet"
    pq.write_table(
        pa.table(
            {
                "id": [1, 2],
                "name": ["a", "b"],
                "citations": [0, 0],
                "_phlo_run_id": ["r", "r"],
                "source_only": ["x", "y"],
            }
        ),
        path,
    )
    policy = ChangeMergePolicy(change_detection=True, soft_delete=True)
    merge = store.change_merge_parquet(
        table_name="raw.papers",
        data_path=path,
        unique_key="id",
        policy=policy,
        schema_policy="drop_extra",
    )
    assert merge["rows_inserted"] == 2
    again = store.change_merge_parquet(
        table_name="raw.papers",
        data_path=path,
        unique_key="id",
        policy=policy,
        schema_policy="drop_extra",
    )
    assert again["rows_unchanged"] == 2
    assert ("source_only",) not in _rows(
        store, "SELECT column_name FROM information_schema.columns WHERE table_name = 'papers'"
    )


def test_an_empty_batch_deletes_nothing(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.papers", schema=SCHEMA)
    _merge(store, _batch(tmp_path, "one", [(1, "a", 0), (2, "b", 0)]))
    before = _snapshots(store)
    empty = tmp_path / "empty.parquet"
    pq.write_table(SCHEMA.empty_table(), empty)

    merge = _merge(store, empty)

    assert merge["rows_deleted"] == 0
    assert _snapshots(store) == before
    assert _rows(store, "SELECT count(*) FROM lake.raw_current.papers")[0][0] == 2


SCOPED = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("tenant", pa.string()),
        pa.field("parent", pa.int64()),
    ]
)


def _scoped_merge(store: DuckLakeResource, tmp_path: Path, stem: str, rows: list[tuple]) -> dict:
    path = tmp_path / f"{stem}.parquet"
    pq.write_table(
        pa.table(
            {
                "id": [r[0] for r in rows],
                "tenant": [r[1] for r in rows],
                "parent": [r[2] for r in rows],
            },
            schema=SCOPED,
        ),
        path,
    )
    return store.change_merge_parquet(
        table_name="raw.items",
        data_path=path,
        unique_key="id",
        policy=ChangeMergePolicy(
            change_detection=True, soft_delete=True, delete_scope=("tenant", "parent")
        ),
    )


def test_a_composite_scope_deletes_only_within_the_scopes_in_the_batch(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.items", schema=SCOPED)
    _scoped_merge(store, tmp_path, "all", [(1, "A", 1), (2, "A", 2), (3, "B", 2), (4, "B", 1)])

    # The batch refetches scopes (A, 1) and (B, 2), each now without a row.
    merge = _scoped_merge(store, tmp_path, "some", [(5, "A", 1), (6, "B", 2)])

    assert merge["rows_deleted"] == 2
    deleted = _rows(
        store, "SELECT id FROM lake.raw.items WHERE _phlo_deleted_at IS NOT NULL ORDER BY id"
    )
    # (A, 2) and (B, 1) were not refetched, so ids 2 and 4 stay live.
    assert deleted == [(1,), (3,)]


def test_a_null_scope_value_is_a_scope_like_any_other(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.items", schema=SCOPED)
    _scoped_merge(store, tmp_path, "all", [(1, None, 1), (2, None, 1), (3, "A", 1)])

    merge = _scoped_merge(store, tmp_path, "some", [(1, None, 1)])

    assert merge["rows_deleted"] == 1
    deleted = _rows(store, "SELECT id FROM lake.raw.items WHERE _phlo_deleted_at IS NOT NULL")
    assert deleted == [(2,)]


def test_an_additive_column_is_kept_when_no_row_changed(
    store: DuckLakeResource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.ensure_table(table_name="raw.papers", schema=SCHEMA)
    _merge(store, _batch(tmp_path, "one", [(1, "a", 0)]))
    path = tmp_path / "wider.parquet"
    pq.write_table(
        pa.table(
            {"id": [1], "name": ["a"], "citations": [0], "_phlo_run_id": ["r"], "notes": ["x"]}
        ),
        path,
    )
    policy = ChangeMergePolicy(change_detection=True, hash_exclude=("citations", "notes"))
    recorded: list[dict] = []
    monkeypatch.setattr(resource_module.telemetry, "enabled", lambda: True)
    monkeypatch.setattr(
        resource_module.telemetry,
        "emit",
        lambda name, **event: recorded.append({"name": name, **event["attributes"]}),
    )

    merge = store.change_merge_parquet(
        table_name="raw.papers",
        data_path=path,
        unique_key="id",
        policy=policy,
        schema_policy="additive",
    )

    assert merge["rows_unchanged"] == 1
    columns = _rows(
        store, "SELECT column_name FROM information_schema.columns WHERE table_name = 'papers'"
    )
    assert ("notes",) in columns
    # It is a commit of its own, so the run records it, with no rows. Threads of other tests
    # can emit events meanwhile.
    commits = [event for event in recorded if event["name"] == "table.commit"]
    assert [(e["operation"], e["rows_added"], e["rows_removed"]) for e in commits] == [
        ("merge", 0, 0)
    ]
