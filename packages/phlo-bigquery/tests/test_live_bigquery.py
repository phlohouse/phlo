"""Live test: a BigQuery project as a source and destination of a fresh lakehouse.

Runs :class:`~phlo_testing.warehouse_emulators.round_trip.WarehouseRoundTrip`
against goccy's BigQuery emulator, answering as ``bigquery.googleapis.com``
(and Google's token service) on the stack's network, with a service account
key kept as a project secret. The emulator cannot read compressed CSV loads,
so Sling sends Parquet (``sling: {format: parquet}``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo_testing.warehouse_emulators import BIGQUERY_PROJECT, service_account_key
from phlo_testing.warehouse_emulators.round_trip import (
    EXPORT_SCHEMA,
    SOURCE_SCHEMA,
    WarehouseCase,
    WarehouseRoundTrip,
    warehouse_project,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from phlo_testing.live import LiveProject

pytestmark = [pytest.mark.integration, pytest.mark.live]

CASE = WarehouseCase(
    kind="bigquery",
    package="phlo-bigquery",
    connection={
        "type": "bigquery",
        "project": BIGQUERY_PROJECT,
        "dataset": SOURCE_SCHEMA,
        "key": "${BIGQUERY_KEY}",
        "sling": {"format": "parquet"},
    },
    secrets={"BIGQUERY_KEY": service_account_key()},
    types=("INT64", "STRING", "FLOAT64"),
    bigquery_datasets=(SOURCE_SCHEMA, EXPORT_SCHEMA),
)


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with warehouse_project(CASE) as project:
        yield project


class TestBigQueryRoundTrip(WarehouseRoundTrip):
    case = CASE
