"""A merge skips its per-key delete only when no data file can hold an incoming key."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType

from phlo_iceberg import concurrency
from phlo_iceberg.tables import _may_hold_keys

_SCHEMA = Schema(
    NestedField(1, "id", LongType(), required=False),
    NestedField(2, "label", StringType(), required=False),
)


@pytest.fixture
def table(tmp_path):
    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=tmp_path.as_uri()
    )
    catalog.create_namespace("raw")
    return catalog.create_table("raw.events", _SCHEMA)


def _rows(ids: list[int | None]) -> pa.Table:
    return pa.table(
        {"id": pa.array(ids, pa.int64()), "label": pa.array([str(i) for i in ids], pa.string())}
    )


def test_an_empty_table_holds_no_keys(table) -> None:
    assert _may_hold_keys(table, "id", _rows([1, 2, 3])) is False


def test_keys_outside_every_file_range_are_not_held(table) -> None:
    table.append(_rows([1, 2, 3]))

    assert _may_hold_keys(table, "id", _rows([10, 11])) is False


def test_keys_inside_a_file_range_may_be_held(table) -> None:
    table.append(_rows([1, 5, 9]))

    # 4 is not in the file, but only the column bounds are checked.
    assert _may_hold_keys(table, "id", _rows([4])) is True
    assert _may_hold_keys(table, "id", _rows([9, 20])) is True


def test_null_keys_always_take_the_full_delete(table) -> None:
    table.append(_rows([1, 2]))

    assert _may_hold_keys(table, "id", _rows([None, 50])) is True


def test_a_table_that_cannot_be_planned_takes_the_full_delete() -> None:
    class Broken:
        def current_snapshot(self) -> object:
            raise RuntimeError("catalogue unavailable")

    broken: Any = Broken()
    assert _may_hold_keys(broken, "id", _rows([1])) is True


def test_nested_submissions_run_inline_so_the_pool_cannot_deadlock() -> None:
    pool = concurrency.InlineNestedThreadPool(max_workers=2)
    started = threading.Barrier(2)

    def outer(index: int) -> list[int]:
        # Both workers are busy here, so a queued nested task would never run.
        started.wait(timeout=5)
        return list(pool.map(lambda value: value * index, range(3)))

    try:
        futures = [pool.submit(outer, index) for index in (1, 2)]
        assert [future.result(timeout=5) for future in futures] == [[0, 1, 2], [0, 2, 4]]
    finally:
        pool.shutdown()


def test_install_makes_pyiceberg_use_the_inline_pool() -> None:
    from pyiceberg.utils.concurrent import ExecutorFactory

    concurrency.install()
    concurrency.install()

    assert isinstance(ExecutorFactory.get_or_create(), concurrency.InlineNestedThreadPool)


def test_concurrent_merges_into_different_tables_finish(tmp_path) -> None:
    concurrency.install()
    catalog = SqlCatalog(
        "many", uri=f"sqlite:///{tmp_path / 'many.db'}", warehouse=tmp_path.as_uri()
    )
    catalog.create_namespace("raw")
    tables = [catalog.create_table(f"raw.t{index}", _SCHEMA) for index in range(12)]
    for table in tables:
        table.append(_rows([1, 2, 3]))

    def merge(table) -> int:
        with table.transaction() as transaction:
            transaction.delete("id = 2")
            transaction.append(_rows([2]))
        return len(table.scan().to_arrow())

    with ThreadPoolExecutor(max_workers=12) as threads:
        counts = list(threads.map(merge, tables, timeout=60))

    assert counts == [3] * 12
