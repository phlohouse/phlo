"""Live test: a lake loads the good rows of a batch and keeps the bad ones.

Starts a new project's default stack and loads a source with two bad rows in
it. The run publishes the table and its rejected rows together, and a day
loaded again does not add them twice. A load over its limit publishes nothing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

DAY = "2025-01-15"
ASSET = """import pandera.pandas as pa
import phlo


class Orders(pa.DataFrameModel):
    id: int
    status: str = pa.Field(isin=["paid", "open"])
    amount: float


@phlo.ingest.dlt(
    table_name="{table}",
    unique_key="id",
    group="csv",
    validation_schema=Orders,
    rejected_rows={{"max_percent": {limit}}},
)
def {table}(partition_date: str):
    return [
        {{"id": 1, "status": "paid", "amount": 10.0}},
        {{"id": 2, "status": "stolen", "amount": 4.0}},
        {{"id": 3, "status": "open", "amount": "n/a"}},
        {{"id": 4, "status": "open", "amount": 2.5}},
    ]
"""


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("dlt", template="csv-batch", dev=True) as project:
        project.write("domains/csv/ingest/orders.py", ASSET.format(table="orders", limit=60))
        project.write(
            "domains/csv/ingest/strict_orders.py",
            ASSET.format(table="strict_orders", limit=10),
        )
        project.start(ready_timeout=900)
        yield project


def _tables(project: LiveProject) -> set[str]:
    listed = project.phlo_json("query", "--tables")["rows"]
    return {row["table_name"] for row in listed if row["table_schema"] == "raw"}


def test_good_rows_load_and_bad_ones_are_kept_once(project: LiveProject) -> None:
    for _ in range(2):
        project.phlo("run", "dlt_orders", "--partition", DAY, timeout=600)

    loaded = project.phlo_json("query", "select id, amount from raw.orders order by id")["rows"]
    assert loaded == [{"id": 1, "amount": 10.0}, {"id": 4, "amount": 2.5}]
    kept = project.phlo_json("query", "select reasons, partition_key from raw.orders_rejected")
    assert {row["partition_key"] for row in kept["rows"]} == {DAY}
    assert sorted(json.loads(row["reasons"])[0]["rule"] for row in kept["rows"]) == [
        "has the wrong type",
        "is not one of 'paid', 'open'",
    ]


def test_a_load_over_its_limit_publishes_nothing(project: LiveProject) -> None:
    failed = project.phlo("run", "dlt_strict_orders", "--partition", DAY, timeout=600, check=False)

    assert failed.returncode != 0
    assert "2 of 4 rows for raw.strict_orders were rejected" in failed.stdout + failed.stderr
    assert not _tables(project) & {"strict_orders", "strict_orders_rejected"}
