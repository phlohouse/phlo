"""Tests for the branch telemetry helper."""

from __future__ import annotations

from phlo_dagster import telemetry as dagster_telemetry


def test_wap_branch_create_is_a_noop_scope_without_telemetry() -> None:
    with dagster_telemetry.wap_branch_create(branch="b") as event:
        event.set(rows=1)
