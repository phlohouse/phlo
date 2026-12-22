"""Create a workspace's views without running its assets (``phlo migrate stack``)."""

from __future__ import annotations

from phlo.capabilities.specs import MaterializeResult
from phlo.config.env import resolve_project_root
from phlo.plugins.base.transformation_provider import BuiltView

from phlo_transform.assets import _run_models
from phlo_transform.settings import get_settings
from phlo_transform.workspace import load_workspace


def build_views() -> list[BuiltView]:
    """Run every model that is a view."""
    root = resolve_project_root()
    settings = get_settings(root)
    workspace = load_workspace(root, settings)
    if workspace is None:
        return []
    views = {
        model.name: model for model in workspace.models if model.materialization.lower() == "view"
    }
    if not views:
        return []
    result = _run_models(workspace, views, settings, None)
    built = []
    for name, outcomes in result.outcomes.items():
        written = any(
            isinstance(outcome, MaterializeResult)
            and outcome.metadata.get("transform_status") in {"passed", "skipped", "cached"}
            for outcome in outcomes
        )
        error = None if written else (result.error or "the engine did not create it")
        built.append(BuiltView(name=name, error=error))
    return built
