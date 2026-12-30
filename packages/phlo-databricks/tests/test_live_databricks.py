"""Live test: a Databricks SQL warehouse as a source and destination of a fresh lakehouse.

Runs :class:`~phlo_testing.warehouse_emulators.round_trip.WarehouseRoundTrip`
against phlo's DuckDB-backed SQL warehouse emulator, answering Databricks'
Thrift protocol as ``dbc-phlo-live.cloud.databricks.com`` on the stack's
network, with a personal access token kept as a project secret. Volumes are
an emulator gap, so the connection loads row by row
(``sling: {use_bulk: false}``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo_testing.warehouse_emulators import DATABRICKS_HOST, DATABRICKS_HTTP_PATH
from phlo_testing.warehouse_emulators.round_trip import (
    WarehouseCase,
    WarehouseRoundTrip,
    warehouse_project,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from phlo_testing.live import LiveProject

pytestmark = [pytest.mark.integration, pytest.mark.live]

CASE = WarehouseCase(
    kind="databricks",
    package="phlo-databricks",
    connection={
        "type": "databricks",
        "host": DATABRICKS_HOST,
        "http_path": DATABRICKS_HTTP_PATH,
        "catalog": "workspace",
        "schema": "shop",
        "token": "${DATABRICKS_TOKEN}",
        "sling": {"use_bulk": False},
    },
    secrets={"DATABRICKS_TOKEN": "live-token"},
    types=("BIGINT", "STRING", "DOUBLE"),
    prepare=("CREATE SCHEMA IF NOT EXISTS shop", "CREATE SCHEMA IF NOT EXISTS client"),
)


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with warehouse_project(CASE) as project:
        yield project


class TestDatabricksRoundTrip(WarehouseRoundTrip):
    case = CASE
