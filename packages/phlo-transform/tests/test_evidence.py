"""Transform runs report lifecycle, relations and lineage like any other engine."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import AssetSpec
from phlo.helpers.testing import FakeRuntimeContext
from phlo.hooks.events import LineageEvent, TransformEvent

from phlo_transform import assets as assets_module
from phlo_transform.assets import build_workspace_asset_specs
from phlo_transform.binary import Invocation
from phlo_transform.evidence import CONTRIBUTION_ID, evidence_profile_contributions
from phlo_transform.plugin import TransformAssetProvider
from phlo_transform.workspace import WorkspaceTest

if TYPE_CHECKING:
    from pathlib import Path

    from phlo_transform.settings import TransformSettings


def _invocation(returncode: int = 0) -> Invocation:
    return Invocation(command=("phlo-transform",), returncode=returncode, stdout="{}", stderr="")


@pytest.fixture
def emitted(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    events: list[Any] = []

    def capture(self, event) -> None:
        events.append(event)

    # Capture at the bus so events carry the correlation the emitter resolved.
    monkeypatch.setattr("phlo.hooks.bus.HookBus.emit", capture)
    return events


def _payload(status: str = "passed") -> dict[str, Any]:
    return {
        "run_id": "run-7",
        "plan_id": "plan-7",
        "status": status,
        "counts": {"passed": 1},
        "models": [{"model": "analytics.orders", "status": status}],
        "tests": [],
    }


def test_run_reports_transform_lifecycle_relations_and_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (_payload(), _invocation())
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    list(specs["orders"].run.fn(FakeRuntimeContext(run_id="dagster-run-1")))

    transforms = [event for event in emitted if isinstance(event, TransformEvent)]
    assert [event.event_type for event in transforms] == ["transform.start", "transform.end"]
    end = transforms[-1]
    assert end.tool == "phlo-transform"
    assert end.status == "success"
    assert end.model_names == ["analytics.orders"]
    assert end.metrics["relations"] == {"orders": "analytics.orders"}
    assert end.metrics["transform_run_id"] == "run-7"
    lineage = [event for event in emitted if isinstance(event, LineageEvent)]
    assert len(lineage) == 1
    assert lineage[0].edges == [("stg_orders", "orders")]


def test_source_assets_become_lineage_edges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    bound = replace(fake_workspace, source_assets={"raw.orders": "dlt_orders"})
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: bound)
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (_payload(), _invocation())
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    list(specs["stg_orders"].run.fn(FakeRuntimeContext()))

    lineage = [event for event in emitted if isinstance(event, LineageEvent)]
    assert lineage[0].edges == [("dlt_orders", "stg_orders")]


def test_loads_that_declare_the_table_become_dependencies_and_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    """Nobody names the load: the graph and the reported lineage both find it."""
    registry = CapabilityRegistry()
    monkeypatch.setattr("phlo.capabilities.registry._GLOBAL_REGISTRY", registry)
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (_payload(), _invocation())
    )
    load = AssetSpec(
        key="any_load", group=None, description=None, metadata={"phlo/relation": "raw.orders"}
    )
    for spec in (*build_workspace_asset_specs(tmp_path, transform_settings), load):
        registry.register("asset", spec)
    specs = {spec.key: spec for spec in registry.list("asset")}

    assert specs["stg_orders"].deps == ["any_load"]
    assert specs["orders"].deps == ["stg_orders"]

    list(specs["stg_orders"].run.fn(FakeRuntimeContext()))

    lineage = [event for event in emitted if isinstance(event, LineageEvent)]
    assert lineage[0].edges == [("any_load", "stg_orders")]
    assert lineage[0].metadata["tables_read"] == {"stg_orders": {"any_load": ["raw.orders"]}}


def test_failed_run_reports_failure_and_no_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    monkeypatch.setattr(
        assets_module,
        "run_json",
        lambda *args, **kwargs: (_payload("failed"), _invocation(1)),
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    list(specs["orders"].run.fn(FakeRuntimeContext()))

    end = [event for event in emitted if isinstance(event, TransformEvent)][-1]
    assert end.status == "failure"
    assert "status failed" in (end.error or "")
    assert not [event for event in emitted if isinstance(event, LineageEvent)]


def test_a_run_that_fails_reports_the_lineage_of_what_it_built(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    staging, orders = fake_workspace.models
    other = replace(orders, name="analytics.other", target="analytics.other")
    workspace = replace(fake_workspace, models=(staging, orders, other), tests=())
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    payload = _payload("failed")
    payload["models"].append({"model": "analytics.other", "status": "passed"})
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation(1))
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    specs["orders"].run.group.fn(FakeRuntimeContext(), frozenset({"orders", "other"}))

    [lineage] = [event for event in emitted if isinstance(event, LineageEvent)]
    assert lineage.edges == [("stg_orders", "other")]
    # What it reads is named by its table too, though this run did not build it.
    assert lineage.metadata["relations"] == {
        "other": "analytics.other",
        "stg_orders": staging.target,
    }


def test_the_end_of_a_run_names_the_checks_of_each_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    staging, orders = fake_workspace.models
    tests = tuple(
        WorkspaceTest(id=name, name=name, targets=(orders.name,))
        for name in ("orders.unique_id", "orders.no_refunds", "orders.never_ran")
    )
    workspace = replace(fake_workspace, tests=tests)
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    payload = _payload("failed")
    payload["models"][0]["status"] = "passed"
    payload["tests"] = [
        {"test": "orders.unique_id", "status": "passed"},
        {"test": "orders.no_refunds", "status": "failed", "row_count": 2},
        {"test": "orders.never_ran", "status": "blocked"},
    ]
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation(1))
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    list(specs["orders"].run.fn(FakeRuntimeContext()))

    [end] = [
        event
        for event in emitted
        if isinstance(event, TransformEvent) and event.event_type == "transform.end"
    ]
    assert end.metrics["quality_checks"] == {
        "orders": [
            {"check_name": "orders_unique_id", "passed": True, "severity": "error"},
            {"check_name": "orders_no_refunds", "passed": False, "severity": "error"},
        ]
    }


def test_engine_crash_still_ends_the_transform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    def crash(*args, **kwargs):
        raise OSError("binary vanished")

    monkeypatch.setattr(assets_module, "run_json", crash)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    with pytest.raises(OSError):
        list(specs["orders"].run.fn(FakeRuntimeContext()))

    end = [event for event in emitted if isinstance(event, TransformEvent)][-1]
    assert (end.event_type, end.status, end.error) == (
        "transform.end",
        "failure",
        "binary vanished",
    )


def test_provider_declares_the_wap_transform_contribution() -> None:
    specs = TransformAssetProvider().get_evidence_profile_contributions()
    assert [spec.name for spec in specs] == [CONTRIBUTION_ID]
    contribution = evidence_profile_contributions()[0].provider
    assert contribution.provider == "transform"
    assert contribution.profile_id == "wap"
    assert [stage.stage_type for stage in contribution.stages] == ["transform"]
    assert [record.family for record in contribution.required_records] == ["artifact"]


def test_events_carry_the_project_and_attempt_the_evidence_store_needs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
    emitted: list[Any],
) -> None:
    """The run-evidence recorder drops events without a project, so every event carries one."""
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (_payload(), _invocation())
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    runtime = FakeRuntimeContext(
        run_id="dagster-run-1",
        tags={"phlo/project_id": "lakehouse", "phlo/attempt": "2"},
    )

    list(specs["orders"].run.fn(runtime))

    # Log records reach the bus too when an earlier test bridged logging into it.
    evidence = [event for event in emitted if event.event_type != "log.record"]
    assert evidence
    for event in evidence:
        assert event.correlation.project_id == "lakehouse"
        assert event.correlation.run_id == "dagster-run-1"
        assert event.correlation.attempt == 2


def test_events_declare_the_transform_provider_and_record_the_run_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    """The WAP profile matches stages by provider and needs one transform artifact."""
    from phlo.run_evidence import SQLiteRunEvidenceStore
    from phlo.run_evidence.declared import declared_evidence_providers
    from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider

    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    monkeypatch.setattr(
        "phlo.hooks.bus.HookBus.emit", lambda self, event: recorder._handle_event(event)
    )
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (_payload(), _invocation())
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    runtime = FakeRuntimeContext(run_id="dagster-run-1", tags={"phlo/project_id": "lakehouse"})

    list(specs["orders"].run.fn(runtime))

    assert declared_evidence_providers(specs["orders"].tags) == {"transform"}
    stages = store.list_stages("lakehouse", "dagster-run-1")
    assert {(stage["stage_type"], stage["provider"]) for stage in stages} >= {
        ("transform", "transform"),
        ("lineage", "transform"),
    }
    (artifact,) = store.list_artifacts("lakehouse", "dagster-run-1")
    assert artifact["artifact_kind"] == "transform_run_report"


def test_built_relations_are_the_runs_output_tables():
    from phlo_transform.evidence import _built_relations

    report = {
        "models": [
            {
                "model": "analytics.stg_events",
                "status": "passed",
                "target": '"iceberg_pipeline-run-x".analytics.stg_events',
            },
            {"model": "analytics.broken", "status": "failed", "target": "iceberg.analytics.b"},
        ]
    }

    resources = _built_relations(report, "project")

    assert [(r["table_name"], r["catalog"]) for r in resources] == [
        ("analytics.stg_events", "iceberg_pipeline-run-x")
    ]
