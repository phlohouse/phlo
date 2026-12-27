"""Property-based tests for SQL helpers, secret redaction, and PII transforms."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing

import duckdb
import pytest
import sqlglot
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlglot import exp

from phlo.exceptions import PhloConfigError, redact_sensitive_text
from phlo.helpers.sql import (
    limit_sql,
    literal,
    quote_identifier,
    validate_read_only_sql,
)
from phlo.ingest_policies import REDACTED
from phlo.ingest_policies.pii import make_item_transform

# -- helpers.sql --------------------------------------------------------------


_SQLITE_IDENT_CHAR = st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00")


@given(name=st.text(alphabet=_SQLITE_IDENT_CHAR, min_size=1, max_size=40))
@example('col"name')
@example('a""b')
def test_quote_identifier_default_roundtrips_through_sqlite(name: str) -> None:
    quoted = quote_identifier(name)
    assert quoted.startswith('"') and quoted.endswith('"')
    with closing(sqlite3.connect(":memory:")) as conn:
        cursor = conn.execute(f"SELECT 1 AS {quoted}")
        assert cursor.description is not None
        assert cursor.description[0][0] == name


@given(name=st.text(alphabet=_SQLITE_IDENT_CHAR, min_size=1, max_size=40))
@example("col`name")
@example("a``b")
def test_quote_identifier_backtick_roundtrips_through_sqlite(name: str) -> None:
    quoted = quote_identifier(name, quote_char="`")
    assert quoted.startswith("`") and quoted.endswith("`")
    with closing(sqlite3.connect(":memory:")) as conn:
        cursor = conn.execute(f"SELECT 1 AS {quoted}")
        assert cursor.description is not None
        assert cursor.description[0][0] == name


def test_quote_identifier_error_messages() -> None:
    with pytest.raises(ValueError, match="^Identifier cannot be empty$"):
        quote_identifier("")
    with pytest.raises(ValueError, match="^Identifier cannot contain NUL bytes$"):
        quote_identifier("a\x00b")


@given(prefix=st.text(max_size=10), suffix=st.text(max_size=10))
def test_quote_identifier_rejects_nul_bytes(prefix: str, suffix: str) -> None:
    with pytest.raises(ValueError, match="^Identifier cannot contain NUL bytes$"):
        quote_identifier(f"{prefix}\x00{suffix}")


@settings(max_examples=80)
@given(
    value=st.one_of(
        st.none(),
        st.booleans(),
        st.integers(min_value=-(10**12), max_value=10**12),
        st.floats(allow_nan=False, allow_infinity=False, width=32),
        st.text(
            alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
            max_size=60,
        ),
    )
)
def test_sql_literal_roundtrips_through_duckdb_oracle(value: object) -> None:
    """An independent SQL engine must parse rendered literals back to the same value."""
    rendered = literal(value)
    rows = duckdb.sql(f"SELECT {rendered}").fetchall()
    assert len(rows) == 1
    actual = rows[0][0]
    if isinstance(value, float):
        assert math.isclose(float(actual), value, rel_tol=1e-6, abs_tol=1e-9)
    else:
        assert actual == value


# No SQL keyword ends in an underscore, and `FROM on` is no statement to disagree about.
_IDENT = st.from_regex(r"[a-z][a-z0-9_]{0,10}_", fullmatch=True)
_TRICKY_WORDS = st.sampled_from(
    ["update", "delete", "drop", "insert", "merge", "grant", "into", "select"]
)
_SAFE_READS = st.one_of(
    st.builds(lambda t, w: f"SELECT '{w} me' AS note FROM {t}", _IDENT, _TRICKY_WORDS),
    st.builds(lambda t, w: f"SELECT * FROM {t} -- {w} later", _IDENT, _TRICKY_WORDS),
    st.builds(lambda t, w: f"SELECT /* {w} */ 1 FROM {t}", _IDENT, _TRICKY_WORDS),
    st.builds(lambda t: f"WITH c AS (SELECT 1 AS x FROM {t}) SELECT x FROM c", _IDENT),
    st.builds(lambda t: f"EXPLAIN SELECT * FROM {t}", _IDENT),
)
_UNSAFE_STATEMENTS = st.one_of(
    st.builds(
        lambda kw, t: f"{kw} TABLE {t}",
        st.sampled_from(["DROP", "TRUNCATE", "ALTER", "CREATE"]),
        _IDENT,
    ),
    st.builds(lambda t: f"INSERT INTO {t} VALUES (1)", _IDENT),
    st.builds(lambda t: f"UPDATE {t} SET a = 1", _IDENT),
    st.builds(lambda t: f"DELETE FROM {t}", _IDENT),
    st.builds(
        lambda t: f"MERGE INTO {t} USING s ON {t}.id = s.id WHEN MATCHED THEN DELETE", _IDENT
    ),
    st.builds(lambda t: f"COPY {t} TO '/tmp/out.csv'", _IDENT),
    st.builds(lambda t: f"CALL system.sync_{t}()", _IDENT),
    st.builds(lambda t: f"ATTACH '{t}.db' AS y", _IDENT),
    st.builds(lambda t: f"INSTALL {t}", _IDENT),
    st.builds(lambda t: f"SET SESSION AUTHORIZATION {t}", _IDENT),
    st.builds(lambda t: f"WITH d AS (DELETE FROM {t} RETURNING *) SELECT * FROM d", _IDENT),
    st.builds(lambda t: f"SELECT * INTO {t}_copy FROM {t}", _IDENT),
    st.builds(lambda t: f"EXPLAIN ANALYZE INSERT INTO {t} VALUES (1)", _IDENT),
    st.builds(lambda a, b: f"SELECT 1 FROM {a}; SELECT 2 FROM {b}", _IDENT, _IDENT),
)


def _sqlglot_says_single_read(sql: str) -> bool:
    """Independent parser oracle using sqlglot."""
    candidate = sql.strip()
    if candidate.upper().startswith("EXPLAIN "):
        rest = candidate[len("EXPLAIN ") :].lstrip()
        if rest.upper().startswith(("ANALYZE ", "ANALYSE ")):
            return False
        candidate = rest
    try:
        parsed = [stmt for stmt in sqlglot.parse(candidate, read="duckdb") if stmt is not None]
    except sqlglot.errors.ParseError:
        return False
    if len(parsed) != 1:
        return False
    root = parsed[0]
    if not isinstance(root, (exp.Select, exp.Union, exp.Values)):
        return False
    if root.args.get("into") is not None:
        return False
    write_nodes = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Merge)
    return not any(isinstance(node, write_nodes) for node in root.walk())


@given(sql=st.one_of(_SAFE_READS, _UNSAFE_STATEMENTS))
def test_validate_read_only_sql_agrees_with_sqlglot_oracle(sql: str) -> None:
    """validate_read_only_sql must agree with sqlglot on reads with tricky literals/comments and writes."""
    expected_read_only = _sqlglot_says_single_read(sql)
    try:
        validate_read_only_sql(sql)
        accepted = True
    except PhloConfigError:
        accepted = False
    assert accepted is expected_read_only, f"disagreement for SQL: {sql!r}"


def test_validate_read_only_sql_edge_cases_and_error_categories() -> None:
    # A non-EXPLAIN query referencing a column named after an EXPLAIN option must still pass,
    # and a non-ANALYZE EXPLAIN over SHOW does not execute its body.
    assert validate_read_only_sql("SELECT analyze FROM t") == "SELECT analyze FROM t"
    assert validate_read_only_sql("EXPLAIN SHOW TABLES") == "EXPLAIN SHOW TABLES"

    with pytest.raises(PhloConfigError) as empty_exc:
        validate_read_only_sql(";SELECT 1")
    assert empty_exc.value.message == "SQL query cannot be empty"

    with pytest.raises(PhloConfigError) as multi_exc:
        validate_read_only_sql("SELECT 1; X")
    assert multi_exc.value.message == "SQL query must contain a single statement"

    with pytest.raises(PhloConfigError) as write_exc:
        validate_read_only_sql("DELETE FROM t")
    assert write_exc.value.message == "SQL query must be read-only"


@given(
    table=_IDENT,
    limit=st.integers(min_value=1, max_value=10_000),
    casing=st.sampled_from(["LIMIT", "limit", "Limit"]),
)
def test_limit_sql_is_idempotent_across_casings(table: str, limit: int, casing: str) -> None:
    once = limit_sql(f"SELECT * FROM {table};", limit=limit)
    assert once == f"SELECT * FROM {table} LIMIT {limit}"
    existing = f"SELECT * FROM {table} {casing} {limit}"
    assert limit_sql(existing, limit=limit + 5) == existing


# -- exceptions.redact_sensitive_text -----------------------------------------


_SECRET = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-./+=",
    min_size=10,
    max_size=36,
)


@given(secret=_SECRET, key=st.sampled_from(["password", "api_key", "token", "secret"]))
def test_redact_sensitive_text_never_leaks_across_formats_and_nested_json(
    secret: str, key: str
) -> None:
    # Tag generated secrets so they cannot collide with fixed template words like "credentials".
    tagged = f"sec_{secret}"
    url_secret = tagged.replace("/", "_")
    samples = [
        (f"{key}={tagged}", tagged),
        (f"prefix {key}={tagged} suffix", tagged),
        (f"Authorization: Bearer {tagged}", tagged),
        (
            f"https://user:{url_secret}@db.example.com/app?token={url_secret}&x-amz-signature={url_secret}",
            url_secret,
        ),
        (json.dumps({"nested": {"credentials": {key: tagged}, "note": "ok"}}), tagged),
    ]
    for sample, needle in samples:
        assert needle not in redact_sensitive_text(sample), sample


# -- ingest_policies.pii ------------------------------------------------------


@given(
    email=st.text(min_size=1, max_size=40),
    phone=st.text(min_size=1, max_size=20),
    city=st.text(min_size=1, max_size=20),
    key=st.binary(min_size=16, max_size=32),
)
def test_pii_item_transform_invariants(email: str, phone: str, city: str, key: bytes) -> None:
    transform = make_item_transform({"email": "hash", "phone": "drop", "city": "redact"}, key)
    row = {"email": email, "phone": phone, "city": city, "keep": 42}
    first = transform(row)
    second = transform(row)

    assert first == second
    assert "phone" not in first
    assert first["city"] == REDACTED
    assert first["keep"] == 42
    assert isinstance(first["email"], str) and first["email"] != email

    null_row = transform({"email": None, "phone": None, "city": None, "keep": 1})
    assert null_row == {"email": None, "city": None, "keep": 1}
