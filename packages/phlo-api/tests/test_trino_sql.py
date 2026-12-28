"""Pin Trino identifier quoting and table qualification contracts."""

from __future__ import annotations

import pytest

from phlo_api.observatory_api.trino import quote_identifier


def test_quote_identifier_escapes_double_quotes() -> None:
    assert quote_identifier('col"umn') == '"col""umn"'


@pytest.mark.parametrize(
    ("identifier", "error"),
    [("", "Identifier cannot be empty"), ("abc\x00def", "Identifier cannot contain NUL bytes")],
)
def test_quote_identifier_rejects_invalid_identifiers(identifier: str, error: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        quote_identifier(identifier)
    assert str(exc_info.value) == error
