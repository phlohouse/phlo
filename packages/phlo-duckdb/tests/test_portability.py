"""Portability check for dbt models moving from DuckDB to Trino."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo_duckdb.portability import check_paths, check_sql


def test_portable_sql_has_no_issues() -> None:
    sql = (
        "SELECT CAST(id AS BIGINT) AS id, lower(name) AS name, count(*) AS n "
        "FROM raw.events WHERE score > 1 GROUP BY 1, 2"
    )
    assert check_sql(sql) == []


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("SELECT id::BIGINT FROM raw.events", ":: casts"),
        ("SELECT * EXCLUDE (name) FROM raw.events", "EXCLUDE"),
        ("SELECT name, count(*) FROM raw.events GROUP BY ALL", "GROUP BY ALL"),
    ],
)
def test_duckdb_only_syntax_is_reported(sql: str, reason: str) -> None:
    issues = check_sql(sql)
    assert any(reason in issue.reason for issue in issues), issues


def test_statements_are_numbered(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "a.sql").write_text("SELECT 1;\nSELECT x::INT FROM t;\n")
    (tmp_path / "models" / "b.sql").write_text("SELECT 1")
    files, issues = check_paths([tmp_path])
    assert files == 2
    assert [(Path(issue.source).name, issue.statement) for issue in issues] == [("a.sql", 2)]


def test_dbt_models_are_checked_as_written() -> None:
    model = """
{{ config(materialized='incremental', unique_key='id', incremental_strategy='merge') }}
{# a comment #}
select id::bigint as id, {{ var('label') }} as label
from {{ ref('stg_events') }}
{% if is_incremental() %}
where id > (select max(id) from {{ this }})
{% endif %}
"""
    issues = check_sql(model)
    assert [issue.reason for issue in issues] == ["uses :: casts; Trino needs CAST(x AS type)"]
    portable = model.replace("id::bigint", "cast(id as bigint)")
    assert check_sql(portable) == []


@pytest.mark.parametrize(
    ("config", "flagged"),
    [
        ("materialized='incremental', unique_key='name'", True),
        ("materialized='incremental', unique_key='name', incremental_strategy='merge'", False),
        ("materialized='incremental'", False),
        ("materialized='table', unique_key='name'", False),
    ],
)
def test_incremental_unique_key_needs_a_strategy_on_trino(config: str, flagged: bool) -> None:
    sql = f"{{{{ config({config}) }}}}\nselect name from {{{{ ref('stg') }}}}"
    reasons = [issue.reason for issue in check_sql(sql)]
    assert any("incremental_strategy='delete+insert'" in reason for reason in reasons) is flagged


def test_engine_lists_its_function_names() -> None:
    from phlo_duckdb.engine import DuckDBEngine

    names = DuckDBEngine().sql_function_names()
    assert {"IF", "DATEDIFF", "STRFTIME"} <= names
