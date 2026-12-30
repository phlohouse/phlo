"""Behavioral rules for DuckLake connection pooling, schema, revisions, sizes, catalogue move, and resource."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pytest
from phlo.exceptions import PhloConfigError

from phlo_ducklake import (
    catalogue_move,
    connect,
    connection,
    dropped,
    plugin,
    resource,
    revisions,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_ducklake_resource_unquote_and_require_key() -> None:
    assert resource._unquote('"orders"') == "orders"
    assert resource._unquote('"my""table"') == 'my"table'
    assert resource._unquote("plain") == "plain"
    assert resource._unquote('"') == '"'

    target = pa.schema([("id", pa.int64()), ("name", pa.string())])
    assert resource._require_key("id", target) == "id"
    for bad in (None, "", "missing"):
        with pytest.raises(PhloConfigError, match="Merge key"):
            resource._require_key(bad, target)


def test_ducklake_connect_returns_false_for_non_mapping_capabilities() -> None:
    assert connect._uses_ducklake({"capabilities": "not-a-dict"}) is False
    assert connect._uses_ducklake({"capabilities": {"defaults": "not-a-dict"}}) is False


def test_ducklake_plugin_declares_snapshots_and_time_travel() -> None:
    specs = plugin.DuckLakeResourceProvider().get_catalogs()
    assert specs[0].support.supports_snapshots is True
    assert specs[0].support.supports_time_travel is True


def test_ducklake_connection_load_extensions_marks_cache_and_shared_pool_spoiled_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    marked: list[Path] = []
    monkeypatch.setattr(connection, "mark_cache", marked.append)

    class FakeConn:
        def execute(self, sql: str) -> Any:
            if "extension_directory" in sql:
                return SimpleNamespace(fetchall=lambda: [(str(tmp_path),)])
            return SimpleNamespace(fetchall=list)

    connection.load_extensions(FakeConn(), [])
    assert marked == [tmp_path]

    # Shared pool tracks joined entries and propagates spoiled=True on leave.
    class FakeShared:
        def __init__(self, pid: int, ext: Any, att: Any) -> None:
            self.pid = pid
            self.extension_directory = ext
            self.attachment = att
            self.readers = 0
            self.spoiled = False

        def matches(self, pid: int, ext: Any, att: Any) -> bool:
            return (self.pid, self.extension_directory, self.attachment) == (pid, ext, att)

    monkeypatch.setattr(connection, "_Shared", FakeShared)
    monkeypatch.setattr(connection, "_shared", [])
    shared = connection._join(str(tmp_path), "att-1")
    assert shared in connection._shared
    assert shared.readers == 1
    evict = connection._leave(shared, spoiled=True)
    assert shared.spoiled is True
    assert evict is True
    assert shared not in connection._shared


def test_ducklake_revisions_timestamp_parsing() -> None:
    epoch = datetime(1970, 1, 1, 0, 0, tzinfo=UTC)
    assert revisions._as_datetime("") == epoch
    assert revisions._as_datetime(None) == epoch
    parsed = revisions._as_datetime("2026-12-01 10:00:00")
    assert parsed == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def test_ducklake_sizes_distinguishes_data_and_delete_files(store: Any, tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = pa.schema([("id", pa.int64()), ("label", pa.string())])
    store.ensure_table(table_name="raw.orders", schema=schema)
    parquet_path = tmp_path / "orders.parquet"
    pq.write_table(
        pa.table(
            {"id": list(range(50)), "label": [f"row-{i}" for i in range(50)]},
            schema=schema,
        ),
        parquet_path,
    )
    store.append_parquet(table_name="raw.orders", data_path=parquet_path)

    before = store.lake_size(older_than_hours=24, table_names=["raw.orders"])
    assert len(before.tables) == 1
    before_tbl = before.tables[0]
    assert before_tbl.table == "raw.orders"
    assert before_tbl.files == 1
    assert before_tbl.bytes > 0

    # Deleting rows above the inlining threshold writes a delete file:
    # bytes increase while active data-file count stays 1.
    store.delete_rows(table_name="raw.orders", predicate="id < 20")
    after = store.lake_size(older_than_hours=24, table_names=["raw.orders"])
    assert len(after.tables) == 1
    after_tbl = after.tables[0]
    assert after_tbl.files == 1
    assert after_tbl.bytes > before_tbl.bytes


def test_ducklake_catalogue_move_unmake_drops_postgres_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(catalogue_move, "_in_postgres", lambda settings, sql: ran.append(sql))
    fake_settings = SimpleNamespace(
        catalog=lambda: ("postgres", "postgresql://localhost/db"),
        metadata_schema=lambda: "ducklake_meta",
    )
    target = catalogue_move._InProject(fake_settings)
    target.unmake()
    assert len(ran) == 1
    assert 'DROP SCHEMA IF EXISTS "ducklake_meta" CASCADE' in ran[0]


def test_ducklake_dropped_bringing_back_includes_sorted_note() -> None:
    from phlo_ducklake.names import TableName

    class FakeConn:
        def execute(self, sql: str, *args: Any) -> Any:
            if "ducklake_table" in sql:
                return SimpleNamespace(fetchall=lambda: [(1, 1, 5, "raw", "orders", None)])
            if "ducklake_snapshot" in sql:
                return SimpleNamespace(fetchall=lambda: [(4,)])
            return SimpleNamespace(fetchall=list)

    stmts = dropped.bringing_back(
        FakeConn(),
        catalog="lake",
        metadata="__ducklake_metadata_lake",
        table_id=1,
        name=TableName("raw", "orders"),
        by="alice",
    )
    joined = "\n".join(stmts)
    assert "undrop raw.orders" in joined
    assert "alice" in joined


def test_ducklake_dropped_transform_kept_rows_connection_options_and_project_state(
    tmp_path: Path,
) -> None:
    from phlo_ducklake import kept_rows, project_state, schema

    # dropped._transformed handles identity vs bucket.
    assert dropped._transformed("identity", '"ts"') == '"ts"'
    assert dropped._transformed("bucket(8)", '"id"') == 'bucket(8, "id")'

    # kept_rows._read distinguishes VARCHAR from INTEGER.
    assert "ELSE CAST" in kept_rows._read("col", "VARCHAR", "VARCHAR")
    assert "ELSE CAST" not in kept_rows._read("col", "INTEGER", "VARCHAR")

    # connection.attach_catalogue includes TYPE <backend> for known backends.
    seen_sql: list[str] = []

    class FakeConn:
        def execute(self, sql: str) -> None:
            seen_sql.append(sql)

    connection.attach_catalogue(
        FakeConn(),
        SimpleNamespace(catalog=lambda: ("sqlite", "/tmp/a.db"), metadata_schema=lambda: None),
        "cat",
        read_only=False,
    )
    connection.attach_catalogue(
        FakeConn(),
        SimpleNamespace(
            catalog=lambda: ("postgres", "postgresql://x"), metadata_schema=lambda: "meta"
        ),
        "cat",
        read_only=True,
    )
    connection.attach_catalogue(
        FakeConn(),
        SimpleNamespace(catalog=lambda: ("unknown", "/tmp/b"), metadata_schema=lambda: None),
        "cat",
        read_only=False,
    )
    assert "TYPE sqlite" in seen_sql[0]
    assert "TYPE postgres" in seen_sql[1] and "READ_ONLY" in seen_sql[1]
    assert "TYPE unknown" not in seen_sql[2]

    # project_state._inside resolves relative paths under root and leaves absolute paths alone.
    assert project_state._inside("sub/file.db", tmp_path) == "sub/file.db"
    abs_path = tmp_path / "abs.db"
    assert project_state._inside(str(abs_path), tmp_path) == "abs.db"

    # schema._is_list returns strict booleans.
    assert schema._is_list(pa.list_(pa.int64())) is True
    assert schema._is_list(pa.large_list(pa.string())) is True
    assert schema._is_list(pa.int64()) is False


def test_ducklake_plugin_connect_endpoints() -> None:
    endpoints = plugin.DuckLakeResourceProvider().get_connect_endpoints()
    assert endpoints is not None
    assert len(endpoints) == 1
    assert endpoints[0].name == "ducklake"
