"""Turning the rows of a query into the types of a Pandera schema."""

from __future__ import annotations

import pandas as pd
import pytest

pytest.importorskip("pandera")

from pandera.pandas import DataFrameModel
from pandera.typing import Series

from phlo_trino.type_mapping import apply_schema_types


class _Orders(DataFrameModel):
    plain: int
    in_a_series: Series[int]
    may_be_empty: float | None
    both: Series[float] | None
    text: Series[str]


def test_each_way_to_write_a_column_type_converts() -> None:
    raw = pd.DataFrame(
        {
            name: ["1.5" if name in {"may_be_empty", "both"} else "1"]
            for name in _Orders.__annotations__
        },
        dtype="object",
    )
    typed = apply_schema_types(raw, _Orders)
    assert pd.api.types.is_integer_dtype(typed["plain"])
    assert pd.api.types.is_integer_dtype(typed["in_a_series"])
    assert pd.api.types.is_float_dtype(typed["may_be_empty"])
    assert pd.api.types.is_float_dtype(typed["both"])
    assert typed["text"][0] == "1"
