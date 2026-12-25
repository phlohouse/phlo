"""Engine-neutral SQL portability: checking and safe rewrites between dialects."""

from __future__ import annotations

import pytest

from phlo.sql_portability import (
    check_sql,
    dialect_for_adapter,
    port_sql,
    validate_dialect,
)


def test_adapter_names_map_to_dialects() -> None:
    assert dialect_for_adapter("sqlserver") == "tsql"
    assert dialect_for_adapter("Snowflake") == "snowflake"
    assert validate_dialect("trino") == "trino"
    with pytest.raises(ValueError, match="not a SQL dialect"):
        validate_dialect("no-such-engine")


@pytest.mark.parametrize("write", ["trino", "duckdb", "clickhouse"])
def test_plain_sql_runs_everywhere(write: str) -> None:
    sql = "select id, lower(name) as name, count(*) as n from {{ ref('x') }} group by 1, 2"
    assert check_sql(sql, read="snowflake", write=write) == []
    assert port_sql(sql, read="snowflake", write=write).sql is None


def test_snowflake_functions_are_rewritten_for_trino_keeping_jinja() -> None:
    sql = (
        "{{ config(materialized='view') }}\n"
        "select id::int as id, iff(a > 1, 'y', 'n') as flag, nvl(b, 0) as b,\n"
        "  {{ var('label') }} as label\n"
        "from {{ source('shop', 'orders') }}\n"
    )
    issues = check_sql(sql, read="snowflake", write="trino")
    assert any(":: casts" in issue.reason for issue in issues)
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.changed and result.issues == []
    assert result.sql is not None
    assert result.sql.startswith("{{ config(materialized='view') }}\n")
    assert "CAST(id AS INTEGER)" in result.sql
    assert "IF(a > 1, 'y', 'n')" in result.sql
    assert "{{ var('label') }}" in result.sql
    assert "{{ source('shop', 'orders') }}" in result.sql
    assert check_sql(result.sql, read="trino", write="trino") == []


def test_group_by_all_becomes_column_positions_where_the_target_lacks_it() -> None:
    sql = "select region, kind, count(*) as n, sum(x) over () as t from t group by all"
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.sql is not None
    assert "GROUP BY\n  1,\n  2" in result.sql
    # DuckDB has GROUP BY ALL, so nothing changes.
    assert port_sql(sql, read="snowflake", write="duckdb").sql is None


def test_unportable_statements_are_listed_not_rewritten() -> None:
    sql = "select * exclude (secret) from {{ ref('x') }}"
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.sql is None
    assert any("EXCLUDE" in issue.reason for issue in result.issues)


def test_jinja_blocks_are_checked_but_never_rewritten() -> None:
    sql = (
        "select id::int as id from {{ ref('x') }}\n"
        "{% if is_incremental() %} where id > 1 {% endif %}\n"
    )
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.sql is None
    assert any("{% %} blocks" in issue.reason for issue in result.issues)


def test_incremental_strategy_keeps_the_source_adapters_behaviour() -> None:
    sql = (
        "{{ config(materialized='incremental', unique_key='id') }}\n"
        "select id from {{ ref('x') }}\n"
        "{% if is_incremental() %} where id > 1 {% endif %}\n"
    )
    issues = check_sql(sql, read="snowflake", write="trino")
    assert any("incremental_strategy='merge'" in issue.reason for issue in issues)
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.sql == sql.replace(
        "unique_key='id')", "unique_key='id', incremental_strategy='merge')"
    )


def test_statements_the_target_cannot_read_are_reported() -> None:
    issues = check_sql("alter session set timezone = 'UTC'", read="snowflake", write="trino")
    assert [issue.reason for issue in issues] == ["Trino cannot parse it"]


def test_warehouse_database_names_are_reported() -> None:
    issues = check_sql("select * from raw.shop.orders", read="snowflake", write="trino")
    assert any("names a database directly" in issue.reason for issue in issues)


def test_bigquery_sql_is_checked_against_duckdb() -> None:
    sql = "select safe_cast(x as int64) as x from {{ ref('t') }}"
    result = port_sql(sql, read="bigquery", write="duckdb")
    assert result.sql is not None
    assert "TRY_CAST(x AS BIGINT)" in result.sql


def test_functions_the_engine_lists_are_not_reported() -> None:
    sql = "select if(a > 1, 'y', 'n') as flag from t"
    assert check_sql(sql, read="trino", write="duckdb")
    assert check_sql(sql, read="trino", write="duckdb", known={"IF"}) == []


def test_this_reads_as_a_relation() -> None:
    sql = "select max(id) from {{ this }}"
    assert check_sql(sql, read="snowflake", write="trino") == []


@pytest.mark.parametrize("read", ["snowflake", "duckdb"])
def test_date_casts_of_timestamp_text_are_ported_for_trino(read: str) -> None:
    sql = (
        "select cast(ordered_at as date) as d, cast('2026-01-01' as date) as x from {{ ref('o') }}"
    )
    result = port_sql(sql, read=read, write="trino")
    assert result.sql is not None
    assert "CAST(CAST(ordered_at AS TIMESTAMP) AS DATE)" in result.sql
    assert "CAST('2026-01-01' AS DATE)" in result.sql


