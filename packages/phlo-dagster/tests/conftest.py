"""Makes sibling test helper modules importable.

Inserts the tests directory at the front of ``sys.path`` before collection so
local fixture modules resolve without installation.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

TEST_DIR = str(Path(__file__).parent)
if TEST_DIR not in sys.path:
    sys.path.insert(0, TEST_DIR)


@pytest.fixture(autouse=True)
def _no_launching_user(monkeypatch):
    """Keep the host user out of launched commands and tags unless a test sets one."""
    from phlo_dagster import materialization_command

    monkeypatch.setattr(materialization_command, "launched_by", lambda: None)


@pytest.fixture(autouse=True)
def _launch_wap_in_process(monkeypatch):
    """Tests drive the WAP launcher itself, as it runs inside the stack network."""
    monkeypatch.setattr("phlo_dagster.cli_materialize.in_stack_network", lambda: True)


@pytest.fixture(autouse=True)
def _wap_config_follows_the_package_export(monkeypatch):
    """Shared WAP code reads ``phlo.infrastructure.config``; tests patch the package export."""
    import phlo.infrastructure
    from phlo.infrastructure import config

    monkeypatch.setattr(
        config,
        "load_wap_config",
        lambda *args, **kwargs: phlo.infrastructure.load_wap_config(*args, **kwargs),
    )


@pytest.fixture
def synthetic_wap_context(monkeypatch):
    """Routing context for existing isolated CLI, telemetry and lifecycle fakes.

    Real environment/backend/origin enforcement is exercised without this
    fixture in test_wap_environment.py.
    """
    import phlo.infrastructure
    from phlo.orchestrators.wap import context as wap_context
    from phlo.orchestrators.wap import launch as wap_launch
    from phlo.orchestrators.wap import promotion as wap_sensors

    context = wap_context.WapContext("test", "main", "phlo_dagster", "a" * 64)
    # Sensors re-read project policy each tick; these fakes model enabled WAP.
    monkeypatch.setattr(wap_sensors, "_wap_disabled_skip", lambda *_: None)
    monkeypatch.setattr(
        wap_context,
        "select_wap_target",
        lambda *a: (
            "test",
            SimpleNamespace(dagster_location=context.location, nessie_ref=context.target_ref),
        ),
    )

    def resolved_context(*args, **kwargs):
        return replace(context, strategy=phlo.infrastructure.load_wap_config().strategy)

    monkeypatch.setattr(wap_context, "resolve_wap_context", resolved_context)
    monkeypatch.setattr(wap_launch, "resolve_wap_context", resolved_context)
    monkeypatch.setattr(wap_context, "run_location", lambda run: context.location)
    monkeypatch.setattr(
        wap_context,
        "resolve_capability",
        lambda *a, **k: SimpleNamespace(provider=wap_sensors._load_wap_catalog()),
    )
    return context


@pytest.fixture(autouse=True)
def _wap_selection_is_the_named_asset(monkeypatch):
    """WAP launches resolve their selection against Dagster's asset graph.

    CLI fakes have no Dagster: a selection resolves to the one partitioned
    asset it names. test_wap_selection.py resolves real selections.
    """
    from phlo_dagster.wap_selection import WapSelection

    async def resolve(*, selection, **_kwargs):
        return WapSelection(keys=(selection,), partitioned_keys=(selection,))

    for module in ("phlo_dagster.cli_materialize", "phlo_dagster.cli_backfill"):
        monkeypatch.setattr(f"{module}.resolve_wap_selection", resolve)


@pytest.fixture(autouse=True)
def _launchers_run_in_the_stack(monkeypatch):
    """CLI fakes model a launcher inside the stack network, unless a test says otherwise."""
    monkeypatch.setattr("phlo_dagster.cli_materialize.in_stack_network", lambda: True)


@pytest.fixture(autouse=True)
def _partitions_carry_no_run_config(monkeypatch):
    """CLI and sensor fakes have no Dagster to ask for a partition's run config.

    test_wap_launch.py checks the lookup itself.
    """

    async def no_config(**_kwargs):
        return {}

    monkeypatch.setattr("phlo_dagster.wap_launch.partition_run_config", no_config)


@pytest.fixture
def turn():
    """Turn a sensor or schedule on or off, as a person does in Dagster or Observatory."""
    from dagster._core.definitions.run_request import InstigatorType
    from dagster._core.remote_origin import (
        RegisteredCodeLocationOrigin,
        RemoteInstigatorOrigin,
        RemoteRepositoryOrigin,
    )
    from dagster._core.scheduler.instigation import (
        InstigatorState,
        InstigatorStatus,
        ScheduleInstigatorData,
    )

    def turn(instance, repository, name: str, *, on: bool) -> None:
        schedules = {schedule.name: schedule for schedule in repository.schedule_defs}
        schedule = schedules.get(name)
        origin = RemoteInstigatorOrigin(
            RemoteRepositoryOrigin(RegisteredCodeLocationOrigin("project"), repository.name), name
        )
        state = InstigatorState(
            origin,
            InstigatorType.SCHEDULE if schedule else InstigatorType.SENSOR,
            InstigatorStatus.RUNNING if on else InstigatorStatus.STOPPED,
            ScheduleInstigatorData(schedule.cron_schedule) if schedule else None,
        )
        known = instance.get_instigator_state(origin.get_id(), state.selector_id)
        (instance.update_instigator_state if known else instance.add_instigator_state)(state)

    return turn


@pytest.fixture
def turn_off(tmp_path, monkeypatch):
    """Turns assets off in the project's files."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "descriptions").mkdir()

    def turn(*keys: str) -> None:
        for key in keys:
            text = f"table: {key}\nturned_off: true\n"
            (tmp_path / f"descriptions/{key.replace('/', '_')}.yml").write_text(text)

    return turn
