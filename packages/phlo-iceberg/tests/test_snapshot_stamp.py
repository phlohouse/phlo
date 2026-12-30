"""Snapshots phlo writes say which run and step wrote them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo_iceberg import tables

if TYPE_CHECKING:
    import pytest


def test_snapshot_stamp_names_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tables.phlo_observe, "work_stamp", lambda: {"run_id": "run-1", "asset": "raw.orders"}
    )
    assert tables._snapshot_stamp() == {
        "snapshot_properties": {"phlo.run_id": "run-1", "phlo.asset": "raw.orders"}
    }


def test_no_stamp_outside_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tables.phlo_observe, "work_stamp", dict)
    assert tables._snapshot_stamp() == {}
