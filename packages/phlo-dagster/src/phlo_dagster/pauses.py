"""Which assets a person took off their schedule, by pausing what starts them.

The sensors that load missed days and send alerts run beside the schedules, so
they have to look for themselves whether a schedule is on.
"""

from __future__ import annotations

from typing import Any

import dagster as dg
from dagster._core.scheduler.instigation import InstigatorStatus


def _starters(repository: Any) -> dict[str, dg.SensorDefinition | dg.ScheduleDefinition]:
    """The automation sensors and schedules of the project, by name."""
    sensors = [
        sensor
        for sensor in repository.sensor_defs
        if isinstance(sensor, dg.AutomationConditionSensorDefinition)
    ]
    return {starter.name: starter for starter in [*sensors, *repository.schedule_defs]}


def _starts(starter: Any, repository: Any) -> set[dg.AssetKey]:
    if isinstance(starter, dg.AutomationConditionSensorDefinition):
        return set(starter.asset_selection.resolve(repository.asset_graph, allow_missing=True))
    return set(repository.get_job(starter.job_name).asset_layer.selected_asset_keys)


def paused_assets(instance: dg.DagsterInstance, repository: Any) -> set[dg.AssetKey]:
    """The assets that only paused sensors and schedules start."""
    if repository is None:
        return set()
    states = {state.instigator_name: state.status for state in instance.all_instigator_state()}
    paused: set[dg.AssetKey] = set()
    running: list[Any] = []
    for name, starter in _starters(repository).items():
        status = states.get(name, InstigatorStatus.DECLARED_IN_CODE)
        if status == InstigatorStatus.DECLARED_IN_CODE:
            on = starter.default_status.value == InstigatorStatus.RUNNING.value
        else:
            on = status == InstigatorStatus.RUNNING
        if on:
            running.append(starter)
        else:
            paused |= _starts(starter, repository)
    for starter in running if paused else ():
        paused -= _starts(starter, repository)
    return paused
