"""The project as readers without its code see it.

``phlo worker`` writes what the project consists of to the run database each
time it loads it: assets, checks, which assets run together, and the jobs its
schedules and watches start. The Observatory lists assets and jobs from that and
plans the launches people ask it for, although its process cannot import the
project's pipelines.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, PartitionSpec
from phlo.orchestrators.partition_keys import partition_timezone
from phlo.orchestrators.results import json_safe

from phlo_dbos.project import Project

if TYPE_CHECKING:
    from collections.abc import Mapping

    from phlo_dbos.schedules import Schedules
    from phlo_dbos.store import Store

CURSOR = "project"
VERSION = 2


def _asset(project: Project, spec: AssetSpec, runnable: set[str]) -> dict[str, Any]:
    freshness = spec.run.freshness_hours if spec.run else None
    partitions = spec.partitions
    return {
        "key": spec.key,
        "description": spec.description,
        "group": spec.group,
        "kinds": sorted(spec.kinds),
        "deps": list(spec.deps),
        "tags": {str(key): str(value) for key, value in spec.tags.items()},
        "metadata": json_safe(dict(spec.metadata)),
        "checks": [
            {
                "name": check.name,
                "description": check.description,
                "blocking": check.blocking,
                # One without a function reports while its asset is built.
                "own_step": check.fn is not None,
            }
            for check in sorted(project.checks.get(spec.key, []), key=lambda item: item.name)
        ],
        "partitions": {
            "kind": partitions.kind,
            "start_date": partitions.start_date.isoformat() if partitions.start_date else None,
            "timezone": partition_timezone(partitions).key,
        }
        if partitions is not None
        else None,
        "freshness_fail_seconds": int(freshness[1] * 3600) if freshness else None,
        "runs": spec.key in runnable,
    }


def publish(
    project: Project, schedules: Schedules, store: Store, *, read_at: float | None = None
) -> None:
    """Write the description of the project, whose files were read at ``read_at``."""
    runnable = {spec.key for unit in project.units for spec in unit}
    store.set_cursor(
        CURSOR,
        {
            "version": VERSION,
            "read_at": read_at,
            "assets": [
                _asset(project, spec, runnable) for _key, spec in sorted(project.assets.items())
            ],
            "units": [[spec.key for spec in unit] for unit in project.units],
            "jobs": schedules.jobs(),
        },
    )


def published(store: Store) -> dict[str, Any] | None:
    """The description the project's worker last wrote; None before its first start."""
    found = store.cursor(CURSOR)
    if not isinstance(found, dict) or found.get("version") != VERSION:
        return None
    return found


def _never(_runtime: Any) -> Any:
    raise RuntimeError("A described project has no code to run")


def planning_project(description: Mapping[str, Any]) -> Project:
    """The described project, good for planning launches but not for running them."""
    assets: dict[str, AssetSpec] = {}
    checks: dict[str, list[AssetCheckSpec]] = {}
    for entry in description["assets"]:
        key, partitions = entry["key"], entry["partitions"]
        start = partitions["start_date"] if partitions else None
        assets[key] = AssetSpec(
            key=key,
            group=entry["group"],
            description=entry["description"],
            kinds=set(entry["kinds"]),
            tags=dict(entry["tags"]),
            deps=list(entry["deps"]),
            partitions=PartitionSpec(
                kind=partitions["kind"],
                start_date=date.fromisoformat(start) if start else None,
                timezone=partitions["timezone"],
            )
            if partitions
            else None,
        )
        checks[key] = [
            AssetCheckSpec(
                name=check["name"],
                asset_key=key,
                fn=_never if check["own_step"] else None,
                blocking=check["blocking"],
            )
            for check in entry["checks"]
        ]
    return Project(
        assets=assets,
        checks=checks,
        resources={},
        units=[[assets[key] for key in unit] for unit in description["units"]],
    )