def test_date_casts_between_lenient_dialects_are_left_alone() -> None:
    assert check_sql("select cast(a as date) from t", read="snowflake", write="duckdb") == []


@pytest.mark.parametrize(
    "sql",
    ["select *, count(*) as n from t group by all", "select t.*, count(*) from t group by all"],
)
def test_group_by_all_with_a_star_is_left_for_a_hand_rewrite(sql: str) -> None:
    result = port_sql(sql, read="duckdb", write="trino")
    assert result.sql is None
    assert any("GROUP BY ALL" in issue.reason for issue in result.issues)


@pytest.mark.parametrize("sql", ["", "  \n\t", "{{ config(materialized='table') }}\n-- only\n"])
def test_empty_or_config_only_sql_has_no_issues(sql: str) -> None:
    assert check_sql(sql, read="snowflake", write="trino") == []
    assert port_sql(sql, read="snowflake", write="trino").issues == []


def test_config_calls_keep_nested_jinja_inside_the_call() -> None:
    from phlo.sql_portability import config_calls

    sql = (
        "{{ config(post_hook=\"delete from {{ ref('log') }}\", materialized='table') }}\n"
        "select 1 from {{ ref('x') }}"
    )
    assert config_calls(sql) == [
        "{{ config(post_hook=\"delete from {{ ref('log') }}\", materialized='table') }}"
    ]
    assert check_sql(sql, read="snowflake", write="trino") == []


def test_inherited_incremental_settings_are_checked_and_ported() -> None:
    inherited = {"materialized": "incremental", "unique_key": True}
    sql = "select id from {{ ref('x') }}"
    issues = check_sql(sql, read="snowflake", write="trino", inherited=inherited)
    assert [issue.reason.split(":")[0] for issue in issues] == [
        "incremental model with unique_key and no incremental_strategy"
    ]
    result = port_sql(sql, read="snowflake", write="trino", inherited=inherited)
    assert result.sql == "{{ config(incremental_strategy='merge') }}\n" + sql
    settled = {**inherited, "incremental_strategy": "append"}
    assert check_sql(sql, read="snowflake", write="trino", inherited=settled) == []


def test_a_file_with_an_opaque_statement_is_not_rewritten() -> None:
    sql = "alter session set timezone = 'UTC';\nselect a::int from t"
    result = port_sql(sql, read="snowflake", write="trino")
    assert result.sql is None
    assert result.issues


def test_a_function_after_a_multiplication_is_still_checked() -> None:
    issues = check_sql("select amount * nvl(rate, 0) as x from t", read="snowflake", write="trino")
    assert issues
    assert port_sql("select * exclude (a) from t", read="duckdb", write="duckdb").issues == []


def test_hooks_in_config_calls_are_checked() -> None:
    sql = "{{ config(pre_hook=[\"alter session set timezone = 'UTC'\"]) }}\nselect 1"
    issues = check_sql(sql, read="snowflake", write="trino", source="m.sql")
    assert [issue.source for issue in issues] == ["m.sql (pre_hook)"]
    result = port_sql(sql, read="snowflake", write="trino", source="m.sql")
    assert result.sql is None and [issue.source for issue in result.issues] == ["m.sql (pre_hook)"]


def test_an_empty_config_call_gets_a_valid_strategy() -> None:
    inherited = {"materialized": "incremental", "unique_key": True}
    result = port_sql(
        "{{ config() }}\nselect 1", read="snowflake", write="trino", inherited=inherited
    )
    assert result.sql == "{{ config(incremental_strategy='merge') }}\nselect 1"


def test_strategy_advice_names_only_strategies_the_target_has() -> None:
    sql = "{{ config(materialized='incremental', unique_key='id') }}\nselect 1 as id"
    [issue] = check_sql(sql, read="clickhouse", write="trino")
    assert "Trino has no legacy" in issue.reason and "merge" in issue.reason
    explicit = (
        "{{ config(materialized='incremental', unique_key='id', "
        "incremental_strategy='legacy') }}\nselect 1 as id"
    )
    [issue] = check_sql(explicit, read="clickhouse", write="trino")
    assert "does not exist on Trino" in issue.reason
    assert port_sql(explicit, read="clickhouse", write="trino").issues == [issue]


def test_whitespace_control_delimiters_are_jinja_too() -> None:
    from phlo.sql_portability import config_calls

    sql = "{{- config(materialized='table') -}}\nselect id from {{- ref('x') -}}"
    assert config_calls(sql) == ["{{- config(materialized='table') -}}"]
    assert check_sql(sql, read="snowflake", write="trino") == []
    inherited = {"materialized": "incremental", "unique_key": True}
    result = port_sql(
        "{{- config(alias='y') -}}\nselect 1", read="snowflake", write="trino", inherited=inherited
    )
    assert result.sql == "{{- config(alias='y', incremental_strategy='merge') -}}\nselect 1"


