"""Plain rows returned by an ingestion asset become a DLT resource named after the table."""

from __future__ import annotations

import dlt
import pandas as pd
import pyarrow as pa

from phlo_dlt.dlt_helpers import rows_as_resource


def test_a_list_of_dicts_is_named_without_a_table_schema() -> None:
    resource = rows_as_resource([{"id": 1}], None, "orders")
    assert resource.name == "orders"
    assert list(resource) == [{"id": 1}]


def test_a_dataframe_is_named_after_the_table() -> None:
    resource = rows_as_resource(pd.DataFrame({"id": [1]}), pa.schema([("id", pa.int64())]), "t")
    assert resource.name == "t"


def test_rows_get_the_arrow_schema_column_types() -> None:
    schema = pa.schema([("code", pa.string())])
    resource = rows_as_resource([{"code": "2026-01-01"}], schema, "codes")
    assert resource.columns["code"]["data_type"] == "text"


def test_dlt_objects_and_non_rows_are_left_alone() -> None:
    existing = dlt.resource([{"id": 1}], name="mine")
    assert rows_as_resource(existing, None, "t") is existing
    assert rows_as_resource(None, None, "t") is None
    assert rows_as_resource("text", None, "t") == "text"
