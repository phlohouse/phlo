"""Build history: dbt's half-built snapshots squashed, phlo writes labelled with their partition."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
from phlo.capabilities import BuildSnapshotStore
from phlo.capabilities.write_scope import table_write_scope

if TYPE_CHECKING:
    from pathlib import Path

    from phlo_ducklake.resource import DuckLakeResource

NOW = datetime(2026, 12, 1, tzinfo=UTC)
SCHEMA = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("name", pa.string())])


def _load(store: DuckLakeResource, tmp_path: Path, ids: list[int], stem: str) -> None:
    path = tmp_path / f"{stem}.parquet"
    pq.write_table(pa.table({"id": ids, "name": [str(i) for i in ids]}), path)
    store.merge_parquet(table_name="raw.events", data_path=path, unique_key="id")


def _snapshot_ids(store: DuckLakeResource) -> list[int]:
    with store.connect(read_only=True) as conn:
        return [
            row[0] for row in conn.execute("SELECT snapshot_id FROM lake.snapshots()").fetchall()
        ]


def test_a_build_keeps_only_its_first_and_last_states(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    assert isinstance(store, BuildSnapshotStore)
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    _load(store, tmp_path, [1, 2], "a")
    marker = store.build_snapshot_marker()

    with store.connect() as conn:
        # What dbt-duckdb does for two table models and a view, one commit per statement.
        conn.execute("CREATE SCHEMA lake.silver")
        conn.execute("CREATE TABLE lake.silver.m__dbt_tmp AS SELECT * FROM lake.raw.events")
        conn.execute("ALTER TABLE lake.silver.m__dbt_tmp RENAME TO m")
        conn.execute("CREATE VIEW lake.silver.v AS SELECT id FROM lake.silver.m")
    # Another run loads bronze while the build is going: its snapshot stays.
    with table_write_scope(asset_key="dlt_events", partition_key="2026-11-30", run_id="r2"):
        _load(store, tmp_path, [3], "b")
    with store.connect() as conn:
        conn.execute("CREATE TABLE lake.silver.m2 AS SELECT count(*) AS n FROM lake.silver.m")
        conn.execute("INSERT INTO lake.silver.m2 VALUES (7)")
    before = _snapshot_ids(store)
    latest = before[-1]

    result = store.squash_build_snapshots(marker, schemas=["silver"])

    after = _snapshot_ids(store)
    assert result["snapshots_expired"] == 5
    assert result["snapshots_kept"] == 2
    assert marker["snapshot"] in after and latest in after
    assert len(after) == len(before) - 5
    with store.connect(read_only=True) as conn:
        assert conn.execute("SELECT count(*) FROM lake.silver.m").fetchall() == [(2,)]
        assert conn.execute("SELECT count(*) FROM lake.raw.events").fetchall() == [(3,)]
        assert conn.execute("SELECT * FROM lake.silver.m2 ORDER BY n").fetchall() == [(2,), (7,)]
        # The bronze load during the build is still a point to travel back to.
        labelled = conn.execute(
            "SELECT commit_extra_info FROM lake.snapshots() WHERE author = 'phlo'"
        ).fetchall()
    assert any(json.loads(row[0]).get("run_id") == "r2" for row in labelled)


def _build_commits(store: DuckLakeResource, *statements: str) -> None:
    with store.connect() as conn:
        for statement in statements:
            conn.execute(statement)


def test_the_builds_final_state_stays_when_a_writer_lands_after_it(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    _load(store, tmp_path, [1, 2], "a")
    marker = store.build_snapshot_marker()
    _build_commits(
        store,
        "CREATE SCHEMA lake.silver",
        "CREATE TABLE lake.silver.m AS SELECT * FROM lake.raw.events",
        "INSERT INTO lake.silver.m VALUES (9, '9')",
    )
    final = _snapshot_ids(store)[-1]
    with table_write_scope(asset_key="dlt_events", partition_key="2026-12-01", run_id="r3"):
        _load(store, tmp_path, [3], "b")

    result = store.squash_build_snapshots(marker, schemas=["silver"])

    assert result["snapshots_expired"] == 2
    assert final in _snapshot_ids(store)
    with store.connect(read_only=True) as conn:
        assert conn.execute(
            f"SELECT count(*) FROM lake.silver.m AT (VERSION => {final})"
        ).fetchall() == [(3,)]


def test_overlapping_builds_keep_every_snapshot(store: DuckLakeResource) -> None:
    first = store.build_snapshot_marker()
    _build_commits(store, "CREATE SCHEMA lake.silver", "CREATE TABLE lake.silver.a AS SELECT 1 x")
    second = store.build_snapshot_marker()
    _build_commits(
        store, "CREATE TABLE lake.silver.b AS SELECT 1 x", "INSERT INTO lake.silver.b VALUES (2)"
    )
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (2)")
    before = _snapshot_ids(store)

    # The second build failed; the first must not expire its snapshots.
    assert store.squash_build_snapshots(second, schemas=["silver"], succeeded=False) == {
        "snapshots_expired": 0,
        "snapshots_kept": 0,
        "files_removed": 0,
        "skipped": "build failed",
    }
    result = store.squash_build_snapshots(first, schemas=["silver"])

    assert result["snapshots_expired"] == 0
    assert result["skipped"] == "another build ran at the same time"
    assert _snapshot_ids(store) == before
    # A later build that ran alone squashes again.
    third = store.build_snapshot_marker()
    _build_commits(
        store, "INSERT INTO lake.silver.a VALUES (3)", "INSERT INTO lake.silver.a VALUES (4)"
    )
    assert store.squash_build_snapshots(third, schemas=["silver"])["snapshots_expired"] == 1


def test_every_phlo_write_is_labelled(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    _load(store, tmp_path, [1, 2], "a")
    store.delete_rows(table_name="raw.events", predicate="id = 1")
    store.rollback_to_snapshot(table_name="raw.events", snapshot_id=_snapshot_ids(store)[-2])
    exported = store.export_table(table_name="raw.events", directory=tmp_path / "export")
    store.import_table(export=exported, replace=True)
    with store.connect() as conn:
        conn.execute("UPDATE lake.raw.events SET name = '1999-12-01'")
    store.delete_rows_older_than(
        table_name="raw.events", column="name", cutoff=datetime(2000, 1, 1, tzinfo=UTC)
    )
    with store.connect(read_only=True) as conn:
        rows = conn.execute(
            "SELECT author, commit_extra_info FROM lake.snapshots() WHERE author = 'phlo' "
            "ORDER BY snapshot_id"
        ).fetchall()
    assert [(author, json.loads(info)["operation"]) for author, info in rows] == [
        ("phlo", "create"),
        ("phlo", "merge"),
        ("phlo", "delete"),
        ("phlo", "rollback"),
        ("phlo", "import"),
        ("phlo", "retention"),
    ]


def test_nothing_to_squash_when_the_build_committed_once(store: DuckLakeResource) -> None:
    marker = store.build_snapshot_marker()
    with store.connect() as conn:
        conn.execute("CREATE TABLE lake.main.only AS SELECT 1 AS a")
    assert store.squash_build_snapshots(marker, schemas=["main"])["snapshots_expired"] == 0


def test_writes_are_labelled_with_their_logical_partition(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    # A backfill a month later: every commit's wall-clock time is today.
    for ids, partition in (([1], "2026-11-01"), ([2], "2026-11-02"), ([3], "2026-11-03")):
        with table_write_scope(asset_key="dlt_events", partition_key=partition, run_id="r1"):
            _load(store, tmp_path, ids, partition)

    snapshots = store.list_snapshots(table_name="raw.events")
    assert [s.get("partition_key") for s in snapshots[:3]] == [
        "2026-11-03",
        "2026-11-02",
        "2026-11-01",
    ]
    assert snapshots[0]["asset_key"] == "dlt_events"
    assert snapshots[0]["run_id"] == "r1"
    with store.connect(read_only=True) as conn:
        conn.execute("SET VARIABLE s = lake.main.snapshot_for_date('2026-11-02', 'raw.events')")
        as_of = conn.execute(
            "SELECT id FROM lake.raw.events AT (VERSION => getvariable('s')) ORDER BY id"
        ).fetchall()
        before_any = conn.execute(
            "SELECT lake.main.snapshot_for_date(DATE '2026-10-31')"
        ).fetchall()
        message = conn.execute(
            "SELECT commit_message FROM lake.snapshots() ORDER BY snapshot_id DESC LIMIT 1"
        ).fetchall()
    assert as_of == [(1,), (2,)]
    assert before_any == [(None,)]
    assert message == [("dlt_events merge raw.events 2026-11-03",)]


def test_writes_outside_an_asset_run_name_their_table(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    _load(store, tmp_path, [1], "a")
    with store.connect(read_only=True) as conn:
        info = conn.execute(
            "SELECT commit_extra_info FROM lake.snapshots() ORDER BY snapshot_id DESC LIMIT 1"
        ).fetchall()[0][0]
    assert json.loads(info) == {"operation": "merge", "table": "raw.events"}


def test_a_long_build_that_finished_recently_still_counts(store: DuckLakeResource) -> None:
    import time

    first = store.build_snapshot_marker()
    _build_commits(store, "CREATE SCHEMA lake.silver", "CREATE TABLE lake.silver.a AS SELECT 1 x")
    second = store.build_snapshot_marker()
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (2)")
    store.squash_build_snapshots(first, schemas=["silver"])
    with store.connect() as conn:
        # The first build started 30 hours ago and finished just now.
        conn.execute(
            f"UPDATE {store.settings.metadata_database()}.phlo_build_runs "
            "SET started_at = ? WHERE build_id = ?",
            [time.time() - 30 * 3600, first["build_id"]],
        )
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (3)")
    result = store.squash_build_snapshots(second, schemas=["silver"])
    assert result.get("skipped") == "another build ran at the same time"


def test_a_build_running_over_a_day_still_sees_a_build_that_overlapped_it(
    store: DuckLakeResource,
) -> None:
    import time

    runs = f"{store.settings.metadata_database()}.phlo_build_runs"
    long = store.build_snapshot_marker()
    _build_commits(store, "CREATE SCHEMA lake.silver", "CREATE TABLE lake.silver.a AS SELECT 1 x")
    short = store.build_snapshot_marker()
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (2)")
    store.squash_build_snapshots(short, schemas=["silver"])
    with store.connect() as conn:
        # The long build started 40 hours ago; the short one finished 30 hours ago.
        conn.execute(
            f"UPDATE {runs} SET started_at = ? WHERE build_id = ?",
            [time.time() - 40 * 3600, long["build_id"]],
        )
        conn.execute(
            f"UPDATE {runs} SET started_at = ?, finished_at = ? WHERE build_id = ?",
            [time.time() - 31 * 3600, time.time() - 30 * 3600, short["build_id"]],
        )
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (3)")

    result = store.squash_build_snapshots(long, schemas=["silver"])

    assert result.get("skipped") == "another build ran at the same time"
    assert result["snapshots_expired"] == 0


def test_an_old_build_nothing_overlapped_is_pruned(store: DuckLakeResource) -> None:
    import time

    runs = f"{store.settings.metadata_database()}.phlo_build_runs"
    old = store.build_snapshot_marker()
    _build_commits(store, "CREATE SCHEMA lake.silver", "CREATE TABLE lake.silver.a AS SELECT 1 x")
    store.squash_build_snapshots(old, schemas=["silver"])
    with store.connect() as conn:
        conn.execute(
            f"UPDATE {runs} SET started_at = ?, finished_at = ? WHERE build_id = ?",
            [time.time() - 50 * 3600, time.time() - 49 * 3600, old["build_id"]],
        )
    new = store.build_snapshot_marker()
    _build_commits(store, "INSERT INTO lake.silver.a VALUES (2)")
    store.squash_build_snapshots(new, schemas=["silver"])

    with store.connect(read_only=True) as conn:
        ids = {row[0] for row in conn.execute(f"SELECT build_id FROM {runs}").fetchall()}
    assert old["build_id"] not in ids
