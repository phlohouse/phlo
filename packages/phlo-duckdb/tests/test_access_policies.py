"""DuckDB applies access_policies masks and row filters on the read-only path and previews."""

from __future__ import annotations

import asyncio
import json
import shutil
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryUnavailable,
)
from phlo.security.labelled import parse_access_policies
from phlo.security.reader import Reader, current_reader, reading_as

from phlo_duckdb import access_policies, engine
from phlo_duckdb.access_policies import (
    DuckDBAccessPolicyEnforcer,
    LakeLayout,
    apply_access_policies,
    check_duckdb_sql,
)
from phlo_duckdb.plugin import DuckDBResourceProvider
from phlo_duckdb.read_only import DuckDBReadOnlyQuery

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.capabilities.interfaces import EngineAttachment

QUERY = DuckDBReadOnlyQuery()
POLICY: dict[str, Any] = {
    "table": "sales.customers",
    "users": ["analyst"],
    "column_masks": {"email": "'***'", "name": "left(name, 1) || '.'"},
    "row_filter": "region = 'EU'",
}


@pytest.fixture(scope="session")
def _lake_template(tmp_path_factory: pytest.TempPathFactory, _attachment_template: Path) -> Path:
    """Build the access-policy DuckDB fixture once per session from the base attachment."""
    template = tmp_path_factory.mktemp("duckdb-access-policies") / "lake.duckdb"
    shutil.copy2(_attachment_template, template)
    with duckdb.connect(str(template)) as conn:
        conn.execute("CREATE SCHEMA sales")
        conn.execute(
            "CREATE TABLE sales.customers (id INTEGER, name VARCHAR, email VARCHAR, region VARCHAR)"
        )
        conn.execute(
            "INSERT INTO sales.customers VALUES "
            "(1, 'Ada', 'ada@x.eu', 'EU'), (2, 'Bob', 'bob@x.us', 'US'), (3, 'Cy', 'cy@x.eu', 'EU')"
        )
        conn.execute("CREATE TABLE main.customers (id INTEGER, email VARCHAR)")
        conn.execute("INSERT INTO main.customers VALUES (9, 'main@x')")
        conn.execute("CREATE VIEW sales.eu_emails AS SELECT id, email FROM customers")
        conn.execute("CREATE VIEW main.nested AS SELECT * FROM sales.eu_emails")
        conn.execute("CREATE VIEW main.plain AS SELECT id FROM raw.events")
    return template


@pytest.fixture
def lake(
    attachment: EngineAttachment, _lake_template: Path, monkeypatch: pytest.MonkeyPatch
) -> EngineAttachment:
    shutil.copy2(_lake_template, attachment.path)
    _policies(monkeypatch, [POLICY])
    return attachment


def _policies(monkeypatch: pytest.MonkeyPatch, entries: list[dict[str, Any]] | None) -> None:
    config = {} if entries is None else {"access_policies": entries}
    monkeypatch.setattr(
        access_policies,
        "configured_policies",
        lambda: _for_reader(config),
    )


def _for_reader(config: dict[str, Any]):
    policies = _parse(config)
    return policies.for_reader(current_reader()) if policies is not None else None


def _parse(config: dict[str, Any]):
    policies = parse_access_policies(config)
    if policies is not None:
        check_duckdb_sql(policies)
    return policies


def _run(sql: str) -> list[dict[str, Any]]:
    scope = QUERY.scope("dev", "main")
    result = asyncio.run(
        QUERY.run(
            QUERY.validate(sql, scope),
            scope=scope,
            limit=50,
            budget=ReadOnlyQueryBudget(rows=50, seconds=10, response_bytes=1_000_000),
        )
    )
    return result["rows"]


