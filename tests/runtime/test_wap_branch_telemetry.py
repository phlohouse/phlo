"""Tests for the branch telemetry helper."""

from __future__ import annotations

import phlo.telemetry as phlo_telemetry


def test_wap_branch_create_is_a_noop_scope_without_telemetry() -> None:
    with phlo_telemetry.wap_branch_create(branch="b") as event:
        event.set(rows=1)
