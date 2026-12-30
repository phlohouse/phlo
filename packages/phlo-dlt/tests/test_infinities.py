"""Infinite numbers reach the staged Parquet files, though DLT passes rows on as JSON."""

from __future__ import annotations

from math import inf
from typing import TYPE_CHECKING, Any

import dlt
import pyarrow.parquet as pq
import pytest

from phlo_dlt.infinities import keep_infinities

if TYPE_CHECKING:
    from pathlib import Path


def load(tmp_path: Path, source: Any) -> dict[str, list[Any]]:
    pipeline = dlt.pipeline(
        "infinities",
        destination=dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket")),
        dataset_name="d",
        pipelines_dir=str(tmp_path / "pipelines"),
    )
    pipeline.run(keep_infinities(source), loader_file_format="parquet")
    [file] = (tmp_path / "bucket" / "d").glob("[!_]*/*.parquet")
    table = pq.read_table(file)
    return {name: table[name].to_pylist() for name in table.column_names if name[0] != "_"}


@pytest.mark.parametrize("paged", [False, True])
def test_infinite_numbers_are_kept(tmp_path: Path, paged: bool) -> None:
    rows = [{"id": 1, "Score": 1.5}, {"id": 2, "Score": inf, "at": {"far": -inf}}]
    resource = dlt.resource([rows] if paged else rows, name="t")
    assert load(tmp_path, resource) == {
        "id": [1, 2],
        "score": [1.5, inf],
        "at__far": [None, -inf],
    }


def test_a_column_declared_as_decimal_stays_decimal(tmp_path: Path) -> None:
    columns: Any = {"price": {"data_type": "decimal"}}
    resource = dlt.resource([{"id": 1, "price": inf}], name="t", columns=columns)
    assert load(tmp_path, resource) == {"id": [1], "price": [None]}


def test_a_source_that_names_its_tables_keeps_the_names(tmp_path: Path) -> None:
    @dlt.resource(name="t")
    def rows():
        yield dlt.mark.with_table_name({"id": 1, "score": inf}, "other")

    load(tmp_path, rows())
    assert (tmp_path / "bucket" / "d" / "other").is_dir()
