"""The ``rejected_rows`` policy: good rows load, bad ones are kept with their reasons."""

import json
from types import SimpleNamespace
from typing import Any, cast

import pandas as pd
import pandera.pandas as pa
import pyarrow.parquet as pq
import pytest
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies.rejected_rows import RejectedRowsLimitError, RejectedRowsPolicy
from phlo.logging import get_logger

from phlo_dlt.decorator import phlo_ingestion
from phlo_dlt.dlt_helpers import DltStagingResult
from phlo_dlt.executor import DltIngester
from phlo_dlt.pandera_checks import reject_failing_rows
from phlo_dlt.registry import TableConfig

ANY_NUMBER = RejectedRowsPolicy()


class Orders(pa.DataFrameModel):
    id: int = pa.Field(ge=0)
    status: str = pa.Field(isin=["paid", "open"])


class Amounts(pa.DataFrameModel):
    id: int
    amount: float = pa.Field(ge=0)


class Store:
    """A table store that keeps what it was given."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, str]] = []
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def schema_from_arrow(self, arrow_schema):
        return arrow_schema

    def ensure_table(self, **_kwargs):
        return None

    def merge_parquet(self, *, table_name, data_path, unique_key, override_ref):
        self.writes.append((table_name, override_ref))
        self.rows[table_name] = pq.read_table(data_path).to_pylist()
        return {}


def _staged(tmp_path, *files):
    paths = []
    for number, rows in enumerate(files):
        path = tmp_path / f"part{number}.parquet"
        pd.DataFrame(rows).to_parquet(path, index=False)
        paths.append(path)
    return paths


def _ingest(monkeypatch, paths, store, *, policy=ANY_NUMBER, schema=Orders):
    monkeypatch.setattr(
        "phlo_dlt.executor.extract_to_parquet", lambda **_: DltStagingResult(paths, 0.01, None)
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.inject_metadata_columns", lambda parquet_path, **_: parquet_path
    )

    def merge(*, parquet_paths, branch_name, **_kwargs):
        store.writes.append(("raw.orders", branch_name))
        store.rows["raw.orders"] = [
            row for path in parquet_paths for row in pq.read_table(path).to_pylist()
        ]
        return {"rows_inserted": len(store.rows["raw.orders"]), "rows_deleted": 0}

    monkeypatch.setattr("phlo_dlt.executor.merge_to_table_store", merge)
    return DltIngester(
        context=None,
        logger=get_logger("test_rejected_rows"),
        table_config=TableConfig("orders", None, schema, "id", "raw", rejected_rows=policy),
        table_store_resource=cast(Any, store),
        dlt_source_func=lambda partition_date: object(),
        strict_validation=True,
    ).run_ingestion(partition_key="2026-03-05")


def test_good_rows_load_and_bad_ones_are_kept(monkeypatch, tmp_path) -> None:
    paths = _staged(
        tmp_path,
        [{"id": 1, "status": "paid"}, {"id": -2, "status": "stolen"}],
        [{"id": 3, "status": None}, {"id": 4, "status": "open"}],
    )
    store = Store()

    result = _ingest(monkeypatch, paths, store)

    assert [row["id"] for row in store.rows["raw.orders"]] == [1, 4]
    kept = store.rows["raw.orders_rejected"]
    assert [json.loads(row["rejected_row"])["id"] for row in kept] == [-2, 3]
    assert {reason["column"] for reason in json.loads(kept[0]["reasons"])} == {"id", "status"}
    assert json.loads(kept[1]["reasons"]) == [{"column": "status", "rule": "has empty values"}]
    # The bad rows go first, to the same ref, so a failure in between loses none.
    assert [table for table, _ in store.writes] == ["raw.orders_rejected", "raw.orders"]
    assert len({ref for _, ref in store.writes}) == 1
    check = next(c for c in result.check_results if c.check_name == "rejected_rows")
    assert (check.passed, check.severity, check.metadata["failed_count"]) == (False, "warn", 2)
    assert all(c.passed for c in result.check_results if c is not check)
    assert result.metadata["rows_rejected"] == 2


def test_a_clean_load_writes_no_rejected_table(monkeypatch, tmp_path) -> None:
    store = Store()

    result = _ingest(monkeypatch, _staged(tmp_path, [{"id": 1, "status": "paid"}]), store)

    assert [table for table, _ in store.writes] == ["raw.orders"]
    assert all(check.passed for check in result.check_results)
    assert result.metadata["rows_rejected"] == 0


@pytest.mark.parametrize(
    "policy, rows",
    [
        (RejectedRowsPolicy(max_percent=20), [(1, "paid"), (2, "stolen"), (3, "open")]),
        (RejectedRowsPolicy(), [(1, "stolen"), (2, "stolen")]),
    ],
)
def test_too_many_bad_rows_write_nothing(monkeypatch, tmp_path, policy, rows) -> None:
    store = Store()
    paths = _staged(tmp_path, [{"id": i, "status": status} for i, status in rows])

    with pytest.raises(RejectedRowsLimitError, match="nothing was loaded: status: is not one of"):
        _ingest(monkeypatch, paths, store, policy=policy)

    assert store.writes == []


def test_a_missing_column_still_fails_the_load(monkeypatch, tmp_path) -> None:
    store = Store()

    with pytest.raises(RuntimeError, match="contract validation failed"):
        _ingest(monkeypatch, _staged(tmp_path, [{"id": 1}, {"id": 2}]), store)

    assert store.writes == []


def test_a_store_that_cannot_keep_them_is_refused_before_reading(monkeypatch, tmp_path) -> None:
    with pytest.raises(PhloConfigError, match="cannot keep rejected rows"):
        _ingest(monkeypatch, [], cast(Any, SimpleNamespace()))


def test_a_wrong_typed_value_is_named_and_leaves_no_empty_column(tmp_path) -> None:
    paths = _staged(
        tmp_path,
        [
            {"id": 1, "amount": 2.0, "amount__v_text": None},
            {"id": 2, "amount": None, "amount__v_text": "n/a"},
            {"id": 3, "amount": None, "amount__v_text": None},
        ],
    )

    rejected = reject_failing_rows(paths, schema_class=Amounts)

    assert rejected is not None
    assert list(rejected.reasons) == [
        [("amount", "has the wrong type")],
        [("amount", "has empty values")],
    ]
    assert pq.read_table(paths[0]).column_names == ["id", "amount"]


@pytest.mark.parametrize(
    "options", [{"validate": False}, {"validation_schema": None}, {"validation_mode": "sample"}]
)
def test_the_decorator_needs_every_row_checked(options) -> None:
    with pytest.raises(PhloConfigError, match="rejected_rows needs a validation_schema"):
        phlo_ingestion(
            **{
                "table_name": "orders",
                "unique_key": "id",
                "group": "raw",
                "validation_schema": Orders,
                "rejected_rows": True,
                **options,
            }
        )
