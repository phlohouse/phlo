"""What a statement changes and reads, and which statements never run."""

from __future__ import annotations

import pytest

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid
from phlo.sql_changes import names_without_schema, read_change, tables_read, target_table


def _read(sql: str, dialect: str = "duckdb"):
    return read_change(sql, dialect=dialect, catalog="lake")


@pytest.mark.parametrize("dialect", ["duckdb", "trino"])
@pytest.mark.parametrize(
    ("sql", "kind", "target", "reads"),
    [
        ("INSERT INTO gold.a VALUES (1)", "insert", "gold.a", set()),
        ("INSERT INTO lake.gold.A SELECT * FROM raw.b", "insert", "gold.a", {"raw.b"}),
        ("UPDATE gold.a SET x = (SELECT max(y) FROM raw.b)", "update", "gold.a", {"raw.b"}),
        ("DELETE FROM gold.a WHERE x IN (SELECT x FROM raw.b)", "delete", "gold.a", {"raw.b"}),
        (
            "MERGE INTO gold.a t USING raw.b s ON t.i = s.i "
            "WHEN MATCHED THEN UPDATE SET x = s.x "
            "WHEN NOT MATCHED THEN INSERT (i, x) VALUES (s.i, s.x)",
            "merge",
            "gold.a",
            {"raw.b"},
        ),
        ("TRUNCATE TABLE gold.a", "truncate", "gold.a", set()),
        ("CREATE TABLE gold.n AS SELECT * FROM raw.b", "create_table", "gold.n", {"raw.b"}),
        ("CREATE TABLE gold.n (a INTEGER)", "create_table", "gold.n", set()),
        ("CREATE VIEW gold.v AS SELECT * FROM raw.b", "create_view", "gold.v", {"raw.b"}),
        ("CREATE SCHEMA team", "create_schema", "team", set()),
        ("ALTER TABLE gold.a ADD COLUMN z INTEGER", "alter_table", "gold.a", set()),
        ("DROP TABLE IF EXISTS gold.a", "drop_table", "gold.a", set()),
        ("DROP VIEW gold.v", "drop_view", "gold.v", set()),
        ("DROP SCHEMA lake.team", "drop_schema", "team", set()),
        # A name that a WITH defines is not a table.
        (
            "INSERT INTO gold.a WITH q AS (SELECT * FROM raw.b) SELECT * FROM q",
            "insert",
            "gold.a",
            {"raw.b"},
        ),
    ],
)
def test_what_a_statement_changes_and_reads(dialect, sql, kind, target, reads):
    change = _read(sql, dialect)
    assert change is not None
    assert (change.kind, change.target, change.reads) == (kind, target, reads)


def test_a_query_changes_nothing():
    assert _read("SELECT * FROM gold.a") is None
    assert _read("WITH q AS (SELECT 1) SELECT * FROM q") is None


def test_a_rename_needs_both_names():
    change = _read("ALTER TABLE gold.a RENAME TO b")
    assert change is not None
    assert change.becomes == "gold.b"
    assert change.changes == ("gold.a", "gold.b")


def test_a_schema_is_all_that_is_in_it():
    change = _read("DROP SCHEMA team")
    assert change is not None
    assert change.changes == ("team.*",)


@pytest.mark.parametrize("dialect", ["duckdb", "trino"])
@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("", "Write some SQL"),
        ("SELECT 1; DROP TABLE gold.a", "one statement"),
        ("SELECT * FROM (", "not complete or has a mistake"),
        ("INSERT INTO other.gold.a SELECT 1", "outside this environment"),
        ("INSERT INTO gold.a SELECT * FROM other.raw.b", "outside this environment"),
        ("UPDATE gold.a SET x = 1 RETURNING *", "RETURNING"),
        ("DROP TABLE gold.a CASCADE", "CASCADE"),
        ("DROP SCHEMA team CASCADE", "CASCADE"),
        ("CREATE TABLE gold.n WITH (location = 's3://x') AS SELECT 1 AS a", "location"),
        ("GRANT SELECT ON gold.a TO ann", "not allowed here"),
        ("CREATE FUNCTION f(x) AS x", "not allowed here"),
        ("INSERT INTO gold.a SELECT * FROM my_function('x')", "Table functions"),
    ],
)
def test_what_never_runs(dialect, sql, why):
    with pytest.raises(ReadOnlyQueryInvalid, match=why):
        _read(sql, dialect)


@pytest.mark.parametrize(
    "sql",
    [
        "COPY gold.a TO 'x.csv'",
        "COPY gold.a FROM 'x.csv'",
        "ATTACH 'x.db'",
        "INSTALL httpfs",
        "SET memory_limit = '1GB'",
        "PRAGMA database_list",
        "USE x",
        "CALL ducklake_expire_snapshots('lake')",
        "CREATE MACRO f(x) AS x",
        "CREATE SECRET (TYPE s3)",
        "CREATE SEQUENCE s",
        "CREATE INDEX i ON gold.a (x)",
        "CREATE TEMP TABLE n AS SELECT 1 AS a",
        "BEGIN",
        "VACUUM",
        "INSERT INTO gold.a SELECT * FROM read_csv('/etc/passwd')",
        "INSERT INTO gold.a SELECT * FROM 'f.parquet'",
        "CREATE TABLE gold.n AS SELECT * FROM query('DROP TABLE x')",
        "INSERT OR REPLACE INTO gold.a VALUES (1) RETURNING x",
    ],
)
def test_nothing_reaches_past_the_lake(sql):
    with pytest.raises(ReadOnlyQueryInvalid):
        _read(sql)


