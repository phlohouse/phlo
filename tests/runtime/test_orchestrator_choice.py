"""Choosing an orchestrator: inference and CLI commands."""

from __future__ import annotations

from types import SimpleNamespace

import click
import pytest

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
    of_a_dag = short_run_id("phlo_orders~manual__2026-12-16T23:30:59.453980+00:00")
    assert not of_a_dag.startswith("phlo") and of_a_dag != first
    assert first != second and len(first) == 8
