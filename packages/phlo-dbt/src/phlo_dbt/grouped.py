"""Execute selected dbt models once and attribute outcomes to individual assets.

The project owns test selectors and runtime configuration. Skipped nodes emit no
materialisation or passing check; failed nodes do not hide successful siblings.
"""

from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
from pathlib import Path
from typing import Any

from phlo.capabilities.runtime import RuntimeContext
from phlo.capabilities.specs import RunGroupResult

from phlo_dbt.asset_checks import dbt_asset_outcomes
from phlo_dbt.private_runs import refuse_live_writes
from phlo_dbt.runtime_config import resolve_dbt_target_name
from phlo_dbt.seeds import (
    loaded_seeds,
    record_seed_loads,
    report_unchanged_seed,
    seed_record_key,
    unchanged_seeds,
)
from phlo_dbt.selection import node_selectors
from phlo_dbt.transformer import DbtTransformer
from phlo_dbt.translator import DbtSpecTranslator


def run_dbt_group(
    runtime: RuntimeContext,
    selected: frozenset[str],
    *,
    project_dir: Path,
    profiles_dir: Path,
    manifest: Mapping[str, Any],
    asset_keys: dict[str, str],
    tests: dict[str, tuple[str, ...]],
    translator: DbtSpecTranslator,
) -> RunGroupResult:
    """Build selected models and owned tests using one isolated dbt invocation.

    ``--full-refresh`` counts for everything that dbt builds, so an asset that the
    run rebuilds in full gets an invocation of its own, between what it reads and
    the rest. Nothing more is built after an invocation that failed.
    """
    refreshed = runtime.tags.get("phlo/full_refresh_asset")
    outcomes: dict[str, Any] = {}
    for part in _parts(selected, refreshed, manifest["nodes"], asset_keys):
        built = _build_part(
            runtime,
            part,
            full_refresh=part == {refreshed},
            project_dir=project_dir,
            profiles_dir=profiles_dir,
            manifest=manifest,
            asset_keys=asset_keys,
            tests=tests,
            translator=translator,
        )
        outcomes.update(built.outcomes)
        if built.error is not None:
            return RunGroupResult(outcomes=outcomes, error=built.error)
    return RunGroupResult(outcomes=outcomes, error=None)


def _parts(
    selected: frozenset[str],
    refreshed: str | None,
    nodes: Mapping[str, Any],
    asset_keys: Mapping[str, str],
) -> list[frozenset[str]]:
    """What is built together, in order: all of it, unless one asset is rebuilt in full."""
    if refreshed not in selected:
        return [selected]
    before: set[str] = set()
    following = [uid for uid, key in asset_keys.items() if key == refreshed and uid in nodes]
    while following:
        read = (nodes.get(following.pop()) or {}).get("depends_on") or {}
        for parent in read.get("nodes") or ():
            if parent in nodes and asset_keys.get(parent) not in before:
                before.add(asset_keys[parent])
                following.append(parent)
    first = frozenset(before) & selected
    parts = (first, frozenset({refreshed}), selected - first - {refreshed})
    return [part for part in parts if part]


def _build_part(
    runtime: RuntimeContext,
    selected: frozenset[str],
    *,
    full_refresh: bool,
    project_dir: Path,
    profiles_dir: Path,
    manifest: Mapping[str, Any],
    asset_keys: dict[str, str],
    tests: dict[str, tuple[str, ...]],
    translator: DbtSpecTranslator,
) -> RunGroupResult:
    nodes = {
        uid: props
        for uid, props in manifest["nodes"].items()
        if asset_keys.get(uid) in selected
        and props.get("resource_type") in {"model", "seed", "snapshot"}
    }
    refuse_live_writes(runtime, manifest, nodes, project_dir=project_dir, profiles_dir=profiles_dir)
    target = resolve_dbt_target_name(runtime)
    unchanged = (
        set()
        if full_refresh
        else unchanged_seeds(project_dir, seed_record_key(runtime, target), nodes, runtime)
    )
    for uid in sorted(unchanged):
        report_unchanged_seed(nodes[uid]["name"])
    selectors = [
        name
        for uid, selector in zip(nodes, node_selectors(manifest["nodes"], nodes), strict=True)
        for name in (
            *(() if uid in unchanged else (selector,)),
            *tests.get(asset_keys[uid], ()),
        )
    ]
    if not selectors:
        # Only unchanged seeds without tests: there is nothing for dbt to do.
        outcomes = dbt_asset_outcomes(
            run_results={"results": []},
            manifest=manifest,
            selected=selected,
            translator=translator,
            runtime=runtime,
            target=target,
            error=None,
            unchanged=frozenset(unchanged),
        )
        return RunGroupResult(outcomes=outcomes, error=None)
    transformer = DbtTransformer(
        context=runtime,
        logger=runtime.logger,
        project_dir=project_dir,
        profiles_dir=profiles_dir,
        target=target,
        translator=translator,
    )
    build = transformer.run_transform(
        partition_key=runtime.partition_key,
        parameters={
            "select": selectors,
            "indirect_selection": "empty",
            "full_refresh": full_refresh,
            "execution_key": "group_"
            + sha256("\n".join(sorted(selected)).encode()).hexdigest()[:16],
        },
    )
    outcomes = dbt_asset_outcomes(
        run_results=transformer.build_run_results,
        manifest=manifest,
        selected=selected,
        translator=translator,
        runtime=runtime,
        target=target,
        error=build.error,
        unchanged=frozenset(unchanged),
    )
    record_seed_loads(
        project_dir,
        seed_record_key(runtime, target),
        nodes,
        loaded_seeds(transformer.build_run_results),
    )
    return RunGroupResult(
        outcomes=outcomes,
        error=(build.error or "dbt invocation failed") if build.status != "success" else None,
    )
