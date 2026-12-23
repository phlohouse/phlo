"""Counts and samples of what differs between two copies of a table."""

from __future__ import annotations

from phlo.security.access_policy import parse_access_policies
from phlo.tries import TableComparison, compare_table, sample_table
from tests.tries.conftest import LIVE, Lake

ORDERS = (
    "SELECT * FROM (VALUES (1, 'GB', 10.0::DOUBLE), (2, 'DE', 20.0::DOUBLE), "
    "(3, 'FR', NULL)) t(id, country, amount)"
)


def _compare(lake: Lake, before: str, after: str, *key: str) -> TableComparison:
    lake.create_lake_copy("try", source=LIVE)
    lake.build(LIVE, "orders", before)
    lake.build("try", "orders", after)
    return compare_table(
        lake,
        ("raw", "orders"),
        before_catalog=lake.catalog(LIVE),
        after_catalog=lake.catalog("try"),
        key=key,
    )


def _sample(lake: Lake, comparison: TableComparison, policies: dict | None = None) -> dict:
    return sample_table(
        lake,
        comparison,
        before_catalog=lake.catalog(LIVE),
        after_catalog=lake.catalog("try"),
        policies=parse_access_policies(policies or {}),
    )


def _counts(comparison: TableComparison) -> tuple[int, int, int | None]:
    return comparison.added, comparison.removed, comparison.changed


def test_rows_are_matched_on_the_key(lake: Lake) -> None:
    after = (
        "SELECT * FROM (VALUES (1, 'GB', 11.0::DOUBLE), (3, 'FR', 5.0::DOUBLE), "
        "(4, 'ES', 1.0::DOUBLE)) t(id, country, amount)"
    )

    comparison = _compare(lake, ORDERS, after, "id")

    assert (comparison.rows_before, comparison.rows_after) == (3, 3)
    assert _counts(comparison) == (1, 1, 2)
    assert comparison.changed_columns == {"amount": 2}
    samples = _sample(lake, comparison)
    assert samples["added"] == [{"id": 4, "country": "ES", "amount": 1.0}]
    assert samples["removed"] == [{"id": 2, "country": "DE", "amount": 20.0}]
    assert samples["changed"] == [
        {"key": {"id": 1}, "changes": {"amount": [10.0, 11.0]}},
        {"key": {"id": 3}, "changes": {"amount": [None, 5.0]}},
    ]


def test_the_same_rows_are_the_same(lake: Lake) -> None:
    assert _compare(lake, ORDERS, f"{ORDERS} ORDER BY id DESC", "id").same


def test_without_a_key_a_changed_row_is_one_removed_and_one_added(lake: Lake) -> None:
    comparison = _compare(lake, ORDERS, ORDERS.replace("'GB'", "'UK'"))

    assert _counts(comparison) == (1, 1, None)
    assert "no unique key" in str(comparison.note)
    assert _sample(lake, comparison)["added"] == [{"id": 1, "country": "UK", "amount": 10.0}]


def test_duplicate_rows_are_counted_without_a_key(lake: Lake) -> None:
    assert _counts(_compare(lake, ORDERS, f"{ORDERS} UNION ALL {ORDERS}")) == (3, 0, None)


def test_a_key_that_is_not_unique_is_not_used(lake: Lake) -> None:
    comparison = _compare(lake, ORDERS, f"{ORDERS} UNION ALL SELECT 1, 'XX', 0.0", "id")

    assert _counts(comparison) == (1, 0, None)
    assert comparison.note == "id is not unique in the try, so rows are not matched"


def test_a_key_the_table_does_not_have_is_not_used(lake: Lake) -> None:
    comparison = _compare(lake, ORDERS, ORDERS, "order_id")
    assert comparison.key == []
    assert "order_id is not in both versions" in str(comparison.note)


def test_the_last_digits_of_a_float_sum_do_not_count(lake: Lake) -> None:
    before = "SELECT 1 AS id, 0.1::DOUBLE + 0.2::DOUBLE AS total"
    after = "SELECT 1 AS id, 0.3::DOUBLE AS total"
    assert _compare(lake, before, after, "id").same
    assert _compare(Lake(), before, after).same


def test_a_real_float_change_counts_with_and_without_a_key(lake: Lake) -> None:
    before = "SELECT 1 AS id, 24057.96::DOUBLE AS total"
    after = "SELECT 1 AS id, 24057.97::DOUBLE AS total"
    assert _counts(_compare(lake, before, after, "id")) == (0, 0, 1)
    assert _counts(_compare(Lake(), before, after)) == (1, 1, None)


def test_special_floats_compare(lake: Lake) -> None:
    values = (
        "SELECT * FROM (VALUES (1, 'nan'::DOUBLE), (2, 'inf'::DOUBLE), (3, 0.0::DOUBLE), "
        "(4, NULL), (5, -3e-200::DOUBLE)) t(id, x)"
    )
    assert _compare(lake, values, values, "id").same
    assert _compare(Lake(), values, values).same


