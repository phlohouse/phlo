"""The project a launch runs, and the plan that says what the launch does.

The plan is plain JSON, decided once when the launch is created and stored
with it. A launch that is resumed therefore runs what was asked for at the
time, in the same order, whatever the schedule or selection would say now.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec, RunGroupSpec
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.asset_schedules import built_before
from phlo.orchestrators.asset_selection import SelectionError, partition_batches, reachable
from phlo.orchestrators.grouping import group_asset_specs
from phlo.orchestrators.partition_keys import DAILY_START_DATE
from phlo.orchestrators.partition_windows import scheduled_partition_key
from phlo.orchestrators.results import checks_by_asset

_RUN_NAMESPACE = uuid.UUID("5b0c2c4e-3a0f-4a53-9a63-0f6f0a9d6c11")


@dataclass(frozen=True)
class Project:
    """A project's assets as units: one asset, or a provider group that runs together."""

    assets: dict[str, AssetSpec]
    checks: dict[str, list[AssetCheckSpec]]
    resources: dict[str, Any]
    units: list[list[AssetSpec]] = field(default_factory=list)

    @classmethod
    def from_specs(
        cls,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> Project:
        """Index the specs, refusing assets declared twice."""
        asset_list = list(assets)
        return cls(
            assets={spec.key: spec for spec in asset_list},
            checks=checks_by_asset(asset_list, checks),
            resources={resource.name: resource.resource for resource in resources},
            units=group_asset_specs(asset_list),
        )

    def group_of(self, keys: Sequence[str]) -> RunGroupSpec:
        """The provider group that builds ``keys`` together."""
        run = self.assets[keys[0]].run
        if run is None or run.group is None:
            raise PhloConfigError(message=f"{', '.join(keys)} no longer run as one group")
        return run.group


def load_environment() -> Path:
    """Put the project's environment in this process; returns the project's folder.

    Settings are read from it, so this comes before the run database is opened.
    """
    from phlo.config.env import load_project_env, resolve_project_root

    root: Path = resolve_project_root(None)
    os.environ.setdefault("PHLO_PROJECT_PATH", str(root))
    # A container gets phlo.yaml's env and the project's secrets as variables;
    # here the project's code runs in this process and finds them the same way.
    for name, value in load_project_env(root, include_os=False).items():
        os.environ.setdefault(name, value)
    return root


def _send_telemetry(root: Path) -> bool:
    """Send what this command does where the project's services send theirs.

    The worker got these settings when it started. A command that runs assets itself did not, so
    its runs were missing there.
    """
    from phlo.cli.commands.services.tool_containers import telemetry_environment
    from phlo.config.settings import reload_settings

    if "OTEL_EXPORTER_OTLP_ENDPOINT" in os.environ:
        return False
    if not (settings := telemetry_environment(root)):
        return False
    for name, value in settings.items():
        os.environ.setdefault(name, value)
    reload_settings()
    return True


def load_project() -> Project:
    """Import the project's pipelines in this process, with the project's environment."""
    from phlo import telemetry
    from phlo.logging import setup_logging
    from phlo.orchestrators.pipelines import domains_folder, load_pipeline_specs

    root = load_environment()
    # The services of other orchestrators set this; `phlo logs` reads the journal.
    os.environ.setdefault("PHLO_RUN_JOURNAL", "true")
    folder = domains_folder(root)
    if folder.is_dir():
        # Git ignores this folder, and a fresh clone would keep no record of its first run.
        (root / ".phlo").mkdir(exist_ok=True)
    # A second setup, since the command may have logged before the telemetry settings were here.
    setup_logging(force=_send_telemetry(root))
    # Steps run on threads, and only the main thread may set telemetry up.
    telemetry.configure_run_journal()
    specs = load_pipeline_specs(folder)
    return Project.from_specs(specs.assets, specs.checks, specs.resources)


PartitionFor = Callable[[AssetSpec], str | None]


def _fetches_first(spec: AssetSpec) -> bool:
    """Whether a day of the asset can be read from its source while earlier days are written.

    One that reads other tables cannot: those may change with the earlier days.
    """
    return (
        spec.run is not None
        and spec.run.fetches_first
        and spec.partitions is not None
        and spec.run.isolated_write is None
        and not spec.deps
    )


def _plan_units(
    project: Project, keys: Sequence[str], partition_for: PartitionFor
) -> list[dict[str, Any]]:
    """The units that build ``keys``, upstream first, each naming the units it waits for."""
    owner = {spec.key: number for number, unit in enumerate(project.units) for spec in unit}
    edges = {
        number: {owner[dep] for spec in unit for dep in spec.deps if dep in owner} - {number}
        for number, unit in enumerate(project.units)
    }
    wanted: dict[int, list[str]] = {}
    for key in keys:
        if key not in owner:
            raise SelectionError(f"{key} has nothing to run: another system writes it")
        wanted.setdefault(owner[key], []).append(key)
    text_edges = {str(number): {str(up) for up in ups} for number, ups in edges.items()}
    upstream = {
        number: {int(up) for up in reachable({str(number)}, text_edges) if int(up) != number}
        & set(wanted)
        for number in wanted
    }
    order = list(TopologicalSorter(upstream).static_order())
    position = {number: index for index, number in enumerate(order)}
    units = []
    for number in order:
        members = wanted[number]
        spec = project.assets[members[0]]
        units.append(
            {
                "assets": members,
                "group": len(project.units[number]) > 1,
                "partition": partition_for(spec) if spec.partitions is not None else None,
                "checks": [
                    {"asset": key, "name": check.name}
                    for key in members
                    for check in project.checks.get(key, [])
                    if check.fn is not None
                ],
                "upstream": sorted(position[up] for up in upstream[number]),
                "fetches_first": len(project.units[number]) == 1 and _fetches_first(spec),
            }
        )
    return units


def _run(launch_id: str, number: int, units: list[dict[str, Any]]) -> dict[str, Any]:
    built = {unit["partition"] for unit in units if unit["partition"]}
    return {
        # Distinct from its first characters on: phlo logs shortens run ids.
        "run_id": uuid.uuid5(_RUN_NAMESPACE, f"{launch_id}:{number}").hex,
        # The one partition the run builds; units say theirs when they differ.
        "partition": built.pop() if len(built) == 1 else None,
        "units": units,
    }


def _refuse_impossible_days(
    project: Project, keys: Sequence[str], partitions: Sequence[str]
) -> None:
    """Refuse a day that is no date, that has not ended, or from before the asset's first."""
    now = datetime.now(UTC)
    for key in keys:
        spec = project.assets.get(key)
        if spec is None or spec.partitions is None or spec.partitions.kind != "daily":
            continue
        first = (spec.partitions.start_date or date.fromisoformat(DAILY_START_DATE)).isoformat()
        newest = scheduled_partition_key(spec.partitions, now)
        for day in partitions:
            try:
                known = date.fromisoformat(day).isoformat() == day
            except ValueError:
                known = False
            if not known:
                raise SelectionError(
                    f"{day!r} is not a day {key} can build: write it as YYYY-MM-DD"
                )
            if day < first:
                raise SelectionError(f"{key} has no {day}: its first day is {first}")
            if newest is None or day > newest:
                raise SelectionError(
                    f"{key} cannot build {day} yet: "
                    + (f"its newest complete day is {newest}" if newest else "no day has ended")
                )


def plan_launch(
    launch_id: str,
    project: Project,
    keys: Sequence[str],
    partitions: Sequence[str],
    *,
    job: str,
    tags: Mapping[str, str],
    keep_going: bool = False,
    parallel: int = 1,
) -> dict[str, Any]:
    """Plan the runs that build ``keys`` for each of ``partitions``.

    One partition (or none) is one run. Several are one run each, in order,
    with the assets that have no partitions built once before or after them.
    With ``parallel``, that many of them read their sources at the same time.
    """
    _refuse_impossible_days(project, keys, partitions)
    if len(partitions) <= 1:
        partition = partitions[0] if partitions else None
        batches = [(partition, list(keys))]
    else:
        batches = partition_batches(keys, list(project.assets.values()), list(partitions))
    return {
        "job": job,
        "tags": dict(tags),
        "keep_going": keep_going,
        "parallel": parallel,
        "runs": [
            _run(launch_id, number, _plan_units(project, batch, lambda _spec, key=key: key))
            for number, (key, batch) in enumerate(batches)
        ],
    }


def plan_tick(
    launch_id: str,
    project: Project,
    keys: Sequence[str],
    partition_for: PartitionFor,
    *,
    job: str,
    tags: Mapping[str, str],
    missed: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """Plan the run a schedule or watch starts; each asset builds its own partition.

    ``missed`` maps earlier partitions to the assets that still lack them. Each is
    a run of its own before that one, and one that fails does not stop the rest.
    Tables without partitions that the missed ones read are built before them,
    once for the whole launch.
    """
    batches = []
    if missed:
        late = {key for keys_of_day in missed.values() for key in keys_of_day}
        first = built_before(late, keys, list(project.assets.values()))
        if first:
            batches.append(_plan_units(project, first, partition_for))
            keys = [key for key in keys if key not in first]
        batches += [
            _plan_units(project, keys_of_day, lambda _spec, key=key: key)
            for key, keys_of_day in missed.items()
        ]
    batches.append(_plan_units(project, keys, partition_for))
    return {
        "job": job,
        "tags": dict(tags),
        "keep_going": len(batches) > 1,
        "parallel": 1,
        "runs": [_run(launch_id, number, units) for number, units in enumerate(batches)],
    }
