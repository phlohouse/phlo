"""Live Snowflake SQL API round trip (fakesnow in CI, or a real account).

Set ``PHLO_TEST_SNOWFLAKE_ENDPOINT`` (``fakesnow -s --port 8999`` serves
``http://127.0.0.1:8999``); for a real account also set
``PHLO_TEST_SNOWFLAKE_ACCOUNT``, ``_USER``, ``_TOKEN`` and ``_WAREHOUSE``.
"""

from __future__ import annotations

import os
from datetime import date

import pytest

from phlo_snowflake.engine import SnowflakeQueryEngine
from phlo_snowflake.settings import SnowflakeSettings

ENDPOINT = os.environ.get("PHLO_TEST_SNOWFLAKE_ENDPOINT")

# reason: needs a Snowflake SQL API endpoint (fakesnow or a real account).
pytestmark = pytest.mark.skipif(not ENDPOINT, reason="PHLO_TEST_SNOWFLAKE_ENDPOINT is not set")


def test_queries_and_previews_round_trip() -> None:
    engine = SnowflakeQueryEngine(
        settings=SnowflakeSettings(
            snowflake_account=os.environ.get("PHLO_TEST_SNOWFLAKE_ACCOUNT", "test"),
            snowflake_user=os.environ.get("PHLO_TEST_SNOWFLAKE_USER", "phlo"),
            snowflake_token=os.environ.get("PHLO_TEST_SNOWFLAKE_TOKEN", "emulator"),
            snowflake_warehouse=os.environ.get("PHLO_TEST_SNOWFLAKE_WAREHOUSE", ""),
            snowflake_endpoint=ENDPOINT or "",
        )
    )
    for sql in (
        "CREATE DATABASE IF NOT EXISTS phlo_py_e2e",
        "CREATE SCHEMA IF NOT EXISTS phlo_py_e2e.shop",
        "CREATE OR REPLACE TABLE phlo_py_e2e.shop.orders (id BIGINT, amount NUMBER(10,2), d DATE)",
        "INSERT INTO phlo_py_e2e.shop.orders VALUES (1, 2.5, '2026-09-10'), (2, 4, '2026-09-11')",
    ):
        engine.query(sql)

    rows = engine.execute("SELECT id, d FROM phlo_py_e2e.shop.orders WHERE id = ? ORDER BY id", [2])
    page = engine.preview("phlo_py_e2e.shop.orders", limit=1)

    assert rows == [[2, date(2026, 9, 11)]]
    assert page.columns == ["ID", "AMOUNT", "D"]
    assert page.rows[0]["ID"] == 1
    assert page.has_more is True
