"""Live test: a Snowflake account as a source and destination of a fresh lakehouse.

Runs :class:`~phlo_testing.warehouse_emulators.round_trip.WarehouseRoundTrip`
against fakesnow, answering as ``phlo-live.snowflakecomputing.com`` on the
stack's network. Stages are an emulator gap, so the connection loads row by
row (``sling: {use_bulk: false}``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo_testing.warehouse_emulators import SNOWFLAKE_ACCOUNT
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
    kind="snowflake",
    package="phlo-snowflake",
    connection={
        "type": "snowflake",
        "account": SNOWFLAKE_ACCOUNT,
        "user": "loader",
        "warehouse": "loading",
        "database": "analytics",
        "schema": "shop",
        "token": "${SNOWFLAKE_TOKEN}",
        "sling": {"use_bulk": False},
    },
    secrets={"SNOWFLAKE_TOKEN": "live-token"},
    types=("BIGINT", "VARCHAR", "DOUBLE"),
    prepare=("CREATE SCHEMA IF NOT EXISTS shop", "CREATE SCHEMA IF NOT EXISTS client"),
    upper_identifiers=True,
)


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with warehouse_project(CASE) as project:
        yield project


class TestSnowflakeRoundTrip(WarehouseRoundTrip):
    case = CASE