MASKED = [
    {"id": 1, "name": "A.", "email": "***", "region": "EU"},
    {"id": 3, "name": "C.", "email": "***", "region": "EU"},
]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.customers ORDER BY id",
        "SELECT * FROM lake.sales.customers ORDER BY id",
        'SELECT * FROM "SALES"."Customers" ORDER BY id',
        "FROM sales.customers ORDER BY id",
        "SELECT c.* FROM sales.customers AS c ORDER BY c.id",
        "SELECT * FROM (SELECT * FROM sales.customers) ORDER BY id",
        "WITH x AS (SELECT * FROM sales.customers) SELECT * FROM x ORDER BY id",
    ],
)
def test_every_spelling_of_a_protected_table_is_masked(lake: EngineAttachment, sql: str) -> None:
    assert _run(sql) == MASKED


def test_filters_see_raw_values_and_aggregates_see_masked_rows(lake: EngineAttachment) -> None:
    assert _run("SELECT count(*) AS n FROM sales.customers") == [{"n": 2}]
    assert _run("SELECT max(email) AS e FROM sales.customers") == [{"e": "***"}]
    assert _run("SELECT id FROM sales.customers WHERE email = 'bob@x.us'") == []


def test_views_over_protected_tables_are_masked(lake: EngineAttachment) -> None:
    expected = [{"id": 1, "email": "***"}, {"id": 3, "email": "***"}]
    assert _run("SELECT * FROM sales.eu_emails ORDER BY id") == expected
    assert _run("SELECT * FROM nested ORDER BY id") == expected
    assert _run("SELECT * FROM plain ORDER BY id") == [{"id": 1}, {"id": 2}, {"id": 3}]


@pytest.mark.parametrize(
    "sql",
    [
        "WITH nested AS (SELECT * FROM nested) SELECT * FROM nested ORDER BY id",
        "WITH a AS (SELECT * FROM nested), nested AS (SELECT 1) SELECT * FROM a ORDER BY id",
        "WITH RECURSIVE nested AS (SELECT * FROM nested) SELECT * FROM nested ORDER BY id",
        "WITH RECURSIVE nested AS (SELECT * FROM nested UNION SELECT * FROM nested WHERE false) "
        "SELECT * FROM nested ORDER BY id",
    ],
)
def test_a_with_that_shares_the_name_of_a_view_reads_it_masked(
    lake: EngineAttachment, sql: str
) -> None:
    assert _run(sql) == [{"id": 1, "email": "***"}, {"id": 3, "email": "***"}]


def test_a_column_can_be_called_by_its_schema_and_table(lake: EngineAttachment) -> None:
    sql = (
        "SELECT sales.customers.id, lake.sales.customers.email FROM lake.sales.customers "
        "ORDER BY sales.customers.id"
    )
    assert _run(sql) == [{"id": 1, "email": "***"}, {"id": 3, "email": "***"}]


def test_a_column_can_name_the_schema_that_its_table_leaves_out(lake: EngineAttachment) -> None:
    with duckdb.connect(lake.path) as conn:
        conn.execute(
            "CREATE VIEW sales.called AS SELECT sales.customers.id, sales.customers.email "
            "FROM customers"
        )
    expected = [{"id": 1, "email": "***"}, {"id": 3, "email": "***"}]
    assert _run("SELECT * FROM sales.called ORDER BY id") == expected


def test_a_view_that_renames_a_protected_tables_columns_is_refused(
    lake: EngineAttachment,
) -> None:
    with duckdb.connect(lake.path) as conn:
        conn.execute("CREATE VIEW sales.renamed(a, b) AS SELECT id, email FROM sales.customers")
    with pytest.raises(ReadOnlyQueryInvalid, match="renames its columns"):
        _run("SELECT * FROM sales.renamed")


def test_unprotected_tables_and_same_named_tables_elsewhere_are_untouched(
    lake: EngineAttachment,
) -> None:
    assert _run("SELECT * FROM customers") == [{"id": 9, "email": "main@x"}]
    assert _run("SELECT * FROM lake.customers") == [{"id": 9, "email": "main@x"}]


def test_a_cte_named_like_a_protected_table_is_refused(lake: EngineAttachment) -> None:
    with pytest.raises(ReadOnlyQueryInvalid, match="rename it"):
        _run("WITH customers AS (SELECT 1 AS id) SELECT * FROM customers")


