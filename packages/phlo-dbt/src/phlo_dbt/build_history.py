"""Squash the half-built history a dbt build leaves in a lake with catalogue-wide snapshots.

A table store that declares :class:`phlo.capabilities.BuildSnapshotStore`
(DuckLake does) commits a snapshot for every statement dbt runs. Phlo marks the
store's history before a build and, once the build succeeds, has the store
expire the snapshots in between that only touched the schemas the build wrote.
The pre-build and post-build states stay readable. ``DBT_KEEP_BUILD_SNAPSHOTS``
keeps every snapshot instead.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.capabilities import BuildSnapshotStore, resolve_capability
from phlo.logging import get_logger, log_event

logger = get_logger(__name__)


def build_history_store(runtime: Any) -> BuildSnapshotStore | None:
    """Return the selected table store when it squashes build history, else None."""
    from phlo_dbt.settings import get_settings

    if get_settings().dbt_keep_build_snapshots:
        return None
    try:
        resolution = resolve_capability("table_store", runtime=runtime)
    except Exception:  # noqa: BLE001  # reason: no table store selected means nothing to squash
        return None
    provider = resolution.provider if resolution is not None else None
    return provider if isinstance(provider, BuildSnapshotStore) else None


def built_schemas(run_results: Mapping[str, Any] | None, manifest_path: Path) -> set[str]:
    """Return the schemas of the models, seeds and snapshots a build ran."""
    if not run_results:
        return set()
    try:
        nodes = json.loads(manifest_path.read_text()).get("nodes") or {}
    except (OSError, ValueError):
        return set()
    schemas: set[str] = set()
    for result in run_results.get("results") or []:
        node = nodes.get(result.get("unique_id")) or {}
        if node.get("resource_type") in {"model", "seed", "snapshot"} and node.get("schema"):
            schemas.add(str(node["schema"]))
    return schemas


def squash_build_history(
    store: BuildSnapshotStore,
    marker: Any,
    *,
    run_results: Mapping[str, Any] | None,
    manifest_path: Path,
    log: Any = None,
) -> dict[str, Any]:
    """Expire the build's intermediate snapshots; report what happened, never raise.

    The build has already succeeded, so a failure here is logged as a warning
    and reported in the result rather than failing the run.
    """
    schemas = built_schemas(run_results, manifest_path)
    if not schemas:
        return {"snapshots_expired": 0}
    try:
        result = dict(store.squash_build_snapshots(marker, schemas=sorted(schemas)))
    except Exception as exc:  # noqa: BLE001  # reason: cleanup after a finished build
        log_event(
            log or logger,
            "warning",
            "dbt_build_snapshots_not_squashed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return {"snapshots_expired": 0, "error": str(exc)}
    log_event(log or logger, "info", "dbt_build_snapshots_squashed", **result)
    return result
