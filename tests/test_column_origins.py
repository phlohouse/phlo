"""The SQL of a model says which columns its own are made from, under whatever name."""

from __future__ import annotations

import pytest

from phlo.column_origins import CannotFollow, ModelQuery, Through, made_from


def _made(sql: str, dialect: str = "duckdb", **more):
    return made_from(ModelQuery("gold.it", (sql,), dialect, **more))


def _origins(sql: str, dialect: str = "duckdb", **more) -> dict[str, set[str]]:
    return {
        column: {f"{one.table}.{one.column}" for one in origins}
        for column, origins in _made(sql, dialect, **more).columns.items()
    }


@pytest.mark.parametrize(
    ("sql", "origins"),
    [
        ("select email as contact from s.c", {"contact": {"s.c.email"}}),
        ('select "E Mail" as contact from S.C', {"contact": {"s.c.e mail"}}),
        (
            "select lower(first) || ' ' || last as who from s.c",
            {"who": {"s.c.first", "s.c.last"}},
        ),
        # What a condition looks at can be told from what it gives.
        (
            "select case when email like '%x' then 1 end as known from s.c",
            {"known": {"s.c.email"}},
        ),
        # A count and a test for null say nothing of a value.
        ("select count(email) as n, email is null as e from s.c", {"n": set(), "e": set()}),
        (
            "select sum(x) over (partition by email order by day) as total from s.c",
            {"total": {"s.c.x"}},
        ),
        # Through CTEs, also with names of their own, and a later one of the same select.
        (
            "with a(one, two) as (select id, email from s.c), b as (select * from a) "
            "select two as mail, upper(mail) as loud from b",
            {"mail": {"s.c.email"}, "loud": {"s.c.email"}},
        ),
        (
            "with recursive r as (select id, boss, email from s.e union all "
            "select e.id, r.boss, r.email from s.e join r on e.boss = r.id) "
            "select email as of_boss from r",
            {"of_boss": {"s.e.email"}},
        ),
        # A union goes by position.
        (
            "select id, a from s.c union all select id, mail from s.d",
            {"id": {"s.c.id", "s.d.id"}, "a": {"s.c.a", "s.d.mail"}},
        ),
        # A subquery in the list, and a whole row as one value.
        (
            "select (select max(email) from s.q where q.id = c.id) as last from s.c",
            {"last": {"s.q.email"}},
        ),
        ("select to_json(c) as j from s.c as c", {"j": {"s.c.*", "s.c.c"}}),
        (
            "select list_transform(emails, x -> upper(x)) as up from s.c",
            {"up": {"s.c.emails"}},
        ),
        # Without a table's name in front it can be from either.
        (
            "select email from s.c join s.o using (id)",
            {"email": {"s.c.email", "s.o.email"}},
        ),
    ],
)
def test_a_column_goes_back_to_those_it_is_made_from(sql: str, origins: dict) -> None:
    assert _origins(sql) == origins


def test_engines_write_it_in_their_own_way() -> None:
    assert _origins("select t.v as mail from s.c cross join unnest(emails) as t(v)", "trino") == {
        "mail": {"s.c.emails"}
    }
    assert _origins(
        "select c.contact[1] as first_one, c.address.city as city from s.c as c", "trino"
    ) == {"first_one": {"s.c.contact"}, "city": {"s.c.address"}}


def test_a_star_takes_every_column_along() -> None:
    assert _made("select * from s.c").through == (Through("s.c"),)
    left_out = _made("select * exclude (email), md5(email) as hash from s.c")
    assert left_out.through == (Through("s.c", frozenset({"email"})),)
    assert _origins("select * rename (email as m) from s.c") == {"m": {"s.c.email"}}
    joined = _made(
        "with a as (select * from s.c) select a.*, o.total from a join s.o as o using (id)"
    )
    assert joined.through == (Through("s.c"),)
    assert {one.table for one in joined.columns["total"]} == {"s.o"}


def test_sql_that_differs_from_run_to_run_counts_as_all_of_it() -> None:
    query = ModelQuery("gold.it", ("select a as x from s.c", "select b as x from s.c"), "duckdb")
    assert {one.column for one in made_from(query).columns["x"]} == {"a", "b"}


def test_a_model_is_read_by_the_name_that_its_tool_gives_it() -> None:
    assert _origins("select email as m from customers", names={"customers": "silver.people"}) == {
        "m": {"silver.people.email"}
    }


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("select * from (select email from s.c) pivot (count(*) for email in ('a'))", "PIVOT"),
        ("select * from s.c union all select id, mail from s.d", "does not all name"),
        ("insert into x select 1", "not one query"),
        ("select from where", "cannot read"),
    ],
)
def test_it_says_so_when_it_cannot_follow(sql: str, why: str) -> None:
    with pytest.raises(CannotFollow, match=why):
        _made(sql)


def test_the_tool_can_say_that_there_is_no_sql() -> None:
    with pytest.raises(CannotFollow, match="written in Python"):
        made_from(ModelQuery("gold.it", (), "duckdb", why="it is written in Python"))
