"""Tests for the dlt telemetry helpers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import phlo.telemetry as phlo_observe

from phlo_dlt import telemetry as dlt_telemetry


def test_nested_dlt_run_uses_non_terminal_stage_event(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    pipeline = SimpleNamespace(
        pipeline_name="users",
        destination_name="filesystem",
        dataset_name="staging",
    )
    scope = object()
    monkeypatch.setattr(
        phlo_observe,
        "observe",
        lambda name, **kwargs: calls.append((name, kwargs)) or scope,
    )

    assert dlt_telemetry.dlt_pipeline_run(pipeline) is scope
    assert calls == [
        (
            "ingestion.stage",
            {
                "category": "pipeline",
                "attributes": {
                    "pipeline_name": "users",
                    "destination": "filesystem",
                    "dataset_name": "staging",
                },
                "correlation": {"pipeline": "users"},
                "producer": "dlt",
            },
        )
    ]


def test_null_scopes_are_usable_and_propagate_errors() -> None:
    with dlt_telemetry.dlt_pipeline_scope(object()):
        pass
    assert dlt_telemetry.dlt_load_info_attributes(object()) == {}
    with pytest.raises(RuntimeError, match="boom"), dlt_telemetry.dlt_pipeline_run(object()):
        raise RuntimeError("boom")
