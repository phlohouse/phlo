"""The ingestion decorator accepts the shared retention policy and records it."""

import pytest
from pandera.pandas import DataFrameModel

pytest.importorskip("pyiceberg")

from phlo.exceptions import PhloConfigError

from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets, phlo_ingestion


class Reading(DataFrameModel):
    id: int


@pytest.fixture(autouse=True)
def _clear() -> None:
    clear_ingestion_assets()


def _declare(**policy):
    @phlo_ingestion(
        table_name="events", unique_key="id", group="ingest", validation_schema=Reading, **policy
    )
    def events(partition_date: str):
        return object()

    return get_ingestion_assets()[0]


def test_default_records_nothing() -> None:
    assert "phlo/retention" not in _declare().metadata


def test_policy_is_recorded_against_the_landed_table() -> None:
    asset = _declare(retention={"column": "event_ts", "keep": "400d", "snapshots": "30d"})
    assert asset.metadata["phlo/retention"] == {
        "column": "event_ts",
        "keep": "400d",
        "snapshots": "30d",
        "tables": ["raw.events"],
    }


def test_a_bad_policy_fails_at_decoration() -> None:
    with pytest.raises(PhloConfigError, match="keep"):
        _declare(retention={"column": "event_ts"})