def test_an_inherited_unsupported_strategy_without_config_is_left_for_a_hand_edit() -> None:
    inherited = {
        "materialized": "incremental",
        "unique_key": True,
        "incremental_strategy": "insert_overwrite",
    }
    result = port_sql("select 1 as id", read="snowflake", write="trino", inherited=inherited)
    assert result.sql is None
    assert "does not exist on Trino" in result.issues[0].reason


def test_hooks_written_as_sql_entries_in_config_are_checked() -> None:
    sql = (
        "{{ config(pre_hook=[{'sql': \"alter session set timezone = 'UTC'\", "
        "'transaction': true}]) }}\nselect 1"
    )
    issues = check_sql(sql, read="snowflake", write="trino", source="m.sql")
    assert [issue.source for issue in issues] == ["m.sql (pre_hook)"]


def test_left_and_right_calls_are_reported_for_trino() -> None:
    """Both are reserved words there, so the model would not even parse."""
    [issue] = check_sql("select left(a, 1) as b from t", read="duckdb", write="trino")
    assert "calls LEFT" in issue.reason
    assert issue.target_reading == "SELECT SUBSTR(a, 1, 1) AS b FROM t"
    joined = "select t.a from t left join (select 1 as a) as u on t.a = u.a"
    assert check_sql(joined, read="duckdb", write="trino") == []


def test_a_timestamp_column_without_precision_is_reported_for_trino() -> None:
    """timestamp(3) loses microseconds and Iceberg refuses to store it."""
    sql = "select cast(a as timestamp) as seen from t"
    issues = check_sql(sql, read="duckdb", write="trino")
    assert "TIMESTAMP(6)" in issues[0].reason
    ported = port_sql(sql, read="duckdb", write="trino").sql
    assert ported is not None and "CAST(a AS TIMESTAMP(6)) AS seen" in ported
    # Values that are not stored keep whatever precision they have.
    for clean in (
        "select cast(a as timestamp(6)) as seen from t",
        "select a from t where a > cast(b as timestamp)",
        "select timestamp '2024-01-01 00:00:00' as seen",
    ):
        assert check_sql(clean, read="duckdb", write="trino") == []


@pytest.mark.parametrize(
    "sql",
    [
        "select substr(name, 1, 1) || '.' from t",
        "select first || ' ' || last from t",
        "select cast(date_trunc('day', ordered_at) as date) as day from t",
    ],
)
def test_sql_that_only_lacks_casts_is_something_to_look_at_not_a_problem(sql: str) -> None:
    (issue,) = check_sql(sql, read="duckdb", write="trino")
    assert not issue.certain
    assert "columns already have the types Trino needs" in issue.reason
    assert issue.target_reading


@pytest.mark.parametrize(
    "sql",
    [
        "select a // 2 from t",
        "select a / 2 from t",  # Trino drops the fraction of whole numbers.
        "select strftime(at, '%Y') || 'x' from t",
        "select concat(a, 'x') from t",  # DuckDB reads NULL as ''.
        "select list_value(a) from t",
    ],
)
def test_sql_whose_meaning_differs_is_a_problem(sql: str) -> None:
    assert [issue.certain for issue in check_sql(sql, read="duckdb", write="trino")] == [True]


def test_dividing_whole_numbers_on_the_way_back_is_something_to_look_at() -> None:
    (issue,) = check_sql("select a / 2 from t", read="trino", write="duckdb")
    assert not issue.certain
    assert "drops the fraction" in issue.reason
    for sql in ("select a / 2.0 from t", "select cast(a as double) / b from t"):
        assert check_sql(sql, read="trino", write="duckdb") == []


@pytest.mark.parametrize(
    ("read", "write", "call"),
    [
        ("trino", "duckdb", "substr(a, 1, 2)"),
        ("trino", "duckdb", "max_by(a, b)"),
        ("trino", "duckdb", "split(a, ',')"),
        ("duckdb", "trino", "substring(a, 1, 2)"),
        ("duckdb", "trino", "mod(a, b)"),
        ("duckdb", "trino", "ceiling(a)"),
    ],
)
def test_a_function_both_engines_have_is_not_reported(read: str, write: str, call: str) -> None:
    assert check_sql(f"select {call} as x from t", read=read, write=write) == []


def test_a_name_that_only_one_engine_has_to_quote_is_no_issue() -> None:
    sql = "select country from default.orders"
    assert check_sql(sql, read="duckdb", write="trino") == []
    assert check_sql(sql, read="trino", write="duckdb") == []


def test_what_is_in_a_jinja_comment_stays_there() -> None:
    sql = "{# old: {{ ref('gone') }} {{ config(alias='x') }} #}\nselect nvl(a, 0) as a from t\n"

    ported = port_sql(sql, read="snowflake", write="trino").sql

    assert ported is not None
    assert "{# old: {{ ref('gone') }} {{ config(alias='x') }} #}" in ported
    assert ported.count("{{") == 2


def test_a_quote_in_a_string_runs_on_an_engine_that_only_doubles_quotes() -> None:
    assert check_sql("select 'it''s' as a", read="snowflake", write="duckdb") == []

    escaped = port_sql("select 'it\\'s' as a", read="snowflake", write="duckdb")

    assert escaped.sql is not None and "'it''s'" in escaped.sql
