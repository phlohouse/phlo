"""Checks that compare the checked table with a source, run on a real DuckDB."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import duckdb
import pandas as pd
import pytest

from phlo_pandera import (
    AggregateConsistencyCheck,
    AggregateSpec,
    ChecksumReconciliationCheck,
    KeyParityCheck,
    MultiAggregateConsistencyCheck,
    ReconciliationCheck,
    clear_quality_checks,
    get_quality_checks,
    phlo_pandera,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from phlo.capabilities import CheckResult

    from phlo_pandera.checks import QualityCheck


@pytest.fixture(autouse=True)
def _fresh_registry() -> Iterator[None]:
    clear_quality_checks()
    yield
    clear_quality_checks()


@pytest.fixture
def lake() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect() as connection:
        yield connection


def run(
    connection: duckdb.DuckDBPyConnection,
    *checks: QualityCheck,
    table: str = "target",
    partition_key: str | None = None,
    **options: Any,
) -> CheckResult:
    """Run ``checks`` the way an orchestrator does."""
    clear_quality_checks()

    @phlo_pandera(table=table, checks=list(checks), backend="duckdb", **options)
    def matches_source() -> None: ...

    [spec] = get_quality_checks()
    return spec.fn(
        SimpleNamespace(
            run_id="comparison", partition_key=partition_key, resources={"duckdb": connection}
        )
    )


def tables(connection: duckdb.DuckDBPyConnection, *, source: str, target: str) -> None:
    """Fill both tables from the text of a FROM clause."""
    connection.execute(f"CREATE TABLE source AS FROM {source}")
    connection.execute(f"CREATE TABLE target AS FROM {target}")


# --- row counts ---


@pytest.mark.parametrize(
    ("target_rows", "options", "passes"),
    [
        (100, {}, True),
        (80, {}, False),
        (95, {"tolerance": 0.05}, True),
        (90, {"tolerance": 0.05}, False),
        (95, {"absolute_tolerance": 5}, True),
        (110, {"check_type": "rowcount_gte"}, True),
        (90, {"check_type": "rowcount_gte"}, False),
        (96, {"check_type": "rowcount_gte", "absolute_tolerance": 5}, True),
        (50, {"where_clause": "range < 20 OR range >= 70"}, True),
    ],
)
def test_row_counts_are_compared(lake, target_rows, options, passes) -> None:
    tables(lake, source="range(100)", target=f"range({target_rows})")

    result = run(lake, ReconciliationCheck(source_table="source", **options))

    assert result.passed is passes
    counts = result.metadata["reconciliation_check_value"]
    assert counts["target_count"] == target_rows


def test_an_unknown_kind_of_row_count_check_is_refused() -> None:
    with pytest.raises(ValueError, match="rowcount_partiy"):
        ReconciliationCheck(source_table="source", check_type="rowcount_partiy")


def test_a_source_that_cannot_be_read_fails_the_check(lake) -> None:
    lake.execute("CREATE TABLE target AS FROM range(3)")

    result = run(lake, ReconciliationCheck(source_table="nowhere"))

    assert not result.passed
    assert "nowhere" in result.metadata["failures"]


def test_a_comparison_outside_the_decorator_says_where_it_belongs() -> None:
    with pytest.raises(ValueError, match="phlo.quality"):
        ReconciliationCheck(source_table="source").execute(pd.DataFrame(), None)


@pytest.mark.parametrize(
    "check",
    [
        ReconciliationCheck(source_table="source"),
        KeyParityCheck(source_table="source", key_columns=["id"]),
        ChecksumReconciliationCheck(source_table="source", key_columns=["id"]),
        AggregateConsistencyCheck(
            source_table="source", aggregate_column="amount", source_expression="SUM(amount)"
        ),
        AggregateConsistencyCheck(
            source_table="source",
            aggregate_column="amount",
            source_expression="SUM(amount)",
            group_by=["id"],
        ),
    ],
    ids=lambda check: type(check).__name__,
)
def test_a_target_that_lost_every_row_fails(lake, check) -> None:
    tables(
        lake,
        source="(SELECT 1 AS id, 5 AS amount)",
        target="(SELECT 1 AS id, 5 AS amount WHERE false)",
    )

    assert not run(lake, check).passed

    lake.execute("DELETE FROM source")
    assert run(lake, check).passed


# --- days ---


def test_the_source_is_read_for_the_same_days_as_the_target(lake) -> None:
    days = "(VALUES (1, DATE '2024-01-01'), (2, DATE '2024-01-02')) AS rows(id, day)"
    tables(lake, source=days, target=f"{days} WHERE id = 2")
    check = ReconciliationCheck(source_table="source", partition_column="day")

    result = run(lake, check, partition_key="2024-01-02", partition_column="day")
    assert result.passed, result.metadata

    # The whole target is compared with the whole source, also in a run for one day.
    result = run(
        lake, check, partition_key="2024-01-02", partition_column="day", partition_aware=False
    )
    assert not result.passed


def test_a_table_without_the_days_of_a_load_is_compared_as_a_whole(lake) -> None:
    lake.execute("CREATE TABLE source AS SELECT 1 AS id, '2020-01-01' AS _phlo_partition_date")
    lake.execute("CREATE TABLE target AS SELECT 1 AS id")

    result = run(lake, ReconciliationCheck(source_table="source"), partition_key="2024-01-02")

    assert result.passed, result.metadata


# --- totals ---


def test_grouped_totals_name_every_group_that_differs(lake) -> None:
    tables(
        lake,
        source="(VALUES ('a', 10), ('a', 5), ('b', 7), ('lost', 0), (NULL, 3)) AS r(kind, amount)",
        target="(VALUES ('a', 15), ('b', 8), ('extra', 0), (NULL, 3)) AS r(kind, total)",
    )
    check = AggregateConsistencyCheck(
        source_table="source",
        aggregate_column="total",
        source_expression="SUM(amount)",
        group_by=["kind"],
    )

    result = run(lake, check)

    assert not result.passed
    assert result.metadata["aggregate_consistency_check_value"] == {
        "mismatches": 3,
        "total_checked": 4,
    }
    samples = result.metadata["aggregate_consistency_check_sample_mismatches"]
    assert [
        (sample["group_key"], sample.get("reason") or (sample["target"], sample["source"]))
        for sample in samples
    ] == [
        ("('extra',)", "missing_in_source"),
        ("('lost',)", "missing_in_target"),
        ("('b',)", (8, 7)),
    ]


def test_a_missing_group_column_fails(lake) -> None:
    tables(lake, source="(SELECT 'a' AS kind, 1 AS n)", target="(SELECT 1 AS total)")
    check = AggregateConsistencyCheck(
        source_table="source",
        aggregate_column="total",
        source_expression="COUNT(*)",
        group_by=["kind"],
    )

    result = run(lake, check)

    assert not result.passed
    assert "kind" in result.metadata["failures"]


@pytest.mark.parametrize(
    ("total", "options", "passes"),
    [
        (100, {}, True),
        (95, {"tolerance": 0.05}, True),
        (94, {"tolerance": 0.05}, False),
        (98, {"absolute_tolerance": 2}, True),
    ],
)
def test_totals_without_groups_are_summed(lake, total, options, passes) -> None:
    tables(
        lake,
        source="(SELECT 1 AS amount FROM range(100))",
        target=f"(SELECT unnest([{total} - 40, 40]) AS total)",
    )
    check = AggregateConsistencyCheck(
        source_table="source",
        aggregate_column="total",
        source_expression="SUM(amount)",
        **options,
    )

    assert run(lake, check).passed is passes


@pytest.mark.parametrize("revenue", [30, 31])
def test_several_totals_are_each_compared_with_their_own_column(lake, revenue) -> None:
    tables(
        lake,
        source="(VALUES (1, 10), (2, 20)) AS r(id, price)",
        target=f"(SELECT 2 AS items, {revenue} AS revenue)",
    )
    check = MultiAggregateConsistencyCheck(
        source_table="source",
        aggregates=[
            AggregateSpec(name="item_count", expression="COUNT(*)", target_column="items"),
            AggregateSpec(name="total_price", expression="SUM(price)", target_column="revenue"),
        ],
    )

    result = run(lake, check)

    assert result.passed is (revenue == 30)
    names = [
        sample["aggregate"]
        for sample in result.metadata["multi_aggregate_consistency_check_sample_mismatches"]
    ]
    assert names == ([] if revenue == 30 else ["total_price"])


# --- keys ---


def test_keys_find_a_lost_row_behind_a_double_one(lake) -> None:
    tables(
        lake,
        source="(VALUES (1, 'x'), (2, NULL)) AS r(id, part)",
        target="(VALUES (1, 'x'), (1, 'x')) AS r(id, part)",
    )
    check = KeyParityCheck(source_table="source", key_columns=["id", "part"])

    result = run(lake, ReconciliationCheck(source_table="source"), check)

    assert not result.passed
    assert result.metadata["checks_failed"] == 1
    assert result.metadata["key_parity_check_value"]["missing_in_target"] == 1

    check.tolerance = 0.5
    assert run(lake, check).passed


# --- every value ---


def test_values_are_the_same_whatever_type_holds_them(lake) -> None:
    tables(
        lake,
        source="""(SELECT 1::BIGINT AS id, 2.5::DECIMAL(38, 10) AS price, 3::INTEGER AS n,
                   DATE '2024-01-01' AS day, NULL::VARCHAR AS note, 'run-1' AS _phlo_run_id)""",
        target="""(SELECT 1::INTEGER AS id, 2.50000001::DOUBLE AS price, 3.0::DOUBLE AS n,
                   TIMESTAMP '2024-01-01 00:00:00' AS day, NULL::VARCHAR AS note,
                   'run-2' AS _phlo_run_id)""",
    )

    result = run(lake, ChecksumReconciliationCheck(source_table="source", key_columns=["id"]))

    assert result.passed, result.metadata


def test_values_that_differ_are_counted_by_kind(lake) -> None:
    tables(
        lake,
        source="(VALUES (1, 'a'), (2, 'b'), (3, 'c')) AS r(id, value)",
        target="(VALUES (1, 'a'), (2, NULL), (4, 'd'), (4, 'd')) AS r(id, value)",
    )
    check = ChecksumReconciliationCheck(source_table="source", key_columns=["id"])

    result = run(lake, check)

    assert not result.passed
    values = result.metadata["checksum_reconciliation_check_value"]
    assert values["different_rows"] == 1
    assert values["missing_in_target"] == 1
    assert values["missing_in_source"] == 1

    check.absolute_tolerance = 4
    assert run(lake, check).passed


@pytest.mark.parametrize("options", [{"sample": 0.2}, {"limit": 50}])
def test_a_part_of_a_big_table_can_be_compared(lake, options) -> None:
    rows = "(SELECT range AS id, range * 2 AS value FROM range(1000))"
    tables(lake, source=rows, target=rows)
    check = ChecksumReconciliationCheck(source_table="source", key_columns=["id"], **options)

    result = run(lake, check)

    assert result.passed
    compared = result.metadata["checksum_reconciliation_check_value"]["total_keys"]
    assert 0 < compared < 400

    lake.execute("UPDATE target SET value = value + 1")
    assert not run(lake, check).passed
