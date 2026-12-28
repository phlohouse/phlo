"""A report's SQL: its parameters, what it may do and what it may not see."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid
from phlo.reports import queries as report_queries
from phlo.reports.queries import queries_for, with_values
from phlo.security.reader import Reader, reading_as

MASKED = (
    "access_policies:\n"
    "  - table: marts.sales\n"
    "    except_roles: [owner]\n"
    "    column_masks: {email: \"'***'\"}\n"
    "    row_filter: city <> 'Bath'\n"
)
SELLER = Reader(frozenset({"ana"}), frozenset({"seller"}), frozenset({"seller"}))
OWNER = Reader(frozenset({"bo"}), frozenset({"owner"}), frozenset({"owner"}))


def asked(project, sql, reader=None, **parameters):
    queries = queries_for(project.root, env="dev", ref=None, allow=lambda _: None)
    with reading_as(reader):
        return [tuple(row) for row in queries.run("rows", sql, parameters).rows]


@pytest.mark.parametrize("dialect", ["duckdb", "trino", "postgres"])
def test_values_take_the_place_of_parameters_and_nothing_else(dialect):
    sql = """select '$city', "$city", t$city -- $city\nfrom t where c = $city and d = $city"""

    bound, used = with_values(sql, {"city": "O'Hare; drop"}, dialect)

    assert bound == sql.replace("= $city", "= 'O''Hare; drop'")
    assert used == {"city"}


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (None, "NULL"),
        (True, "TRUE"),
        (Decimal("1.50"), "1.50"),
        (date(2026, 1, 2), "CAST('2026-01-02' AS DATE)"),
        (
            datetime(2026, 1, 2, 3, tzinfo=UTC),
            "CAST('2026-01-02 03:00:00+00:00' AS TIMESTAMP WITH TIME ZONE)",
        ),
        (["a", 2], "'a', 2"),
        ([], "NULL"),
    ],
)
def test_each_kind_of_value_is_written_as_itself(value, said):
    assert with_values("select $v", {"v": value}, "trino")[0] == f"select {said}"


def test_an_unknown_parameter_is_named():
    with pytest.raises(ReadOnlyQueryInvalid, match=r"\$week"):
        with_values("select $week", {"day": 1}, "duckdb")


def test_rows_come_back_as_their_types(project):
    rows = asked(project, "select city, paid from marts.sales where city = $c", c="Leeds")

    assert rows == [("Leeds", Decimal("7.5"))]


@pytest.mark.parametrize(
    "sql",
    [
        "drop table marts.sales",
        "select 1; select 2",
        "with gone as (delete from marts.sales returning *) select * from gone",
        "select * from read_csv('/etc/passwd')",
        "select * from other.marts.sales",
        "copy marts.sales to '/tmp/x'",
        "not sql at all (",
    ],
)
def test_sql_that_does_more_than_read_the_projects_tables_is_refused(project, sql):
    with pytest.raises(ValueError):
        asked(project, sql)

    assert len(asked(project, "select * from marts.sales")) == 2


def test_too_many_rows_are_refused_and_not_cut(project, monkeypatch):
    monkeypatch.setattr(report_queries, "MAX_ROWS", 1)

    with pytest.raises(ValueError, match="more than 1 rows"):
        asked(project, "select * from marts.sales")
    assert asked(project, "select count(*) from marts.sales") == [(2,)]


@pytest.mark.parametrize(
    "sql",
    [
        "select city, email from marts.sales",
        "select s.city, s.email from marts.sales s",
        "with t as (select * from marts.sales) select city, email from t",
        "select city, (select max(email) from marts.sales) from marts.sales",
        "select sales.city, sales.email from marts.sales",
        'select city, email from "MARTS"."Sales"',
        "select city, email from marts.sales where email not like '%nobody%'",
    ],
)
def test_masks_and_row_filters_hold_wherever_a_table_is_named(project, sql):
    project.settings(MASKED)

    assert asked(project, sql, SELLER) == [("Leeds", "***")]
    # Nobody that phlo knows sees no more than anybody else.
    assert asked(project, sql) == [("Leeds", "***")]


def test_a_mask_cannot_be_told_from_a_filter(project):
    project.settings(MASKED)

    assert asked(project, "select 1 from marts.sales where email like 'ann%'", SELLER) == []


def test_who_the_policy_spares_sees_everything(project):
    project.settings(MASKED)

    rows = asked(project, "select city, email from marts.sales order by city", OWNER)

    assert rows == [("Bath", "bob@example.com"), ("Leeds", "ann@example.com")]


def test_a_view_does_not_get_round_a_policy(project):
    project.settings(MASKED)
    project.sql("create view marts.open as select city, email from marts.sales")
    project.sql("create view marts.outer_open as select * from marts.open")

    for view in ("open", "outer_open"):
        with pytest.raises(ValueError, match="hidden columns or rows"):
            asked(project, f"select * from marts.{view}", SELLER)
        assert len(asked(project, f"select * from marts.{view}", OWNER)) == 2


def test_a_view_over_open_tables_is_read(project):
    project.settings(MASKED)
    project.sql("create table marts.cities as select 'Leeds' as city")
    project.sql("create view marts.places as select city from marts.cities")

    assert asked(project, "select * from marts.places", SELLER) == [("Leeds",)]


def test_a_table_that_is_not_on_somebodys_list_is_closed(project):
    project.settings("access_policies:\n  - {tables: [marts.cities], users: [ana]}\n")
    project.sql("create table marts.cities as select 'Leeds' as city")
    project.sql("create view marts.places as select city from marts.sales")

    assert asked(project, "select * from marts.cities", SELLER) == [("Leeds",)]
    for hidden in ("sales", "places"):
        with pytest.raises(ValueError, match="hidden"):
            asked(project, f"select * from marts.{hidden}", SELLER)