def test_a_change_to_or_from_infinity_counts(lake: Lake) -> None:
    before = (
        "SELECT * FROM (VALUES (1, 'inf'::DOUBLE), (2, 'inf'::DOUBLE), (3, 1.0::DOUBLE)) t(id, x)"
    )
    after = (
        "SELECT * FROM (VALUES (1, 1.0::DOUBLE), (2, '-inf'::DOUBLE), (3, 'inf'::DOUBLE)) t(id, x)"
    )
    assert _counts(_compare(lake, before, after, "id")) == (0, 0, 3)
    assert _counts(_compare(Lake(), before, after)) == (3, 3, None)


def test_a_key_with_an_empty_value_is_not_used(lake: Lake) -> None:
    rows = f"{ORDERS} UNION ALL SELECT NULL, 'XX', 0.0"
    comparison = _compare(lake, rows, rows, "id")
    assert comparison.same
    assert comparison.note == "id is empty in some rows of the live table, so rows are not matched"


def test_added_removed_and_retyped_columns_are_named(lake: Lake) -> None:
    after = f"SELECT id::BIGINT AS id, amount, 'x' AS note FROM ({ORDERS}) t"

    comparison = _compare(lake, ORDERS, after, "id")

    assert comparison.columns_added == ["note"]
    assert comparison.columns_removed == ["country"]
    assert comparison.columns_retyped == {"id": ["INTEGER", "BIGINT"]}
    assert _counts(comparison) == (0, 0, 0)
    assert not comparison.same


def test_a_type_change_that_rounds_values_counts_them_as_changed(lake: Lake) -> None:
    before = "SELECT 1 AS id, 10.27::DOUBLE AS amount UNION ALL SELECT 2, 5.5::DOUBLE"
    after = f"SELECT id, amount::DECIMAL(10, 1) AS amount FROM ({before}) t"

    comparison = _compare(lake, before, after, "id")

    assert _counts(comparison) == (0, 0, 1)
    # The live value is shown as it is stored, not as the new type would round it.
    ((old, _new),) = [row["changes"]["amount"] for row in _sample(lake, comparison)["changed"]]
    assert old == 10.27
    other = Lake()
    unmatched = _compare(other, before, after)
    assert _counts(unmatched) == (1, 1, None)
    assert _sample(other, unmatched)["removed"] == [{"id": 1, "amount": 10.27}]


def test_a_new_table_is_all_added(lake: Lake) -> None:
    lake.create_lake_copy("try", source=LIVE)
    lake.build("try", "orders", ORDERS)
    comparison = compare_table(
        lake,
        ("raw", "orders"),
        before_catalog=lake.catalog(LIVE),
        after_catalog=lake.catalog("try"),
        key=["id"],
    )
    assert (comparison.rows_before, comparison.rows_after, comparison.added) == (None, 3, 3)
    assert comparison.note == "not in the live lake yet"


def test_masked_columns_and_filtered_rows_are_not_shown(lake: Lake) -> None:
    comparison = _compare(lake, ORDERS, ORDERS.replace("10.0", "11.0"), "id")
    everyone = {"table": "raw.orders", "except_users": ["admin"]}
    masked = {"access_policies": [{**everyone, "column_masks": {"amount": "NULL"}}]}
    filtered = {"access_policies": [{**everyone, "row_filter": "country = 'GB'"}]}
    assert _sample(lake, comparison)["changed"][0]["changes"] == {"amount": [10.0, 11.0]}
    assert _sample(lake, comparison, masked)["changed"][0]["changes"] == {
        "amount": ["(masked)", "(masked)"]
    }
    hidden = _sample(lake, comparison, filtered)
    assert hidden["changed"] == []
    assert "row filter" in hidden["note"]


def test_a_table_that_is_not_live_yet_shows_its_first_rows(lake: Lake) -> None:
    lake.create_lake_copy("try", source=LIVE)
    lake.build("try", "orders", ORDERS)
    comparison = compare_table(
        lake,
        ("raw", "orders"),
        before_catalog=lake.catalog(LIVE),
        after_catalog=lake.catalog("try"),
    )

    samples = _sample(lake, comparison)

    assert {row["id"] for row in samples["added"]} == {1, 2, 3}
    assert samples["removed"] == samples["changed"] == []


def test_rules_on_another_table_hide_the_rows_of_a_try(lake: Lake) -> None:
    comparison = _compare(lake, ORDERS, ORDERS.replace("10.0", "11.0"), "id")
    other = {"table": "raw.people", "except_users": ["admin"], "column_masks": {"email": "NULL"}}
    for policies in (
        [other],
        [{"users": ["ana"], "tables": ["raw.orders"]}],
    ):
        hidden = _sample(lake, comparison, {"access_policies": policies})
        assert hidden["changed"] == []
        assert "another table" in hidden["note"]