@pytest.mark.parametrize(
    "database", ["memory", "system", "temp", "__ducklake_metadata_lake", "nowhere"]
)
def test_two_part_names_into_other_databases_are_refused(
    lake: EngineAttachment, database: str
) -> None:
    with pytest.raises(ReadOnlyQueryInvalid, match="not a schema of the lakehouse"):
        _run(f"SELECT * FROM {database}.anything")


def test_other_databases_are_refused_without_policies_too(
    lake: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    _policies(monkeypatch, None)
    with pytest.raises(ReadOnlyQueryInvalid, match="not a schema of the lakehouse"):
        _run("SELECT * FROM memory.anything")
    assert _run("SELECT count(*) AS n FROM information_schema.schemata WHERE false") == [{"n": 0}]
    assert len(_run("SELECT * FROM sales.customers")) == 3


def test_policy_for_another_catalog_does_not_apply(
    lake: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    _policies(monkeypatch, [{**POLICY, "catalog": "iceberg"}])
    assert len(_run("SELECT * FROM sales.customers")) == 3


def test_invalid_policies_serve_nothing(
    lake: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(project_config: object = None) -> None:
        raise ValueError("access_policies.0.table: bad")

    monkeypatch.setattr(access_policies, "configured_policies", broken)
    with pytest.raises(ReadOnlyQueryUnavailable, match="invalid"):
        _run("SELECT 1 AS x")


def test_preview_applies_the_policies(lake: EngineAttachment) -> None:
    page = engine.DuckDBEngine().preview("sales.customers", limit=10)
    assert sorted(row["email"] for row in page.rows) == ["***", "***"]
    assert page.columns == ["id", "name", "email", "region"]


def test_pipelines_keep_reading_raw_rows(lake: EngineAttachment) -> None:
    rows = engine.DuckDBEngine().query("SELECT email FROM sales.customers ORDER BY id").rows
    assert rows == [("ada@x.eu",), ("bob@x.us",), ("cy@x.eu",)]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({**POLICY, "row_filter": "region ="}, "access_policies.0.row_filter"),
        ({**POLICY, "column_masks": {"email": "SELECT 1"}}, "column_masks.email"),
        ({**POLICY, "column_masks": {"email": "1 FROM t"}}, "single SQL expression"),
        ({**POLICY, "column_masks": {"email": "DROP TABLE x"}}, "column_masks.email"),
    ],
)
def test_enforcer_rejects_bad_sql(entry: dict[str, Any], message: str) -> None:
    policies = parse_access_policies({"access_policies": [entry]})
    assert policies is not None
    with pytest.raises(ValueError, match=message):
        DuckDBAccessPolicyEnforcer().validate(policies)


def test_plugin_declares_the_capability() -> None:
    (spec,) = DuckDBResourceProvider().get_access_policy_enforcers()
    assert spec.name == "duckdb"
    assert isinstance(spec.provider, DuckDBAccessPolicyEnforcer)
    # DuckDB has no users: phlo says who reads for people, and pipelines read raw.
    assert [(surface.name, surface.applies_to) for surface in spec.surfaces] == [
        ("duckdb", "readers"),
        ("duckdb-pipelines", "nobody"),
    ]


def test_configured_policies_reads_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    assert access_policies.configured_policies() is None
    (tmp_path / "phlo.yaml").write_text(json.dumps({"access_policies": [POLICY]}))
    policies = access_policies.configured_policies()
    assert policies is not None and policies.tables[0].table == "sales.customers"


def test_only_those_whom_a_policy_names_see_less(lake: EngineAttachment) -> None:
    def emails(name: str) -> list[str]:
        with reading_as(Reader(frozenset({name}), frozenset(), frozenset())):
            return [row["email"] for row in _run("SELECT email FROM sales.customers ORDER BY id")]

    assert emails("analyst") == ["***", "***"]
    assert emails("boss") == ["ada@x.eu", "bob@x.us", "cy@x.eu"]


def test_query_page_catalog_and_plans_work_with_policies(lake: EngineAttachment) -> None:
    budget = ReadOnlyQueryBudget(rows=100, seconds=10, response_bytes=1_000_000)
    relations = QUERY.catalog_relations("lake")
    for sql in (relations.schemas, relations.tables, relations.columns):
        assert asyncio.run(QUERY.run(sql, scope="lake", limit=100, budget=budget))["rows"]
    plan = asyncio.run(
        QUERY.explain(
            QUERY.validate("SELECT * FROM sales.customers", "lake"), scope="lake", budget=budget
        )
    )
    # DuckDB 2 spaces the filter out ("region = 'EU'"); earlier releases did not.
    assert "region='EU'" in str(plan["rows"]).replace(" ", "")


def test_allow_lists_are_refused_because_duckdb_has_no_users() -> None:
    policies = parse_access_policies(
        {"access_policies": [{"users": ["consumer_a"], "tables": ["sales.orders"]}]}
    )
    assert policies is not None
    with pytest.raises(ValueError, match="cannot enforce per-user table allow-lists"):
        DuckDBAccessPolicyEnforcer().validate(policies)


@pytest.mark.parametrize(
    "source",
    [
        "query('SELECT * FROM sales.customers')",
        "query_table('sales.customers')",
        "read_parquet('/lake/data/*.parquet')",
        "glob('/**')",
    ],
)
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT t.* FROM raw.events e, LATERAL {source} t",
        "SELECT t.* FROM raw.events e LEFT JOIN LATERAL {source} t ON true",
        "SELECT * FROM (SELECT t.* FROM raw.events e, LATERAL {source} t)",
        "WITH x AS (SELECT t.* FROM raw.events e, LATERAL {source} t) SELECT * FROM x",
        "SELECT (SELECT count(*) FROM raw.events e, LATERAL {source} t)",
        "WITH query AS (SELECT 1) SELECT * FROM {source}",
    ],
)
def test_a_function_cannot_stand_for_a_table(lake: EngineAttachment, sql: str, source: str) -> None:
    asked = sql.format(source=source)
    with pytest.raises(ReadOnlyQueryInvalid, match="Table functions"):
        _run(asked)
    with duckdb.connect(lake.path) as conn:
        policies = _for_reader({"access_policies": [POLICY]})
        layout = access_policies.LakeLayout.read(conn, "lake")
        with pytest.raises(access_policies.AccessPolicyViolation, match="Table functions"):
            access_policies.apply_access_policies(asked, policies, layout)


