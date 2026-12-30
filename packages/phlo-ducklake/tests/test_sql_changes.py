"""A person's SQL changes the lakehouse, and the lakehouse remembers whose change it was."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.read_only_query import ReadOnlyQueryRejected
from phlo.capabilities.sql_write import ChangedBy
from phlo.sql_changes import read_change
from phlo_duckdb import access_policies, engine
from phlo_duckdb.writes import DuckDBSqlWrite

from phlo_ducklake.connection import lake_attachment

if TYPE_CHECKING:
    from pathlib import Path

    from phlo_ducklake.resource import DuckLakeResource

SCHEMA = pa.schema([pa.field("id", pa.int64()), pa.field("name", pa.string())])


@pytest.fixture
def lake(
    store: DuckLakeResource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> DuckLakeResource:
    monkeypatch.setattr(
        engine,
        "table_store_attachment",
        lambda *, read_only, **_: lake_attachment(store.settings, read_only=read_only),
    )
    monkeypatch.setattr(access_policies, "configured_policies", lambda project_config=None: None)
    loaded = tmp_path / "loaded.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "name": ["a", "b", "c"]}), loaded)
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    store.append_parquet(table_name="raw.events", data_path=loaded)
    return store


def _change(store: DuckLakeResource, sql: str) -> int | None:
    change = read_change(sql, dialect="duckdb", catalog=store.settings.ducklake_catalog_name)
    assert change is not None
    made = DuckDBSqlWrite().change(
        change, scope="lake", ref="main", by=ChangedBy("ann@x.org"), seconds=30
    )
    return asyncio.run(made).rows


def _count(store: DuckLakeResource) -> int:
    with store.connect(read_only=True) as conn:
        row = conn.execute("SELECT count(*) FROM lake.raw.events").fetchone()
    assert row is not None
    return row[0]


def test_the_history_names_the_person_and_can_go_back(lake: DuckLakeResource) -> None:
    before = lake.get_catalog("main").load_table("raw.events").current_snapshot()
    assert _change(lake, "DELETE FROM raw.events WHERE id < 3") == 2
    versions = lake.get_catalog("main").load_table("raw.events").snapshots()
    signed = [version.summary.additional_properties.get("phlo.changed_by") for version in versions]
    assert signed[-1] == "ann@x.org"
    assert set(signed[:-1]) == {None}
    assert _count(lake) == 1
    lake.rollback_to_snapshot(table_name="raw.events", snapshot_id=before.snapshot_id)
    assert _count(lake) == 3


def test_a_change_makes_one_version_or_none(lake: DuckLakeResource) -> None:
    def versions() -> int:
        return len(lake.get_catalog("main").load_table("raw.events").snapshots())

    before = versions()
    with pytest.raises(ReadOnlyQueryRejected):
        _change(lake, "INSERT INTO raw.events VALUES ('not a number', 'x')")
    assert versions() == before
    assert _change(lake, "INSERT INTO raw.events SELECT id + 10, name FROM raw.events") == 3
    assert versions() == before + 1


def test_a_new_table_needs_no_pipeline(lake: DuckLakeResource) -> None:
    _change(lake, "CREATE SCHEMA team")
    assert _change(lake, "CREATE TABLE team.notes AS SELECT * FROM raw.events") == 3
    _change(lake, "CREATE VIEW team.short AS SELECT id FROM team.notes")
    with pytest.raises(ReadOnlyQueryRejected):
        _change(lake, "DROP SCHEMA team")
    _change(lake, "DROP VIEW team.short")
    _change(lake, "DROP TABLE team.notes")
    _change(lake, "DROP SCHEMA team")
