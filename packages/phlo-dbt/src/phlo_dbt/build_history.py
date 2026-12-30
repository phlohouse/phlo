"""Squash the half-built history a dbt build leaves in a lakehouse with catalogue-wide snapshots.

A table store that declares :class:`phlo.capabilities.BuildSnapshotStore`
(DuckLake does) commits a snapshot for every statement dbt runs. phlo marks the
store's history before a build and tells it when the build ends; after a
successful build the store expires the snapshots in between that only touched
the schemas the build wrote. The pre-build and post-build states stay readable.
History upkeep never fails a build: errors are logged and reported.
``DBT_KEEP_BUILD_SNAPSHOTS`` keeps every snapshot instead.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from phlo.capabilities import BuildSnapshotStore, resolve_capability
from phlo.capabilities.refs import is_try_ref
from phlo.capabilities.runtime import routing_from_context
from phlo.logging import get_logger, log_event

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)


def build_history_store(runtime: Any) -> BuildSnapshotStore | None:
    """Return the selected table store when it squashes build history, else None."""
    from phlo_dbt.settings import get_settings

    if get_settings().dbt_keep_build_snapshots:
        return None
    if runtime is not None and is_try_ref(routing_from_context(runtime).ref):
        # The build writes a private copy: the live tables' history is not its to squash.
        return None
    try:
        resolution = resolve_capability("table_store", runtime=runtime)
    except Exception:  # noqa: BLE001  # reason: no table store selected means nothing to squash
        return None
    provider = resolution.provider if resolution is not None else None
    return provider if isinstance(provider, BuildSnapshotStore) else None


def take_build_marker(store: BuildSnapshotStore | None, log: Any = None) -> Any:
    """Return the store's marker for a build about to start, or None; never raise.

    Without a marker the build runs as usual and its history is left alone.
    """
    if store is None:
        return None
    try:
        return store.build_snapshot_marker()
    except Exception as exc:  # noqa: BLE001  # reason: optional history upkeep never blocks a build
        log_event(
            log or logger,
            "warning",
            "dbt_build_snapshot_marker_failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return None


def built_schemas(run_results: Mapping[str, Any] | None, manifest_path: Path) -> set[str]:
    """Return the schemas of the models, seeds and snapshots a build ran."""
    if not run_results:
        return set()
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        return set()
    nodes = manifest.get("nodes") if isinstance(manifest, Mapping) else None
    results = run_results.get("results")
    if not isinstance(nodes, Mapping) or not isinstance(results, list):
        return set()
    schemas: set[str] = set()
    for result in results:
        node = nodes.get(result.get("unique_id")) if isinstance(result, Mapping) else None
        if not isinstance(node, Mapping):
            continue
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
    succeeded: bool = True,
) -> dict[str, Any]:
    """Tell the store the build ended and, after a success, expire its intermediate snapshots.

    Reports what happened and never raises: a failure here is logged as a
    warning and reported in the result rather than failing the run.
    """
    try:
        schemas = built_schemas(run_results, manifest_path) if succeeded else set()
        result = dict(
            store.squash_build_snapshots(marker, schemas=sorted(schemas), succeeded=succeeded)
        )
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


class BuildHistory:
    """One build's history upkeep: marked at the start, reported at the end, never raising."""

    def __init__(self, runtime: Any, log: Any = None) -> None:
        self.log = log
        store = build_history_store(runtime)
        self.marker = take_build_marker(store, log)
        self.store = store if self.marker is not None else None

    def finish(
        self,
        *,
        succeeded: bool,
        run_results: Mapping[str, Any] | None,
        manifest_path: Path,
    ) -> dict[str, Any] | None:
        """Report the build's end to the store; None when the store keeps no build history."""
        if self.store is None:
            return None
        return squash_build_history(
            self.store,
            self.marker,
            run_results=run_results,
            manifest_path=manifest_path,
            log=self.log,
            succeeded=succeeded,
        )
