"""A rewritten query gives what the engine would give if it knew the functions itself."""

from __future__ import annotations

import asyncio
from typing import Any

import duckdb
import pytest
import sqlglot

from phlo.ai_functions.calls import Asked, has_call, mentions_a_function
from phlo.ai_functions.rewrite import put_in_answers
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryRejected


def _classify(text: str | None, groups: list[str]) -> str | None:
    return groups[len(text) % len(groups)] if text and text.strip() else None


def _filter(text: str | None, question: str) -> bool | None:
    return question in text if text and text.strip() else None


def _extract(text: str | None, what: str) -> str | None:
    found = (text or "").partition(what)[2].split()
    return found[0] if found else None


def _complete(text: str | None) -> str | None:
    return text.upper() if text and text.strip() else None


async def _answer(asked: Asked, texts: list[str]) -> dict[str, str | None]:
    options = asked.options
    if asked.function == "ai_classify":
        return {text: _classify(text, list(options)) for text in texts}
    if asked.function == "ai_filter":
        return {text: "true" if _filter(text, options[0]) else "false" for text in texts}
    if asked.function == "ai_extract":
        return {text: _extract(text, options[0]) for text in texts}
    return {text: _complete(text) for text in texts}


@pytest.fixture(scope="module")
def lake():
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE reviews AS SELECT * FROM (VALUES
          (1, 'the box was late', 1, 'Leeds'), (2, 'it''s broken', 2, 'York'),
          (3, 'the box was late', 1, 'York'), (4, NULL, 5, 'Leeds'), (5, 'é lovely', 5, 'Leeds'),
          (6, ' ', 3, 'York'), (7, 'late late LATE', 4, 'Hull'), (8, 'order 77 was fine', 5, NULL)
        ) AS t(id, body, stars, city);
        CREATE TABLE shops AS SELECT * FROM (VALUES ('Leeds', 'north end'), ('York', 'old town'))
        AS t(city, about);
        """
    )
    text, words = duckdb.sqltype("VARCHAR"), duckdb.sqltype("VARCHAR[]")
    udf: dict[str, Any] = {"null_handling": "special"}
    con.create_function("ai_classify", _classify, [text, words], text, **udf)
    con.create_function("ai_filter", _filter, [text, text], duckdb.sqltype("BOOLEAN"), **udf)
    con.create_function("ai_extract", _extract, [text, text], text, **udf)
    con.create_function("ai_complete", _complete, [text], text, **udf)
    return con


def _rewritten(lake, sql: str, seen: list[list[str]] | None = None) -> str:
    async def fetch(texts: str, limit: int) -> dict[str, Any]:
        assert not has_call(sqlglot.parse_one(texts, read="duckdb"))
        cursor = lake.execute(texts)
        names = [column[0] for column in cursor.description]
        rows = cursor.fetchall()
        return {
            "columns": names,
            "rows": [dict(zip(names, row, strict=True)) for row in rows[:limit]],
            "has_more": len(rows) > limit,
        }

    async def answer(asked: Asked, texts: list[str]) -> dict[str, str | None]:
        if seen is not None:
            seen.append(sorted(texts))
        return await _answer(asked, texts)

    return asyncio.run(put_in_answers(sql, dialect="duckdb", fetch=fetch, answer=answer))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id, ai_classify(body, ['a', 'b', 'c']) AS topic FROM reviews ORDER BY id",
        "SELECT ai_classify(body, ['a', 'b']) AS t, count(*) FROM reviews WHERE stars < 3 "
        "GROUP BY 1 ORDER BY 1",
        "SELECT ai_classify(body, ['a', 'b']) AS t, count(*) AS n FROM reviews GROUP BY t ORDER BY t",
        "SELECT upper(ai_classify(body, ['a', 'A'])) AS t, count(*) AS n FROM reviews GROUP BY 1 "
        "ORDER BY 1",
        "SELECT upper(ai_classify(body, ['a', 'b'])) AS t, count(*) AS n FROM reviews "
        "GROUP BY upper(ai_classify(body, ['a', 'b'])) ORDER BY 1",
        "SELECT *, ai_extract(body, 'order') AS number FROM reviews ORDER BY id",
        "SELECT r.*, ai_extract(r.body, 'order') AS number FROM reviews AS r ORDER BY id",
        "SELECT * FROM reviews WHERE ai_filter(body, 'late') ORDER BY id",
        "SELECT id FROM reviews WHERE NOT ai_filter(body, 'late') AND stars > 1 ORDER BY id",
        "SELECT id FROM reviews WHERE ai_filter(body, 'late') OR ai_filter(city, 'Y') ORDER BY id",
        "SELECT id, ai_classify(body, ['a', 'b']) AS t FROM reviews "
        "WHERE ai_filter(body, 'late') AND ai_classify(body, ['a', 'b']) = 'a' ORDER BY id",
        "SELECT city, body, ai_classify(body, ['a', 'b']) AS t, count(*) AS n FROM reviews "
        "GROUP BY city, body ORDER BY ALL",
        "SELECT body, ai_classify(body, ['a', 'b']) AS t, count(*) AS n FROM reviews "
        "GROUP BY 1 ORDER BY ALL",
        "SELECT city, sum(CASE WHEN ai_filter(body, 'late') THEN 1 ELSE 0 END) AS late "
        "FROM reviews GROUP BY city ORDER BY city",
        "SELECT city, count(*) FILTER (WHERE ai_filter(body, 'late')) AS late FROM reviews "
        "GROUP BY city ORDER BY city",
        "SELECT city, ai_complete(string_agg(body, '; ' ORDER BY id)) AS said, count(*) AS n "
        "FROM reviews WHERE stars < 5 GROUP BY city HAVING count(*) > 0 ORDER BY city LIMIT 2",
        "SELECT city AS place, ai_complete(string_agg(body, '; ' ORDER BY id)) FROM reviews "
        "GROUP BY place ORDER BY 1",
        "SELECT ai_classify(body, ['a', 'b']) AS t, ai_complete(string_agg(city, ',' ORDER BY id)) "
        "AS c FROM reviews GROUP BY t ORDER BY t",
        "SELECT ai_complete(max(body)) AS m FROM reviews",
        "SELECT ai_complete('hello ' || 'you') AS words",
        "WITH bad AS (SELECT * FROM reviews WHERE stars < 5), t AS (SELECT id, "
        "ai_classify(body, ['a', 'b']) AS topic FROM bad) SELECT topic, count(*) FROM t "
        "GROUP BY topic ORDER BY topic",
        "WITH t AS (SELECT id, ai_classify(body, ['a', 'b']) AS topic FROM reviews) "
        "SELECT id, ai_complete(topic) AS again FROM t WHERE topic = 'a' ORDER BY id",
        "SELECT id, ai_complete(ai_extract(body, 'was')) AS x FROM reviews ORDER BY id",
        "SELECT r.id, ai_complete(s.about) AS x FROM reviews r LEFT JOIN shops s USING (city) "
        "ORDER BY 1",
        "SELECT r.id, ai_complete(s.about) AS x FROM reviews r, shops s WHERE r.city = s.city "
        "ORDER BY 1",
        "SELECT id, n, ai_complete(body) AS x FROM reviews r, unnest([1, r.stars]) AS u(n) "
        "ORDER BY 1, 2",
        "SELECT id FROM reviews WHERE id IN (SELECT id FROM reviews WHERE ai_filter(body, 'late')) "
        "ORDER BY id",
        "SELECT ai_complete(city) AS x FROM shops UNION ALL SELECT ai_complete(body) FROM reviews "
        "ORDER BY x",
        "SELECT DISTINCT ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY t",
        "SELECT id FROM reviews ORDER BY ai_classify(body, ['a', 'b']), id",
        "SELECT id, ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY t, id LIMIT 3",
        "SELECT id, ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY id LIMIT 3",
        "SELECT id, ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY id DESC LIMIT 2 "
        "OFFSET 2",
        "SELECT *, ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY id LIMIT 3",
        "SELECT id AS n, ai_classify(body, ['a', 'b']) AS t FROM reviews ORDER BY n LIMIT 3",
        "SELECT stars, ai_filter(CAST(stars AS VARCHAR), '5') AS five FROM reviews ORDER BY 1",
        "SELECT id, row_number() OVER (ORDER BY ai_classify(body, ['a', 'b']), id) AS n "
        "FROM reviews ORDER BY id",
        "SELECT id FROM reviews QUALIFY row_number() OVER "
        "(PARTITION BY ai_classify(body, ['a', 'b']) ORDER BY id) = 1 ORDER BY id",
        "SELECT ai_classify(body, ['a', 'b']) AS t, count(*) AS n FROM reviews GROUP BY 1 "
        "HAVING ai_classify(body, ['a', 'b']) = 'a'",
        # One name for a column of the table and one of the result.
        "SELECT city, ai_classify(body, ['a', 'b']) AS body, count(*) FROM reviews "
        "GROUP BY city, body ORDER BY 1, 2, 3",
        # A field of a column looks like a column of a table.
        "SELECT id, ai_complete(row.body) AS c FROM (SELECT id, {'body': body} AS row FROM reviews) "
        "ORDER BY id",
        "SELECT id, ai_complete(body) AS c, chance >= 0 FROM "
        "(SELECT *, random() AS chance FROM reviews) ORDER BY id",
    ],
)
def test_the_rewritten_query_gives_the_same_rows(lake, sql):
    rewritten = _rewritten(lake, sql)
    assert not has_call(sqlglot.parse_one(rewritten, read="duckdb"))
    assert lake.execute(rewritten).fetchall() == lake.execute(sql).fetchall()


def _texts_asked(lake, sql: str) -> list[list[str]]:
    seen: list[list[str]] = []
    _rewritten(lake, sql, seen)
    return seen


def test_each_different_text_is_asked_about_once(lake):
    sql = (
        "SELECT ai_classify(body, ['a', 'b']) AS t, upper(ai_classify(body, ['a', 'b'])) AS u "
        "FROM reviews WHERE stars = 1"
    )
    assert _texts_asked(lake, sql) == [["the box was late"]]


def test_a_limit_leaves_the_other_rows_out(lake):
    sql = "SELECT *, ai_complete(body) AS x FROM reviews ORDER BY id DESC LIMIT 1 OFFSET 1"
    assert _texts_asked(lake, sql) == [["late late LATE", "order 77 was fine"]]


def test_a_limit_without_an_order_only_shows_rows_that_were_asked_about(lake):
    rewritten = _rewritten(lake, "SELECT id, ai_complete(body) AS x FROM reviews LIMIT 3")
    rows = lake.execute(rewritten).fetchall()
    bodies = dict(lake.execute("SELECT id, body FROM reviews").fetchall())
    assert [x for _, x in rows] == [_complete(bodies[row]) for row, _ in rows]


@pytest.mark.parametrize(
    ("inner", "ordered"),
    [
        ("SELECT id, body FROM reviews LIMIT 3", "ORDER BY 1, 2"),
        ("SELECT * FROM reviews ORDER BY stars LIMIT 3", "ORDER BY stars, 1, 2, 3, 4"),
        ("SELECT r.* FROM reviews AS r LIMIT 3", "ORDER BY 1, 2, 3, 4"),
        ("SELECT id, body FROM reviews UNION ALL SELECT 9, 'x' LIMIT 3", "ORDER BY 1, 2"),
        ("SELECT id, body FROM (SELECT * FROM reviews LIMIT 5) LIMIT 3", "ORDER BY 1, 2, 3, 4"),
        ("SELECT id, body FROM reviews ORDER BY ALL LIMIT 3", "ORDER BY ALL LIMIT"),
    ],
)
def test_a_limit_inside_the_query_takes_the_same_rows_both_times(lake, inner, ordered):
    seen: list[list[str]] = []
    for sql in (
        f"SELECT ai_complete(body) AS x FROM ({inner}) AS r",
        f"WITH r AS ({inner}) SELECT ai_complete(body) AS x FROM r",
        f"WITH r AS ({inner}), s AS (SELECT * FROM r) SELECT ai_complete(body) AS x FROM s",
    ):
        rewritten = _rewritten(lake, sql, seen)
        assert ordered in rewritten.replace(" NULLS LAST", "").replace(" NULLS FIRST", "")
        assert lake.execute(rewritten).fetchall()


def test_an_order_that_an_engine_refuses_is_left_out(lake):
    """Such as one by a map on Trino. What the query says itself still holds."""
    refused: list[str] = []

    async def fetch(texts: str, _limit: int) -> dict[str, Any]:
        if "ORDER BY 1" in texts:
            refused.append(texts)
            raise ReadOnlyQueryRejected("a map has no order")
        names = [column[0] for column in lake.execute(texts).description]
        rows = [dict(zip(names, row, strict=True)) for row in lake.fetchall()]
        return {"columns": names, "rows": rows, "has_more": False}

    sql = "SELECT ai_complete(body) AS x FROM (SELECT body FROM reviews LIMIT 3) AS r"
    done = asyncio.run(put_in_answers(sql, dialect="duckdb", fetch=fetch, answer=_answer))
    assert len(refused) == 1
    assert "ORDER BY" not in done


def test_plain_conditions_and_the_first_function_narrow_the_second(lake):
    sql = "SELECT ai_complete(body) AS x FROM reviews WHERE stars > 1 AND ai_filter(body, 'late')"
    first, second = _texts_asked(lake, sql)
    assert "the box was late" not in first
    assert second == ["late late LATE"]


def test_blank_and_missing_texts_are_not_asked_about(lake):
    assert _texts_asked(lake, "SELECT ai_complete(body) AS x FROM reviews WHERE id IN (4, 6)") == []


def test_insert_and_create_table_take_answers(lake):
    lake.execute("CREATE OR REPLACE TABLE kept (id INT, x VARCHAR)")
    lake.execute(
        _rewritten(lake, "INSERT INTO kept SELECT id, ai_complete(body) FROM reviews WHERE id = 2")
    )
    assert lake.execute("SELECT * FROM kept").fetchall() == [(2, "IT'S BROKEN")]
    lake.execute(
        _rewritten(
            lake,
            "CREATE OR REPLACE TABLE made AS WITH r AS (SELECT * FROM reviews WHERE id = 5) "
            "SELECT id, ai_complete(body) FROM r",
        )
    )
    assert lake.execute("SELECT id, ai_complete FROM made").fetchall() == [(5, "É LOVELY")]


def test_answers_never_take_the_place_of_a_table_of_the_query(lake):
    lake.execute("CREATE TABLE phlo_answers_1 AS SELECT 'mine' AS phlo_answer")
    sql = (
        "WITH Phlo_Answers_2 AS (SELECT 'too' AS x) SELECT p.phlo_answer, x, ai_complete(body) AS y "
        "FROM reviews, phlo_answers_1 AS p, phlo_answers_2 WHERE id = 5"
    )
    assert lake.execute(_rewritten(lake, sql)).fetchall() == [("mine", "too", "É LOVELY")]


@pytest.mark.parametrize(
    ("sql", "calls"),
    [
        ("select AI_Filter (body, 'late?') from reviews", True),
        ("select 'it''s', ai_filter(body, 'late?') from reviews", True),
        (r"select 'it\'s', ai_filter(body, 'late?') from reviews", True),
        ("{{ config(x='y') }} select ai_filter(body, 'late?') from {{ ref('reviews') }}", True),
        ("select ai_filter(body, 'late?) from reviews", True),
        ("select 'ai_filter(body)' as note from reviews -- ai_filter(body, 'late?')", False),
        ("select ai_filter from reviews", False),
        ("select ai.ai.ai_classify(body, array['a', 'b']) from reviews", False),
    ],
)
def test_only_a_call_counts_as_one(sql, calls):
    assert mentions_a_function(sql) is calls


def test_other_sql_stays_as_it_was_written(lake):
    sql = "select  'ai_filter(x, y)'  from reviews -- ai_classify(body, ['a'])"
    assert _rewritten(lake, sql) == sql


@pytest.mark.parametrize(
    ("sql", "says"),
    [
        ("SELECT ai_classify(body, ['a']) FROM reviews", "from 2 to 200 different groups"),
        ("SELECT ai_classify(body, city) FROM reviews", "list of words in quotes"),
        ("SELECT ai_filter(body, city) FROM reviews", "same for every row"),
        ("SELECT ai_filter(body) FROM reviews", "Write ai_filter as"),
        ("SELECT ai_complete(body, 'x') FROM reviews", "Write ai_complete as"),
        (
            "SELECT 1 FROM reviews r JOIN shops s ON ai_filter(r.body, 'x')",
            "do not work in a join's ON",
        ),
        (
            "SELECT 1 FROM shops s WHERE EXISTS (SELECT 1 FROM reviews r WHERE r.city = s.city "
            "AND ai_filter(r.body, 'x'))",
            "uses s.city of the query around it",
        ),
        (
            "SELECT ai_complete(lag(body) OVER (ORDER BY id)) FROM reviews",
            "cannot hold a window function",
        ),
        (
            "SELECT 'x' || ai_complete(string_agg(body, ',')) FROM reviews",
            "has to be a column of its own",
        ),
        (
            "WITH RECURSIVE t AS (SELECT 'a' AS x UNION ALL SELECT ai_complete(x) FROM t) "
            "SELECT * FROM t",
            "recursive part",
        ),
        ("UPDATE reviews SET city = ai_complete(body)", "INSERT and CREATE TABLE"),
        ("CREATE VIEW v AS SELECT ai_complete(body) AS x FROM reviews", "INSERT and CREATE TABLE"),
        ("INSERT INTO shops VALUES (ai_complete('a'), 'b')", "INSERT and CREATE TABLE"),
        *(
            (query, "ORDER BY random")
            for query in (
                "SELECT ai_complete(body) FROM reviews USING SAMPLE 2 ROWS",
                "SELECT ai_complete(body) FROM reviews TABLESAMPLE 50%",
                "SELECT ai_complete(body) FROM (SELECT * FROM reviews USING SAMPLE 2 ROWS)",
                "SELECT ai_complete(body) FROM reviews WHERE random() < 0.5",
                "WITH s AS (SELECT * FROM reviews ORDER BY random() LIMIT 2) "
                "SELECT ai_complete(body) FROM s",
            )
        ),
    ],
)
def test_what_phlo_cannot_follow_is_refused_with_a_way_out(lake, sql, says):
    with pytest.raises(ReadOnlyQueryInvalid, match=says):
        _rewritten(lake, sql)


def test_a_sample_of_rows_that_a_limit_takes_has_all_its_answers(lake):
    sql = "SELECT body, ai_complete(body) FROM reviews ORDER BY random() LIMIT 3"
    for _ in range(5):
        rows = lake.execute(_rewritten(lake, sql)).fetchall()
        assert len(rows) == 3
        assert all(answer == _complete(text) for text, answer in rows)