def test_lateral_over_a_query_and_unnest_still_work(lake: EngineAttachment) -> None:
    rows = _run(
        "SELECT e.id, c.email, u.n FROM raw.events e, "
        "LATERAL (SELECT * FROM sales.customers x WHERE x.id = e.id) c, unnest([e.id]) u(n) "
        "ORDER BY e.id"
    )
    assert rows == [{"id": 1, "email": "***", "n": 1}, {"id": 3, "email": "***", "n": 3}]


@pytest.mark.parametrize(
    "sql",
    [
        "WITH nested AS (SELECT * FROM nested) SELECT * FROM nested",
        "WITH RECURSIVE nested AS (SELECT * FROM nested) SELECT * FROM nested",
        "WITH RECURSIVE nested AS (SELECT * FROM nested UNION ALL SELECT * FROM nested WHERE false) "
        "SELECT * FROM nested",
        "WITH RECURSIVE a AS (SELECT * FROM nested), nested AS (SELECT 1) SELECT * FROM a",
        "WITH a AS (SELECT * FROM nested), nested AS (SELECT 1) SELECT * FROM a",
    ],
)
def test_a_cte_named_like_a_view_does_not_unmask_it(lake: EngineAttachment, sql: str) -> None:
    with duckdb.connect(lake.path) as conn:
        conn.execute("CREATE OR REPLACE VIEW main.nested AS SELECT id, email FROM sales.customers")
    assert _run(sql) == [{"id": 1, "email": "***"}, {"id": 3, "email": "***"}]


