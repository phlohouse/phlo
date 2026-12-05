"""Tests for the Iceberg telemetry helper."""

from __future__ import annotations

from phlo_iceberg import telemetry as iceberg_telemetry


def test_iceberg_commit_is_a_noop_scope_without_telemetry() -> None:
    with iceberg_telemetry.iceberg_commit(table="t") as event:
        event.set(rows=1)
