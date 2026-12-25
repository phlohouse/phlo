"""Pandera fields from the tests in a dbt schema.yml."""

from __future__ import annotations

from phlo_dbt.dbt_schema import _infer_type, _parse_dbt_tests


def test_accepted_values_are_read_with_and_without_arguments() -> None:
    plain = [{"accepted_values": {"values": [1, 2]}}]
    nested = [{"accepted_values": {"arguments": {"values": [1, 2]}}}]

    assert _parse_dbt_tests(nested) == _parse_dbt_tests(plain) == {"isin": [1, 2]}
    assert _infer_type("size", nested) is _infer_type("size", plain) is int
