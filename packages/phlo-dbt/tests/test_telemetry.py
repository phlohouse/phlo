"""Tests for the dbt telemetry helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

import phlo.telemetry as phlo_observe

from phlo_dbt import telemetry as dbt_telemetry

if TYPE_CHECKING:
    import pytest


def test_nested_dbt_results_keep_ambient_run(monkeypatch: pytest.MonkeyPatch) -> None:
    emitted: list[tuple[str, dict[str, object]]] = []
    payloads = [
        {
            "event": "dbt.invocation",
            "category": "pipeline",
            "outcome": "success",
            "correlation": {"run_id": "dbt-1", "invocation_id": "dbt-1"},
            "entities": {"run": "run://dbt/dbt-1"},
            "attributes": {"results_count": 1},
        }
    ]

    monkeypatch.setattr(phlo_observe, "_sdk_module", lambda: object())
    monkeypatch.setattr(phlo_observe, "configure", lambda: True)
    monkeypatch.setattr(phlo_observe, "ambient_run_id", lambda: "dagster-1")
    monkeypatch.setattr(phlo_observe, "run_entity_id", lambda: "run://dagster/dagster-1")
    monkeypatch.setattr(
        phlo_observe,
        "_import_optional",
        lambda _module, attr=None: (
            (lambda _document: payloads) if attr == "run_results_events" else (lambda _document: 0)
        ),
    )
    monkeypatch.setattr(
        phlo_observe,
        "emit",
        lambda name, **kwargs: emitted.append((name, kwargs)),
    )

    assert dbt_telemetry.emit_dbt_run_results({"results": []}) == 1
    assert emitted == [
        (
            "transform.invocation",
            {
                "category": "pipeline",
                "severity": None,
                "outcome": "success",
                "duration_ms": None,
                "attributes": {"results_count": 1},
                "correlation": {"invocation_id": "dbt-1"},
                "entities": {"run": "run://dagster/dagster-1"},
                "producer": "dbt",
            },
        )
    ]


def test_dbt_results_never_raise() -> None:
    dbt_telemetry.emit_dbt_run_results({"results": []})
