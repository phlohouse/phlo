"""Tests for Kafka schema policy classification."""

from __future__ import annotations

import pyarrow as pa
import pytest
from phlo.exceptions import PhloConfigError

from phlo_kafka.schema_policy import (
    check_declared_types,
    evaluate_field_types,
    records_table,
)


@pytest.mark.parametrize(
    ("declared", "value", "fits"),
    [
        ("long", 1, True),
        ("BIGINT", 1, True),
        ("double", 1, True),
        ("double", 1.5, True),
        ("int", 1.5, False),
        ("int", True, False),
        ("string", 1, False),
        ("array", [1], True),
        ("string", {"a": 1}, False),
    ],
)
def test_a_value_fits_its_declared_type(declared: str, value: object, fits: bool) -> None:
    """A long column holds JSON's whole numbers, and a double both kinds."""
    decision = evaluate_field_types(existing_schema={"a": declared}, records=[{"a": value}])
    assert (decision.decision == "compatible") is fits


def test_an_unknown_declared_type_is_refused() -> None:
    with pytest.raises(PhloConfigError, match="'a' as 'varchar2'"):
        check_declared_types({"a": "varchar2"})


def test_only_the_records_that_do_not_fit_are_offending() -> None:
    records = [{"a": 1}, {"a": "x"}, {"a": None}]
    assert evaluate_field_types(existing_schema={"a": "int"}, records=records).offending == [
        {"a": "x"}
    ]


def test_records_table_keeps_fields_the_first_record_lacks() -> None:
    table = records_table([{"id": 1, "n": 1}, {"id": 2, "late": "x"}], {"n": "double"})
    assert table.to_pylist() == [
        {"id": 1, "n": 1.0, "late": None},
        {"id": 2, "n": None, "late": "x"},
    ]
    assert table.schema.field("n").type == pa.float64()


def test_evaluate_field_types_reports_incompatible_batch() -> None:
    decision = evaluate_field_types(
        existing_schema={"event_id": "string", "count": "int"},
        records=[{"event_id": "e1", "count": "not-a-number"}],
    )
    assert decision.decision == "incompatible"
    assert "schema migration is required" in decision.reason


def test_evaluate_field_types_passes_compatible_batch() -> None:
    decision = evaluate_field_types(
        existing_schema={"event_id": "string", "count": "int"},
        records=[{"event_id": "e1", "count": 5, "new_field": "x"}],
    )
    assert decision.decision == "compatible"