def test_what_runs_is_what_was_checked():
    # The parser writes this back without the schema, which would name another table.
    with pytest.raises(ReadOnlyQueryInvalid, match="could not be read exactly"):
        _read("ALTER TABLE gold.a RENAME TO silver.b")


def test_a_table_without_a_schema_is_refused_where_the_engine_has_no_default():
    with pytest.raises(ReadOnlyQueryInvalid, match="Say which schema"):
        _read("INSERT INTO a SELECT 1", "trino")
    change = _read("INSERT INTO a SELECT 1")
    assert change is not None
    assert change.target == "main.a"


def test_names_are_the_same_for_reading_and_changing():
    assert tables_read("SELECT * FROM lake.gold.A", dialect="trino", catalog="lake") == {"gold.a"}


def test_the_target_is_found_again_in_parsed_sql():
    import sqlglot

    statement = sqlglot.parse_one("INSERT INTO gold.a (x) SELECT x FROM raw.b", read="duckdb")
    assert target_table(statement).name == "a"


def test_a_bare_name_can_stand_for_rows_that_are_given():
    given = {"tidy": "SELECT 1 AS a"}
    sql = "INSERT INTO gold.a SELECT * FROM tidy AS t JOIN gold.b ON b.a = t.a"
    assert names_without_schema(sql, dialect="trino") == {"tidy"}
    change = read_change(sql, dialect="trino", catalog="lake", given=given)
    assert change is not None
    assert "(SELECT 1 AS a) AS t" in change.sql
    assert change.reads == {"gold.b"}

    merged = read_change(
        "MERGE INTO gold.a USING tidy ON a.a = tidy.a WHEN NOT MATCHED THEN INSERT (a) VALUES (tidy.a)",
        dialect="trino",
        catalog="lake",
        given=given,
    )
    assert merged is not None
    assert "USING (SELECT 1 AS a) AS tidy" in merged.sql

    # A table, a WITH of the query and what is changed keep their names.
    for sql in (
        "INSERT INTO gold.a SELECT * FROM gold.tidy",
        "INSERT INTO gold.a WITH tidy AS (SELECT 2 AS a) SELECT * FROM tidy",
    ):
        assert names_without_schema(sql, dialect="trino") == set()
        change = read_change(sql, dialect="trino", catalog="lake", given=given)
        assert change is not None
        assert "SELECT 1" not in change.sql
    assert names_without_schema("INSERT INTO tidy SELECT 1", dialect="duckdb") == set()
    assert names_without_schema("SELECT * FROM tidy", dialect="duckdb") == set()


@pytest.mark.parametrize(
    ("dialect", "sql", "ran"),
    [
        ("trino", "undrop table Raw.Orders;", "UNDROP TABLE Raw.Orders"),
        ("duckdb", '-- oops\nUNDROP TABLE lake.raw."orders"', 'UNDROP TABLE lake.raw."orders"'),
    ],
)
def test_undrop_names_one_table_that_no_engine_reads(dialect, sql, ran):
    change = read_change(sql, dialect=dialect, catalog="lake")
    assert change is not None
    assert (change.kind, change.target, change.sql) == ("undrop_table", "raw.orders", ran)
    assert change.changes == ("raw.orders",)
    assert names_without_schema(sql, dialect=dialect) == set()


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("UNDROP SCHEMA raw", "Only a table"),
        ("UNDROP VIEW raw.orders", "Only a table"),
        ("UNDROP raw.orders", "Only a table"),
        ("UNDROP TABLE raw.a, raw.b", "one table at a time"),
        ("UNDROP TABLE IF EXISTS raw.a", "nothing else"),
        ("UNDROP TABLE raw.a CASCADE", "nothing else"),
        ("UNDROP TABLE raw.a; DROP TABLE raw.b", "one statement"),
        ("UNDROP TABLE elsewhere.raw.a", "outside this environment"),
        ("UNDROP TABLE orders", "Say which schema"),
        ("UNDROP TABLE", "not complete"),
        ("UNDROP", "Only a table"),
    ],
)
def test_undrop_takes_a_table_and_nothing_else(sql, why):
    with pytest.raises(ReadOnlyQueryInvalid, match=why):
        read_change(sql, dialect="trino", catalog="lake")


@pytest.mark.parametrize(
    ("sql", "reads"),
    [
        ("WITH a AS (SELECT * FROM a) SELECT * FROM a", {"main.a"}),
        ("WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a", {"main.b"}),
        ("WITH a AS (SELECT 1), b AS (SELECT * FROM a) SELECT * FROM b", set()),
        ("WITH RECURSIVE a AS (SELECT * FROM a) SELECT * FROM a", {"main.a"}),
        (
            "WITH RECURSIVE a AS (SELECT * FROM a UNION SELECT * FROM a) SELECT * FROM a",
            {"main.a"},
        ),
        ("WITH RECURSIVE a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a", {"main.b"}),
        ("WITH RECURSIVE a AS (SELECT 1 EXCEPT SELECT * FROM a) SELECT * FROM a", {"main.a"}),
        (
            "WITH RECURSIVE a AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM a WHERE n < 3) "
            "SELECT * FROM a",
            set(),
        ),
    ],
)
def test_a_with_hides_a_table_only_where_its_name_counts(sql, reads):
    assert tables_read(sql, dialect="duckdb", catalog="lake") == reads
