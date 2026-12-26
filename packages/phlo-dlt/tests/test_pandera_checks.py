"""Tests for Pandera parquet contract helpers.

Contract evaluation combines parquet file sets before validating,
backfills missing nullable columns using the schema's dtype (e.g.
Int64, datetime64[ns]), and never mutates the input DataFrame.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pandas as pd
import pytest
from pandera.engines import pandas_engine
from pandera.pandas import DataFrameModel, Field
from pandera.typing import Series  # type: ignore[possibly-missing-import]

from phlo_dlt.pandera_checks import (
    PanderaContractValidationError,
    _nullable_series_for_schema_column,
    evaluate_pandera_contract,
    evaluate_pandera_contract_parquet_files,
)


class MultiFileSchema(DataFrameModel):
    """Schema used to validate combined parquet staging outputs."""

    id: Series[int]
    name: Series[str]


class NullableFieldSchema(DataFrameModel):
    """Schema used to validate widening changes with nullable columns."""

    id: Series[int]
    habitat: Series[str] = Field(nullable=True)


class NullableTypedFieldSchema(DataFrameModel):
    """Schema used to validate typed nullable column backfills."""

    id: Series[int]
    score: Series[int] = Field(nullable=True)
    observed_at: Series[pd.Timestamp] = Field(nullable=True)


def test_evaluate_pandera_contract_parquet_files_combines_file_set(tmp_path) -> None:
    left_path = tmp_path / "left.parquet"
    right_path = tmp_path / "right.parquet"
    pd.DataFrame([{"id": 1, "name": "alpha"}]).to_parquet(left_path)
    pd.DataFrame([{"id": 2, "name": "beta"}]).to_parquet(right_path)

    evaluation = evaluate_pandera_contract_parquet_files(
        [left_path, right_path],
        schema_class=MultiFileSchema,
    )

    assert evaluation.passed is True
    assert evaluation.total_count == 2
    assert evaluation.failed_count == 0


@pytest.mark.parametrize("mode", ["materialized", "full", "sample"])
def test_empty_staged_file_set_cannot_pass_validation(mode) -> None:
    with pytest.raises(FileNotFoundError, match="Missing parquet_paths"):
        evaluate_pandera_contract_parquet_files([], schema_class=MultiFileSchema, mode=mode)


@pytest.mark.parametrize(
    "schema_class",
    [NullableFieldSchema, NullableTypedFieldSchema],
    ids=["plain", "schema-dtype"],
)
def test_evaluate_pandera_contract_backfills_missing_nullable_columns(schema_class) -> None:
    evaluation = evaluate_pandera_contract(
        pd.DataFrame([{"id": 1}]),
        schema_class=schema_class,
    )

    assert evaluation.passed is True
    assert evaluation.total_count == 1
    assert evaluation.failed_count == 0


def test_nullable_series_for_schema_column_uses_schema_dtype() -> None:
    schema = NullableTypedFieldSchema.to_schema()

    score_series = _nullable_series_for_schema_column(schema.columns["score"], size=2)
    observed_series = _nullable_series_for_schema_column(schema.columns["observed_at"], size=2)

    assert str(score_series.dtype) == "Int64"
    assert str(observed_series.dtype) == "datetime64[ns]"
    assert score_series.isna().all()
    assert observed_series.isna().all()


def test_evaluate_pandera_contract_does_not_mutate_input_dataframe() -> None:
    df = pd.DataFrame([{"id": 1}])

    evaluate_pandera_contract(
        df,
        schema_class=NullableFieldSchema,
    )

    assert list(df.columns) == ["id"]


def test_a_failed_contract_names_the_columns_and_rules_but_never_the_values(tmp_path) -> None:
    class OrderSchema(DataFrameModel):
        id: Series[int]
        amount: Series[float] = Field(ge=0, nullable=False)

    path = tmp_path / "orders.parquet"
    pd.DataFrame({"id": [1, 2, 3], "amount": [9.5, None, -41.25]}).to_parquet(path)

    evaluation = evaluate_pandera_contract_parquet_files([path], schema_class=OrderSchema)
    message = str(PanderaContractValidationError(evaluation=evaluation, parquet_paths=(path,)))

    assert "2 of 3 rows failed" in message
    assert "amount has empty values (1)" in message
    assert "greater_than_or_equal_to(0)" in message
    assert "41.25" not in message


def test_a_row_that_breaks_two_rules_counts_as_one_failed_row(tmp_path) -> None:
    class EventSchema(DataFrameModel):
        name: Series[str] = Field(isin=["alpha", "beta"])
        value: Series[int] = Field(ge=0)

    path = tmp_path / "events.parquet"
    pd.DataFrame({"name": ["alpha", "beta", "gamma"], "value": [1, 2, -5]}).to_parquet(path)

    evaluation = evaluate_pandera_contract_parquet_files(
        [path], schema_class=EventSchema, mode="full", batch_size=2
    )
    message = str(PanderaContractValidationError(evaluation=evaluation, parquet_paths=(path,)))

    assert evaluation.failed_count == 2
    assert "1 of 3 rows failed" in message


def test_a_missing_column_is_not_counted_as_a_failed_row() -> None:
    evaluation = evaluate_pandera_contract(
        pd.DataFrame({"other": [1, 2]}), schema_class=MultiFileSchema
    )
    message = str(PanderaContractValidationError(evaluation=evaluation, parquet_paths=()))

    assert "rows failed" not in message
    assert "column id is missing" in message


def test_a_failed_contract_survives_a_generator_context_manager(tmp_path) -> None:
    """contextlib sets the traceback of an exception passing through it."""
    from contextlib import contextmanager

    @contextmanager
    def scope():
        yield

    evaluation = evaluate_pandera_contract(
        pd.DataFrame([{"id": None, "name": "a"}]), schema_class=MultiFileSchema
    )
    with pytest.raises(PanderaContractValidationError), scope():
        raise PanderaContractValidationError(evaluation=evaluation, parquet_paths=())


def test_full_batches_find_late_failures_and_sample_stays_explicit(tmp_path) -> None:
    class PositiveSchema(DataFrameModel):
        id: Series[int] = Field(gt=0)

    paths = [tmp_path / "first.parquet", tmp_path / "second.parquet"]
    pd.DataFrame({"id": [1, 2, 3]}).to_parquet(paths[0])
    pd.DataFrame({"id": [4, -5, 6, -7]}).to_parquet(paths[1])
    full = evaluate_pandera_contract_parquet_files(
        paths,
        schema_class=PositiveSchema,
        mode="full",
        batch_size=2,
    )
    materialized = evaluate_pandera_contract_parquet_files(paths, schema_class=PositiveSchema)
    sample = evaluate_pandera_contract_parquet_files(
        paths,
        schema_class=PositiveSchema,
        mode="sample",
        batch_size=2,
        sample_size=4,
    )
    assert not full.passed
    assert full.failed_count == materialized.failed_count == 2
    assert full.total_count == materialized.total_count == 7
    assert full.sample == materialized.sample
    assert sample.passed and sample.total_count == 4


def test_full_validation_never_silently_weakens_global_uniqueness(tmp_path) -> None:
    class UniqueSchema(DataFrameModel):
        id: Series[int] = Field(unique=True)

    path = tmp_path / "duplicates.parquet"
    pd.DataFrame({"id": [1, 2, 1]}).to_parquet(path)
    assert not evaluate_pandera_contract_parquet_files([path], schema_class=UniqueSchema).passed
    with pytest.raises(ValueError, match="unique"):
        evaluate_pandera_contract_parquet_files(
            [path],
            schema_class=UniqueSchema,
            mode="full",
            batch_size=2,
        )


def test_datetime_column_accepts_staged_utc_microseconds(tmp_path) -> None:
    """DLT stages every timestamp as UTC microseconds; ``datetime`` means any instant."""

    class Seen(DataFrameModel):
        at: datetime
        maybe: datetime = Field(nullable=True)

    path = tmp_path / "seen.parquet"
    stamp = pd.Timestamp("2025-01-01T12:00:00Z")
    frame = pd.DataFrame({"at": [stamp, stamp], "maybe": [stamp, None]})
    frame.astype("datetime64[us, UTC]").to_parquet(path)

    evaluation = evaluate_pandera_contract_parquet_files([path], schema_class=Seen)
    assert evaluation.passed, evaluation.error


def test_datetime_column_keeps_its_instant_for_checks() -> None:
    """A check on the column sees the UTC wall time, and text still parses."""

    class Seen(DataFrameModel):
        at: datetime = Field(ge=pd.Timestamp("2025-01-01T10:00:00"))

    aware = pd.DataFrame({"at": pd.to_datetime(["2025-01-01T11:30:00+02:00"])})
    assert not evaluate_pandera_contract(aware, schema_class=Seen).passed
    text = pd.DataFrame({"at": ["2025-01-01T10:00:00"]})
    assert evaluate_pandera_contract(text, schema_class=Seen).passed


class Prices(DataFrameModel):
    price: Decimal = Field(ge=0)
    fee: pandas_engine.Decimal = Field(nullable=True, dtype_kwargs={"precision": 10, "scale": 2})


@pytest.mark.parametrize(
    "fees",
    [
        [Decimal("-12345678.120000000"), None],
        [0.1 + 0.2, float("nan")],
        [7, 12345678],
        [None, None],
    ],
)
def test_decimals_pass_when_their_column_holds_every_digit(fees: list) -> None:
    frame = pd.DataFrame({"price": [Decimal("12345678901234567.123456789"), Decimal(1)]})
    result = evaluate_pandera_contract(frame.assign(fee=fees), schema_class=Prices)
    assert result.passed, result.error


@pytest.mark.parametrize(
    "fees",
    [[Decimal("1.005"), Decimal(1)], [1.005, 1.0], [123456789, 1], ["1.00", Decimal(1)]],
)
def test_only_the_decimals_that_would_lose_digits_fail(fees: list) -> None:
    frame = pd.DataFrame({"price": [Decimal(1)] * 2, "fee": pd.Series(fees)})
    result = evaluate_pandera_contract(frame, schema_class=Prices)
    assert (result.passed, result.failed_count) == (False, 1)
    assert result.sample[0]["index"] == 0
    assert result.sample[0]["check"] == "dtype('Decimal(10, 2)')"


def test_rules_on_decimals_still_count() -> None:
    frame = pd.DataFrame({"price": [Decimal("-0.5")], "fee": [None]})
    assert not evaluate_pandera_contract(frame, schema_class=Prices).passed
