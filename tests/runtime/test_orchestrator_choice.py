"""Choosing an orchestrator: inference, ``phlo init --orchestrator`` and CLI commands."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import click
import pytest

from phlo.cli.templates.stacks import apply_orchestrator
from phlo.orchestrators import selection

pytestmark = pytest.mark.core_regression


@pytest.fixture
def unconfigured(monkeypatch):
    monkeypatch.setattr(selection, "_configured_name", lambda: None)

    def install(*names):
        def entry_points_for_group(group):
            return [SimpleNamespace(name=name) for name in names]

        # The suite's plugin-discovery reset clears this function's cache.
        entry_points_for_group.cache_clear = lambda: None
        monkeypatch.setattr(
            "phlo.plugins.discovery._entry_points.entry_points_for_group", entry_points_for_group
        )

    return install


def test_explicit_name_wins(unconfigured):
    unconfigured("dagster", "airflow")
    assert selection.active_orchestrator_name(" airflow ") == "airflow"


def test_the_only_installed_orchestrator_is_active(unconfigured):
    unconfigured("airflow")
    assert selection.active_orchestrator_name() == "airflow"


def test_several_installed_fall_back_to_dagster(unconfigured):
    unconfigured("dagster", "airflow")
    assert selection.active_orchestrator_name() == "dagster"


def test_configured_name_wins(monkeypatch, unconfigured):
    unconfigured("dagster")
    monkeypatch.setattr(selection, "_configured_name", lambda: "airflow")
    assert selection.active_orchestrator_name() == "airflow"


def _project(tmp_path: Path, extras: str) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\ndependencies = ["phlo[{extras}]>=0.20"]\n', encoding="utf-8"
    )
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    return tmp_path


def test_init_airflow_swaps_dagster_out(tmp_path):
    project = _project(tmp_path, "defaults,dbt")
    apply_orchestrator(project, "airflow")
    assert '"phlo[lakehouse-core,dbt,airflow]>=0.20"' in (project / "pyproject.toml").read_text()
    assert "PHLO_ORCHESTRATOR: airflow" in (project / "phlo.yaml").read_text()


def test_init_dagster_changes_nothing(tmp_path):
    project = _project(tmp_path, "defaults")
    apply_orchestrator(project, "dagster")
    assert '"phlo[defaults]>=0.20"' in (project / "pyproject.toml").read_text()
    assert "PHLO_ORCHESTRATOR" not in (project / "phlo.yaml").read_text()


def test_init_refuses_a_template_without_a_core_twin(tmp_path):
    with pytest.raises(ValueError, match="orchestrator-free"):
        apply_orchestrator(_project(tmp_path, "custom"), "airflow")


def test_only_the_active_orchestrators_commands_are_added(monkeypatch):
    from phlo.cli import main as cli_main

    def plugin(name, orchestrator, command_name):
        command = click.Command(command_name, help=name)
        return SimpleNamespace(
            orchestrator=orchestrator,
            metadata=SimpleNamespace(name=name),
            get_cli_commands=lambda: [command],
        )

    plugins = {
        "dagster": plugin("dagster", "dagster", "materialize"),
        "airflow": plugin("airflow", "airflow", "materialize"),
        "other": plugin("other", None, "other-command"),
    }
    registry = SimpleNamespace(get=lambda kind, name: plugins.get(name))
    monkeypatch.setattr("phlo.plugins.discovery.registry.get_global_registry", lambda: registry)
    monkeypatch.setattr(selection, "active_orchestrator_name", lambda name=None: "airflow")
    group = click.Group("phlo")
    group.lazy_commands = {}
    monkeypatch.setattr(cli_main, "cli", group)
    cli_main._add_plugin_commands(["dagster", "airflow", "other"])
    assert group.commands["materialize"].help == "airflow"
    assert "other-command" in group.commands


def test_short_run_ids_tell_airflow_runs_apart(tmp_path):
    from phlo.runs.journal import short_run_id

    dagster = "1f3f59e2-aaaa-bbbb-cccc-000000000000"
    assert short_run_id(dagster) == "1f3f59e2"
    first = short_run_id("manual__2026-12-16T23:30:59.453980+00:00")
    second = short_run_id("manual__2026-12-16T23:31:09.607892+00:00")
    assert first != second and len(first) == 8
