"""Tests for the Trino telemetry helper."""

from __future__ import annotations

from phlo_trino import telemetry as trino_telemetry


def test_trino_query_is_a_noop_scope_without_telemetry() -> None:
    with trino_telemetry.trino_query(sql="SELECT 1") as event:
        event.set(rows=1)
