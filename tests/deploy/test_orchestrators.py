"""Every orchestrator phlo ships can hold its runs for a deploy."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.interfaces import CodeDeployOrchestrator
from phlo.orchestrators.selection import get_active_orchestrator

if TYPE_CHECKING:
    from collections.abc import Mapping


class Project:
    """Answers as a project with one run going and three assets would."""

    root = Path()
    hold_id = "hold"

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        assert importlib.util.find_spec(module) is not None
        self.asked.append(arguments)
        return {"running": ["orders"], "assets": 3}


@pytest.mark.parametrize(
    ("name", "starters", "asked"),
    [
        ("dagster", ("dagster-daemon",), [("running",), ("load",)]),
        ("dbos", (), [("running", "hold"), ("load",)]),
        ("airflow", ("airflow-dag-processor",), [("hold",), ("release",), ("load",)]),
    ],
)
def test_an_orchestrator_holds_releases_and_loads(
    name: str, starters: tuple[str, ...], asked: list[tuple[str, ...]]
) -> None:
    pytest.importorskip(f"phlo_{name}")
    orchestrator = get_active_orchestrator(name)
    assert isinstance(orchestrator, CodeDeployOrchestrator)
    assert tuple(orchestrator.services_starting_runs()) == starters
    project = Project()
    assert list(orchestrator.hold_runs(project)) == ["orders"]
    orchestrator.release_runs(project)
    assert orchestrator.loaded_assets(project) == 3
    assert project.asked == asked
