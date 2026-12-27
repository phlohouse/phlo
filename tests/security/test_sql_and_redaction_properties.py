"""Property-based tests for SQL helpers, secret redaction, and PII transforms."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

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


@given(prefix=st.text(max_size=10), suffix=st.text(max_size=10))
def test_quote_identifier_rejects_nul_bytes(prefix: str, suffix: str) -> None:
    with pytest.raises(ValueError, match="NUL"):
        quote_identifier(f"{prefix}\x00{suffix}")


@given(
    value=st.one_of(
        st.none(),
        st.booleans(),
        st.integers(min_value=-(10**12), max_value=10**12),
        st.floats(allow_nan=False, allow_infinity=False),
        st.text(max_size=60),
    )
)
def test_sql_literal_escapes_quotes_and_preserves_scalar_types(value: object) -> None:
    rendered = literal(value)
    if value is None:
        assert rendered == "NULL"
    elif isinstance(value, bool):
        assert rendered == ("TRUE" if value else "FALSE")
    elif isinstance(value, (int, float)):
        assert rendered == str(value)
    else:
        assert rendered.startswith("'") and rendered.endswith("'")
        assert rendered[1:-1] == str(value).replace("'", "''")


@given(
    keyword=st.sampled_from(
        [
            "INSERT",
            "UPDATE",
            "DELETE",
            "DROP",
            "CREATE",
            "ALTER",
            "TRUNCATE",
            "MERGE",
            "GRANT",
            "REVOKE",
        ]
    ),
    table=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12),
)
def test_validate_read_only_sql_rejects_mutating_keywords(keyword: str, table: str) -> None:
    with pytest.raises(PhloConfigError, match="read-only"):
        validate_read_only_sql(f"{keyword} TABLE {table}")


@given(
    first=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789 _", min_size=1, max_size=20),
    second=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789 _", min_size=1, max_size=20),
)
def test_validate_read_only_sql_rejects_multiple_statements(first: str, second: str) -> None:
    with pytest.raises(PhloConfigError, match="single statement"):
        validate_read_only_sql(f"SELECT {first}; SELECT {second}")


@given(
    table=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12),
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
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-",
    min_size=8,
    max_size=32,
)


@given(secret=_SECRET)
def test_redact_sensitive_text_never_leaks_key_value_bearer_or_url_secrets(secret: str) -> None:
    samples = [
        f"password={secret}",
        f"api_key={secret}",
        f"Authorization: Bearer {secret}",
        f"https://user:{secret}@db.example.com/app?token={secret}&x-amz-signature={secret}",
    ]
    for sample in samples:
        assert secret not in redact_sensitive_text(sample)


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
