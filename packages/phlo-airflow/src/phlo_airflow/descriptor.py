"""What phlo tells Airflow about each asset, so readers need nothing but Airflow's API.

Each asset's Airflow ``Asset`` carries a descriptor in its ``extra`` under
``phlo``: the asset spec's key, description, group, kinds, dependencies, tags,
metadata, checks, partitions and freshness window, and the DAG that runs it.
The Observatory API reads assets through ``GET /api/v2/assets`` and needs
neither the project's code nor Airflow installed (ADR 0127).

Each successful write records an asset event whose ``extra`` carries the write's
metadata (row counts, schema), its partition and the ref it wrote to under the
same key, read back through ``GET /api/v2/assets/events``.

This module imports nothing from Airflow.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec

from phlo_airflow import naming

EXTRA_KEY = "phlo"
DESCRIPTOR_VERSION = 1


def json_safe(value: Any) -> Any:
    """``value`` if it is JSON, else its JSON rendering with ``str`` for the rest."""
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return json.loads(json.dumps(value, default=str))
    return value


def asset_descriptor(
    spec: AssetSpec, *, dag_id: str, checks: Iterable[AssetCheckSpec] = ()
) -> dict[str, Any]:
    """The descriptor stored in the asset's ``extra``."""
    declared = {check.name: check for check in spec.checks}
    for check in checks:
        if check.name not in declared or declared[check.name].fn is None:
            declared[check.name] = check
    partitions = spec.partitions
    freshness = spec.run.freshness_hours if spec.run else None
    return {
        EXTRA_KEY: {
            "version": DESCRIPTOR_VERSION,
            "key": spec.key,
            "description": spec.description,
            "group": spec.group,
            "kinds": sorted(spec.kinds),
            "deps": list(spec.deps),
            "tags": {str(k): str(v) for k, v in spec.tags.items()},
            "metadata": json_safe(dict(spec.metadata)),
            "checks": [
                {
                    "name": check.name,
                    "description": check.description,
                    "blocking": check.blocking,
                    # A check with a function runs as its own task; one without
                    # reports from the materialize task (an in-band check).
                    "task": naming.check_task_id(check.name) if check.fn is not None else None,
                }
                for check in sorted(declared.values(), key=lambda item: item.name)
            ],
            "partitions": (
                {
                    "kind": partitions.kind,
                    "start_date": partitions.start_date.isoformat()
                    if partitions.start_date
                    else None,
                    "timezone": partitions.timezone,
                }
                if partitions is not None
                else None
            ),
            "freshness_fail_seconds": int(freshness[1] * 3600) if freshness else None,
            "dag_id": dag_id,
            "cron": spec.run.cron if spec.run else None,
        }
    }


def write_extra(
    *, metadata: Mapping[str, Any], partition: str | None, ref: str | None
) -> dict[str, Any]:
    """The ``extra`` of the asset event one successful write records."""
    return {
        EXTRA_KEY: {
            "version": DESCRIPTOR_VERSION,
            "metadata": json_safe(dict(metadata)),
            "partition": partition,
            "ref": ref,
        }
    }
