"""Tests for `phlo.exceptions` formatting and suggestion helpers.

PhloError messages carry a stable error code, numbered suggestions,
cause chain, and docs URL, with optional sections omitted when unset.
_redact_sensitive scrubs password/token/key material — including PEM
bodies and token-only URL userinfo — before anything reaches the
rendered message.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from phlo.exceptions import (
    PhloError,
    PhloErrorCode,
    _redact_sensitive,
    format_field_list,
    suggest_similar_field_names,
)


def test_phlo_error_formats_message_with_code_suggestions_cause_and_docs() -> None:
    """Includes all rich formatting sections when suggestions and cause are present."""
    error = PhloError(
        message="Schema field missing",
        code=PhloErrorCode.MISSING_SCHEMA,
        suggestions=[
            "Check your validation schema",
            "Confirm field names match source data",
        ],
        cause=ValueError("missing field: observation_id"),
    )

    message = str(error)

    assert message.startswith("PhloError (PHLO-005): Schema field missing")
    assert "Suggested actions:" in message
    assert "  1. Check your validation schema" in message
    assert "  2. Confirm field names match source data" in message
    assert "Caused by: ValueError: missing field: observation_id" in message
    assert (
        "Documentation: https://phlohouse.com/docs/guides/troubleshoot-errors#phlo-005" in message
    )


def test_phlo_error_formats_minimal_message_without_optional_sections() -> None:
    """Omits suggestion/cause sections when not provided."""
    error = PhloError(
        message="DLT source failed",
        code=PhloErrorCode.INGESTION_FAILED,
    )

    message = str(error)

    assert "Suggested actions:" not in message
    assert "Caused by:" not in message
    assert message == (
        "PhloError (PHLO-006): DLT source failed\n\n"
        "Documentation: https://phlohouse.com/docs/guides/troubleshoot-errors#phlo-006"
    )


def test_the_guide_explains_every_code_and_no_other() -> None:
    page = Path(__file__).parents[2] / "docs/guides/troubleshoot-errors.md"
    sections = re.findall(r"^## (PHLO-\d{3})$", page.read_text(), re.M)
    assert sections == [code.value for code in PhloErrorCode]


def test_suggest_similar_field_names_returns_fuzzy_matches() -> None:
    """Returns did-you-mean suggestions when close field matches exist."""
    suggestions = suggest_similar_field_names(
        invalid_field="temperatur",
        valid_fields=["temperature", "timestamp", "city", "humidity"],
        max_suggestions=2,
    )

    assert suggestions
    assert suggestions[0] == "Did you mean 'temperature'?"
    assert len(suggestions) <= 2
    assert all(suggestion.startswith("Did you mean '") for suggestion in suggestions)


def test_suggest_similar_field_names_returns_available_fields_when_no_match() -> None:
    """Falls back to listing available fields when fuzzy matching yields no results."""
    suggestions = suggest_similar_field_names(
        invalid_field="planet",
        valid_fields=["city", "country"],
    )

    assert suggestions == ["Available fields: city, country"]


def test_format_field_list_quotes_and_joins_fields() -> None:
    """Formats each field with single quotes and comma separators."""
    formatted = format_field_list(["id", "city", "temperature"])

    assert formatted == "'id', 'city', 'temperature'"


def test_format_field_list_handles_empty_field_list() -> None:
    """Returns an empty string when there are no fields."""
    formatted = format_field_list([])

    assert formatted == ""


def test_phlo_error_redacts_sensitive_data_in_cause() -> None:
    """Sensitive patterns in cause messages are redacted."""
    error = PhloError(
        message="Connection failed",
        code=PhloErrorCode.INFRASTRUCTURE_ERROR,
        cause=ValueError("connection string: password=secret123"),
    )
    message = str(error)
    assert "Caused by: ValueError: connection string=<redacted>" in message
    assert "secret123" not in message


def test_redact_sensitive_handles_colon_delimited_secret_values() -> None:
    """Common `key: value` secret formats are redacted."""
    assert _redact_sensitive("password: secret123") == "password=<redacted>"
    assert _redact_sensitive("token: abc123") == "token=<redacted>"
    assert _redact_sensitive("connection string: Server=db;Password=hunter2") == (
        "connection string=<redacted>"
    )


def test_redact_sensitive_removes_private_key_material() -> None:
    """Key labels and their body are redacted together."""
    redacted = _redact_sensitive("private_key PEM_BLOCK_BODY_XYZ")

    assert redacted == "private_key=<redacted>"
    assert "PEM_BLOCK_BODY_XYZ" not in redacted


def test_redact_sensitive_removes_token_only_url_userinfo() -> None:
    """URL userinfo without a colon is still a credential."""
    redacted = _redact_sensitive("clone https://ghp_secret123@github.com/org/repo.git")

    assert redacted == "clone https://github.com/org/repo.git"
    assert "ghp_secret123" not in redacted


@pytest.mark.parametrize(
    "text",
    [
        "{'password': 'hunter2'}",
        'password="hunter2 with a space"',
        "POSTGRES_PASSWORD=hunter2",
        "client_secret=hunter2",
        "access_token: hunter2",
        "aws_secret_access_key=hunter2",
        "x-api-key: hunter2",
        "Authorization: Basic hunter2",
        "{'Authorization': 'Bearer hunter2'}",
        "AccountName=lake;AccountKey=hunter2==;",
        "could not reach postgres://me:hunter2/x@db:5432/shop",
        "could not reach mysql://me:a#hunter2@db/shop",
        "PGPASSWORD=hunter2 pg_dump shop",
        "psql --password hunter2 shop",
        "CREATE SECRET (TYPE s3, KEY_ID 'a', SECRET 'hunter2')",
        "create secret (type s3, secret 'hunter2')",
        'password="a\\"hunter2"',
        "Server=db;Pwd=hunter2;",
        "Endpoint=sb://bus/;SharedAccessKey=hunter2",
        "routing_key: hunter2",
        "POST https://hooks.slack.com/services/T0/B0/hunter2 answered 404",
        # Put together here, or the check that looks for keys in the repository finds one.
        "-----BEGIN {0} KEY-----\nhunter2\n-----END {0} KEY-----".format("PRIVATE"),
        "sent eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhIn0.hunter2 twice",
    ],
)
def test_secrets_are_taken_out_in_the_shapes_errors_write_them(text: str) -> None:
    assert "hunter2" not in _redact_sensitive(text)


@pytest.mark.parametrize(
    "text",
    [
        "the token expired after 3 tries",
        "GET http://api:8080/users?page=2 answered 500",
        "s3://lake/raw/orders@v2/part-0.parquet",
        "GET https://shop.example.com:8443?next=/a/b@c answered 500",
        "see https://shop.example.com:8443#/a/b@c",
        "KeyError: 'monkey_key' at line 3",
        "column password is missing",
        "the secret 'POSTGRES_PASSWORD' is not set",
        "PWD=/home/ann/shop",
    ],
)
def test_text_without_a_secret_stays_as_it_is(text: str) -> None:
    assert _redact_sensitive(text) == text
