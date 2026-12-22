"""The workspace's views are created without running its tables."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import MaterializeResult
from phlo.plugins.base.transformation_provider import BuiltView

from phlo_transform import views
from phlo_transform.plugin import TransformProvider


def _outcome(status: str) -> MaterializeResult:
    return MaterializeResult(metadata={"transform_status": status})


@pytest.mark.parametrize(
    ("outcomes", "error", "expected"),
    [
        ([_outcome("passed")], None, None),
        ([_outcome("cached")], None, None),
        ([], "engine stopped", "engine stopped"),
        ([_outcome("failed")], None, "the engine did not create it"),
    ],
)
def test_only_views_are_run_and_each_failure_is_named(
    monkeypatch, transform_settings, fake_workspace, outcomes, error, expected
) -> None:
    ran: list[str] = []

    def run(_workspace, selected, _settings, _runtime):
        ran.extend(selected)
        return SimpleNamespace(outcomes=dict.fromkeys(selected, outcomes), error=error)

    monkeypatch.setattr(views, "load_workspace", lambda *_args: fake_workspace)
    monkeypatch.setattr(views, "_run_models", run)
    assert TransformProvider().get_view_builder()() == [
        BuiltView("analytics.stg_orders", error=expected)
    ]
    assert ran == ["analytics.stg_orders"]


def test_a_project_without_a_workspace_has_no_views(monkeypatch, transform_settings) -> None:
    monkeypatch.setattr(views, "load_workspace", lambda *_args: None)
    assert views.build_views() == []


def test_views_are_created_on_the_projects_query_engine(
    monkeypatch, transform_settings, fake_workspace
) -> None:
    asked: list[bool] = []

    def invocation(runtime, _settings, *, discover, binary):
        asked.append(discover)
        return ["--adapter", "trino"], {}

    ran: list[list[str]] = []

    def run(_binary, args, **_options):
        ran.append(args)
        return {"status": "passed", "models": []}, SimpleNamespace(ok=True, returncode=0)

    monkeypatch.setattr(views, "load_workspace", lambda *_args: fake_workspace)
    monkeypatch.setattr("phlo_transform.assets.adapter_invocation", invocation)
    monkeypatch.setattr("phlo_transform.assets.run_json", run)
    views.build_views()
    # Without discovery the engine would fall back to a local scratch database.
    assert asked == [True]
    assert ran[0][:3] == ["run", "--select", "analytics.stg_orders"]
    assert ran[0][-2:] == ["--adapter", "trino"]