def test_a_recursive_cte_still_repeats(lake: EngineAttachment) -> None:
    rows = _run(
        "WITH RECURSIVE nested AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM nested WHERE n < 3) "
        "SELECT * FROM nested"
    )
    assert rows == [{"n": 1}, {"n": 2}, {"n": 3}]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.customers PIVOT (max(email) FOR id IN (1 AS id, 3 AS email))",
        "SELECT * FROM sales.customers AS c PIVOT (max(email) FOR id IN (1 AS id, 3 AS name)) AS p",
        "SELECT * FROM sales.customers UNPIVOT (v FOR k IN (name, email))",
        "SELECT * FROM (sales.customers AS a JOIN sales.customers AS b USING (id))",
        "SELECT * FROM sales.customers TABLESAMPLE 100 PERCENT (bernoulli)",
    ],
)
def test_what_follows_a_protected_table_works_on_what_is_shown(
    lake: EngineAttachment, sql: str
) -> None:
    rows = _run(sql)
    assert rows
    assert "@x" not in json.dumps(rows, default=str) and "Ada" not in str(rows)


def test_a_protected_table_can_be_joined_in_brackets(lake: EngineAttachment) -> None:
    joined = "SELECT a.id, b.email FROM (sales.customers a JOIN main.customers b ON a.id < b.id)"
    assert _run(f"{joined} ORDER BY a.id") == [
        {"id": 1, "email": "main@x"},
        {"id": 3, "email": "main@x"},
    ]


@pytest.mark.parametrize("word", ["SUMMARIZE", "DESCRIBE"])
def test_a_protected_table_can_be_described(word: str) -> None:
    policies = _parse({"access_policies": [{**POLICY, "column_masks": {"email": "'***'"}}]})
    with duckdb.connect() as conn:
        conn.execute("ATTACH ':memory:' AS lake; CREATE SCHEMA lake.sales; USE lake")
        conn.execute("CREATE TABLE lake.sales.customers AS SELECT 1 id, 'a@x' email, 'EU' region")
        layout = LakeLayout.read(conn, "lake")
        rows = conn.execute(
            apply_access_policies(f"{word} sales.customers", policies, layout)
        ).fetchall()
    assert [row[0] for row in rows] == ["id", "email", "region"]
    assert "a@x" not in str(rows)


@pytest.mark.parametrize(
    ("table", "message"),
    [("sales.people", "was dropped or renamed"), ("sales.eu_emails", "is a view of a table")],
)
def test_an_older_version_that_no_rule_can_be_about_is_refused(
    lake: EngineAttachment, table: str, message: str
) -> None:
    with pytest.raises(ReadOnlyQueryInvalid, match=message):
        _run(f"SELECT * FROM {table} AT (VERSION => 3)")


def test_a_label_hides_a_column_and_keeps_its_type(
    lake: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.security import labelled
    from phlo.security.labels import Followed

    followed = Followed(
        {"sales.customers": {"email": {"personal": None}, "id": {"personal": None}}},
        # The table can still have this one under an old name, and has not.
        earlier={"sales.customers": {"mail": frozenset({"personal"})}},
    )
    monkeypatch.setattr(labelled, "followed_labels", lambda *_args: followed)
    _policies(monkeypatch, [{"label": "personal", "except_roles": ["admin"]}])

    sql = "SELECT id, typeof(id) AS kind, email, name FROM sales.customers ORDER BY name LIMIT 1"
    assert _run(sql) == [{"id": None, "kind": "INTEGER", "email": None, "name": "Ada"}]
    assert _run("SELECT count(*) AS n FROM sales.customers WHERE email LIKE '%x%'") == [{"n": 0}]
    boss = Reader(frozenset({"boss"}), frozenset({"admin"}), frozenset({"admin"}))
    with reading_as(boss):
        assert _run("SELECT email FROM sales.customers WHERE id = 1") == [{"email": "ada@x.eu"}]
