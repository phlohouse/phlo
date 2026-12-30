"""dbt's build artifacts join the transform stage its own events opened."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.hooks.emitters import TransformEventContext, TransformEventEmitter
from phlo.hooks.events import HookCorrelation
from phlo.run_evidence import SQLiteRunEvidenceStore
from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider

from phlo_dbt import evidence

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_build_artifacts_attach_to_the_dbt_transform_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A second stage record with another tool was refused as a different replay."""
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    bus = type("Bus", (), {"emit": lambda self, event: recorder._handle_event(event)})()
    monkeypatch.setattr("phlo.run_evidence.emit.get_hook_bus", lambda: bus)
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / "run_results.json").write_text("{}", encoding="utf-8")

    TransformEventEmitter(
        TransformEventContext(
            tool="dbt",
            project_dir=str(tmp_path),
            asset_key="events_mart",
            project_id="project",
            run_id="run",
            evidence_provider=evidence.EVIDENCE_PROVIDER,
            correlation=HookCorrelation(
                project_id="project", run_id="run", attempt=1, asset_key="events_mart"
            ),
        ),
        hook_bus=bus,
    ).emit_end(status="success")
    evidence.emit_build_artifacts(
        project_id="project",
        run_id="run",
        attempt=1,
        asset_key="events_mart",
        artifact_path=tmp_path,
        status="success",
    )

    (stage,) = store.list_stages("project", "run")
    assert (stage["stage_type"], stage["provider"], stage["tool"]) == ("transform", "dbt", "dbt")
    artifacts = store.list_artifacts("project", "run")
    assert sorted(item["artifact_kind"] for item in artifacts) == [
        "dbt_manifest",
        "dbt_run_results",
    ]


def test_two_builds_in_one_run_keep_the_artifacts_of_both(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Seeds and models can be two dbt builds of one run; the second was refused as a replay."""
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    bus = type("Bus", (), {"emit": lambda self, event: recorder._handle_event(event)})()
    monkeypatch.setattr("phlo.run_evidence.emit.get_hook_bus", lambda: bus)

    for build in ("group_seeds", "group_models"):
        folder = tmp_path / build
        folder.mkdir()
        (folder / "manifest.json").write_text(f'{{"build": "{build}"}}', encoding="utf-8")
        evidence.emit_build_artifacts(
            project_id="project",
            run_id="run",
            attempt=1,
            asset_key=None,
            artifact_path=folder,
            status="success",
        )

    assert len(store.list_artifacts("project", "run")) == 2
