"""dbt asset specification builders for phlo.

This module provides functionality to discover and build phlo asset specifications
from dbt project manifests. It handles manifest parsing, dependency resolution,
and runtime execution of dbt models within the phlo orchestration framework.

Example:
    >>> from phlo_dbt.assets import build_dbt_asset_specs
    >>> specs = build_dbt_asset_specs()
    >>> for spec in specs:
    ...     print(f"Asset: {spec.key}, Group: {spec.group}")

"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.capabilities import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
)
from phlo.capabilities.asset_roles import (
    ASSET_TYPE_TAG,
    CONTRACT_METADATA,
    EXTERNAL_DEPS_METADATA_KEY,
    FULL_REFRESH_TAG,
    PRIVATE_RUN_TAG,
    SUPPORTED,
    TRANSFORM,
    UNIQUE_KEY_METADATA,
)
from phlo.capabilities.full_refresh import is_full_refresh
from phlo.capabilities.runtime import RuntimeContext
from phlo.capabilities.specs import DOMAIN_FOLDER_METADATA
from phlo.config.env import resolve_project_root
from phlo.config.transformation import active_transformation_provider
from phlo.dbt_manifest import node_table
from phlo.exceptions import PhloCapabilitySetupError, PhloConfigError
from phlo.logging import get_logger
from phlo.pipeline_validation import cron_problems
from phlo.project_layout import folder_of
from phlo.run_evidence.declared import evidence_providers_tag
from phlo.table_checks import table_checks_metadata
from phlo.wap_approval import model_approval

from phlo_dbt.asset_checks import (
    dbt_asset_check_index,
    dbt_asset_outcomes,
    seeds_read_by_tests,
)
from phlo_dbt.discovery import read_dbt_project_name
from phlo_dbt.evidence import EVIDENCE_PROVIDER
from phlo_dbt.grouped import run_dbt_group
from phlo_dbt.private_runs import model_unique_key, refuse_live_writes
from phlo_dbt.runtime_config import resolve_dbt_target_name
from phlo_dbt.seeds import (
    loaded_seeds,
    record_seed_loads,
    report_unchanged_seed,
    seed_record_key,
    unchanged_seeds,
)
from phlo_dbt.selection import node_selectors
from phlo_dbt.settings import get_settings
from phlo_dbt.source_tests import source_test_checks
from phlo_dbt.sources import named_asset
from phlo_dbt.table_checks import dbt_table_checks
from phlo_dbt.transformer import DbtTransformer, ensure_compiled
from phlo_dbt.translator import DbtSpecTranslator

logger = get_logger(__name__)


def _raise_required_dbt_setup_error(
    *,
    reason: str,
    dbt_project_path: Path,
    dbt_profiles_path: Path,
) -> None:
    """Raise a required capability setup error for dbt asset discovery."""
    raise PhloCapabilitySetupError(
        capability="dbt",
        required=True,
        message=f"dbt asset discovery failed: {reason}",
        suggestions=[
            f"Check the dbt project at {dbt_project_path}",
            f"Check generated profiles at {dbt_profiles_path}",
            f"Ensure dbt can parse or compile a valid manifest at "
            f"{dbt_project_path / 'target' / 'manifest.json'}",
        ],
    )


def _asset_deps(unique_id: str, nodes: Mapping[str, Any], asset_keys: dict[str, str]) -> list[str]:
    """Resolve the upstream asset keys for a dbt node from its manifest deps."""
    props = nodes.get(unique_id, {})
    depends_on = props.get("depends_on") or {}
    depends_nodes = depends_on.get("nodes") or []
    deps: list[str] = []
    if isinstance(depends_nodes, list):
        for upstream_id in depends_nodes:
            key = asset_keys.get(str(upstream_id))
            if key:
                deps.append(key)
    return deps


def _source_reads(
    unique_id: str,
    nodes: Mapping[str, Any],
    sources: Mapping[str, Any],
    asset_keys: Mapping[str, str],
) -> dict[str, str | None]:
    """Return the source tables a node reads without naming the asset that writes them.

    The value is the source's own key, which stands in when no asset writes it.
    """
    depends_on = nodes.get(unique_id, {}).get("depends_on") or {}
    reads: dict[str, str | None] = {}
    for upstream_id in depends_on.get("nodes") or []:
        source = sources.get(str(upstream_id))
        if not isinstance(source, Mapping) or named_asset(source):
            continue
        table = node_table(source)
        if table:
            reads[table] = asset_keys.get(str(upstream_id))
    return reads


def _dbt_transform_metadata(
    unique_id: str,
    props: Mapping[str, Any],
    *,
    checks: list[Any],
    sources: Mapping[str, Any],
    project_path: Path,
) -> dict[str, Any]:
    """Describe a dbt asset with the provider-neutral transform contract."""
    model = unique_id.partition(".")[2] or str(props.get("name") or "")
    config = props.get("config")
    config = config if isinstance(config, Mapping) else {}
    materialized = str(config.get("materialized") or "view")

    target = str(props.get("relation_name") or "")
    if not target:
        schema = str(props.get("schema") or "")
        alias = str(props.get("alias") or props.get("name") or "")
        target = f"{schema}.{alias}" if schema and alias else alias

    checksum = props.get("checksum")
    version = None
    if isinstance(checksum, Mapping):
        raw = checksum.get("checksum")
        if isinstance(raw, str) and raw:
            version = raw[:7]

    tags: list[str] = []
    for value in (config.get("tags"), props.get("tags")):
        if isinstance(value, str):
            tags.append(value)
        elif isinstance(value, (list, tuple)):
            tags.extend(str(item) for item in value)
    tags = list(dict.fromkeys(tags))

    depends_on = props.get("depends_on")
    declared = depends_on.get("sources") if isinstance(depends_on, Mapping) else None
    nodes = depends_on.get("nodes") if isinstance(depends_on, Mapping) else None
    source_ids = list(declared) if isinstance(declared, list) else []
    if isinstance(nodes, list):
        source_ids.extend(
            node for node in nodes if isinstance(node, str) and node.startswith("source.")
        )
    source_relations: list[str] = []
    for unique_source in source_ids:
        source = sources.get(str(unique_source))
        if not isinstance(source, Mapping):
            continue
        relation = node_table(source) or str(
            source.get("relation_name") or source.get("name") or ""
        )
        if relation and relation not in source_relations:
            source_relations.append(relation)

    return {
        "transform_engine": "dbt",
        "transform_model": model,
        "transform_target": target,
        "transform_materialization": materialized,
        "transform_version": version,
        "transform_path": str(props.get("original_file_path") or props.get("path") or ""),
        "transform_tags": tags,
        "transform_test_names": [
            str(check.name) for check in checks if getattr(check, "name", None)
        ],
        "transform_sources": source_relations,
        "transform_workspace": str(project_path),
    }


def _run_dbt_model(
    *,
    model_name: str,
    asset_key: str,
    project_dir: Path,
    profiles_dir: Path,
    runtime: RuntimeContext,
    manifest: Mapping[str, Any],
    translator: DbtSpecTranslator,
    test_names: tuple[str, ...],
    unique_id: str | None = None,
) -> list[MaterializeResult | CheckResult]:
    """Execute a single dbt model and return its materialization result plus
    test-check results.

    A seed whose last load still matches its file and config is not reloaded
    unless this run is its full refresh; its tests still run.
    """
    if unique_id is not None:
        refuse_live_writes(
            runtime, manifest, [unique_id], project_dir=project_dir, profiles_dir=profiles_dir
        )
    target = resolve_dbt_target_name(runtime)
    partition_key = runtime.partition_key
    full_refresh = is_full_refresh(runtime.tags, asset_key)
    nodes = manifest.get("nodes") or {}
    node = {unique_id: nodes[unique_id]} if unique_id is not None and unique_id in nodes else {}
    unchanged = (
        frozenset()
        if full_refresh
        else frozenset(
            unchanged_seeds(project_dir, seed_record_key(runtime, target), node, runtime)
        )
    )
    if unchanged:
        report_unchanged_seed(model_name)
    built = node_selectors(nodes, node) or [model_name]
    selectors = [*(() if unchanged else built), *test_names]
    if not selectors:
        outcomes = dbt_asset_outcomes(
            run_results={"results": []},
            manifest=manifest,
            selected=frozenset({asset_key}),
            translator=translator,
            runtime=runtime,
            target=target,
            error=None,
            unchanged=unchanged,
        )
        return outcomes.get(asset_key, [])

    transformer = DbtTransformer(
        context=runtime,
        logger=runtime.logger,
        project_dir=project_dir,
        profiles_dir=profiles_dir,
        target=target,
        translator=translator,
    )

    result = transformer.run_transform(
        partition_key=partition_key,
        parameters={
            "select": selectors,
            "indirect_selection": "empty",
            "full_refresh": full_refresh,
        },
    )
    record_seed_loads(
        project_dir,
        seed_record_key(runtime, target),
        node,
        loaded_seeds(transformer.build_run_results),
    )

    outcomes = dbt_asset_outcomes(
        run_results=transformer.build_run_results,
        manifest=manifest,
        selected=frozenset({asset_key}),
        translator=translator,
        runtime=runtime,
        target=target,
        error=result.error,
        unchanged=unchanged,
    )
    items = outcomes.get(asset_key, [])
    # Single builds retain invocation diagnostics and total duration. Evidence
    # ownership and per-node status are shared with grouped execution.
    elapsed = result.metadata.get("total_elapsed_seconds")
    for item in items:
        if isinstance(item, MaterializeResult):
            item.metadata["dbt_metadata"] = {**result.metadata, **item.metadata["dbt_metadata"]}
            item.metadata["transform_duration_ms"] = (
                int(round(float(elapsed) * 1000)) if isinstance(elapsed, (int, float)) else None
            )
    return items


def _load_project_manifest(project_path: Path, profiles_path: Path) -> Mapping[str, Any]:
    """Prepare and load the manifest, validating the collections discovery consumes."""
    manifest_path = project_path / "target" / "manifest.json"
    problems: list[str] = []
    if not ensure_compiled(project_path, profiles_path, problems=problems):
        _raise_required_dbt_setup_error(
            reason=": ".join(["manifest_unavailable", *filter(None, problems)]),
            dbt_project_path=project_path,
            dbt_profiles_path=profiles_path,
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _raise_required_dbt_setup_error(
            reason="manifest_read_failed",
            dbt_project_path=project_path,
            dbt_profiles_path=profiles_path,
        )
    if not isinstance(manifest, Mapping):
        _raise_required_dbt_setup_error(
            reason="manifest_not_mapping",
            dbt_project_path=project_path,
            dbt_profiles_path=profiles_path,
        )
    manifest = dict(manifest)
    for collection in ("nodes", "sources"):
        if manifest.get(collection) is None:
            manifest[collection] = {}
        if not isinstance(manifest[collection], Mapping):
            _raise_required_dbt_setup_error(
                reason="manifest_shape_invalid",
                dbt_project_path=project_path,
                dbt_profiles_path=profiles_path,
            )
    return manifest


_WRITTEN_RESOURCES = frozenset({"model", "seed", "snapshot"})


def _relation(database: Any, schema: Any, name: Any) -> tuple[str, str, str]:
    return str(database or "").lower(), str(schema or "").lower(), str(name or "").lower()


def refuse_models_over_sources(manifest: Mapping[str, Any], project_path: Path) -> None:
    """Refuse a project whose models would write over the tables its sources read.

    In a warehouse, raw tables and models usually live in different databases.
    In the lakehouse they share one catalogue, so a model named like a raw
    table in the schema dbt builds in would replace the ingested data on its
    first run. Nothing would fail; the raw rows would just be gone.
    """
    sources: dict[tuple[str, str, str], str] = {}
    for unique_id, props in (manifest.get("sources") or {}).items():
        if isinstance(props, Mapping):
            relation = _relation(
                props.get("database"),
                props.get("schema"),
                props.get("identifier") or props.get("name"),
            )
            sources[relation] = str(unique_id)
    clashes: list[str] = []
    for props in (manifest.get("nodes") or {}).values():
        if not isinstance(props, Mapping) or props.get("resource_type") not in _WRITTEN_RESOURCES:
            continue
        config = props.get("config") if isinstance(props.get("config"), Mapping) else {}
        if config.get("materialized") == "ephemeral" or config.get("enabled") is False:
            continue
        relation = _relation(
            props.get("database"), props.get("schema"), props.get("alias") or props.get("name")
        )
        if relation in sources:
            clashes.append(
                f"{props.get('resource_type')} {props.get('name')} writes "
                f"{'.'.join(part for part in relation if part)}, which "
                f"{sources[relation]} reads"
            )
    if clashes:
        # Required: building the rest without this project's assets would hide it.
        raise PhloCapabilitySetupError(
            capability="dbt",
            required=True,
            message=(
                f"dbt project {project_path} would write over its own source tables: "
                + "; ".join(sorted(clashes))
            ),
            suggestions=[
                "Give the models their own schema with +schema in dbt_project.yml",
                "Or rename the model (or set alias) so it does not share the table's name",
            ],
        )


def _build_asset_key_map(
    translator: DbtSpecTranslator, nodes: Mapping[str, Any], sources: Mapping[str, Any]
) -> dict[str, str]:
    asset_keys: dict[str, str] = {}
    for unique_id, props in {**nodes, **sources}.items():
        if not isinstance(props, Mapping):
            continue
        try:
            asset_key = translator.get_asset_key(props)
        except Exception:
            logger.exception(
                "dbt_asset_specs_asset_key_translate_failed",
                unique_id=str(unique_id),
            )
            continue
        asset_keys[str(unique_id)] = str(asset_key)
    return asset_keys


def _build_project_asset_specs(
    *,
    project_path: Path,
    project_name: str,
    key_prefix: str | None,
) -> tuple[list[AssetSpec], dict[str, str]]:
    """Build asset specs for one dbt project from its manifest metadata.

    Returns the specs and the unique-id-to-asset-key map used for dependency
    resolution (nodes and sources). Deps that resolve against no key in this
    map (or another activated project's) are cross-provider references and
    are recorded by the caller via ``phlo/external_deps`` metadata.
    """
    settings = get_settings()
    profiles_path = settings.dbt_profiles_path_for(project_path)

    if not project_path.exists() or not (project_path / "dbt_project.yml").exists():
        logger.warning(
            "optional_capability_degraded",
            capability="dbt",
            reason="project_missing",
            dbt_project_path=str(project_path),
            # A notice about how the project is set up, not about one run.
            standing=True,
        )
        return [], {}

    manifest = _load_project_manifest(project_path, profiles_path)
    refuse_models_over_sources(manifest, project_path)

    translator = DbtSpecTranslator(project_dir=project_path, key_prefix=key_prefix)
    nodes, sources = manifest["nodes"], manifest["sources"]

    asset_keys = _build_asset_key_map(translator, nodes, sources)

    specs: list[AssetSpec] = []
    check_specs, test_names_by_asset = dbt_asset_check_index(manifest, translator=translator)
    tested_seeds = seeds_read_by_tests(manifest, translator=translator)

    def _group_runner(runtime: RuntimeContext, selected: frozenset[str]) -> RunGroupResult:
        return run_dbt_group(
            runtime,
            selected,
            project_dir=project_path,
            profiles_dir=profiles_path,
            manifest=manifest,
            asset_keys=asset_keys,
            tests=test_names_by_asset,
            translator=translator,
        )

    run_group = (
        RunGroupSpec(name=f"dbt_{project_name}", fn=_group_runner)
        if settings.dbt_group_execution
        else None
    )
    checks_by_asset: dict[str, list[AssetCheckSpec]] = {}
    for check in check_specs:
        checks_by_asset.setdefault(check.asset_key, []).append(check)
    for unique_id, props in nodes.items():
        if not isinstance(props, Mapping):
            continue
        resource_type = str(props.get("resource_type") or "")
        if resource_type not in {"model", "seed", "snapshot"}:
            continue
        asset_key = asset_keys.get(str(unique_id))
        if not asset_key:
            continue
        model_name = str(props.get("name") or asset_key)
        reads = _source_reads(str(unique_id), nodes, sources, asset_keys)
        deps = [
            dep
            for dep in _asset_deps(str(unique_id), nodes, asset_keys)
            if dep not in reads.values()
        ]
        deps += [seed for seed in tested_seeds.get(asset_key, ()) if seed not in deps]
        description = translator.get_description(props)
        group = translator.get_group_name(props)
        kinds = translator.get_kinds(props)
        metadata = translator.get_metadata(props)
        # dbt models are transforms, can rebuild their whole table on request, and
        # build wherever the run's profile points.
        tags = {
            "tool": "dbt",
            ASSET_TYPE_TAG: TRANSFORM,
            FULL_REFRESH_TAG: SUPPORTED,
            PRIVATE_RUN_TAG: SUPPORTED,
            **_model_approval(props),
            **evidence_providers_tag(EVIDENCE_PROVIDER),
        }
        if key_prefix:
            metadata = {**metadata, "dbt_project": project_name}
        if folder := _domain_folder(project_path, props):
            metadata = {DOMAIN_FOLDER_METADATA: folder, **metadata}
        if key_columns := model_unique_key(str(unique_id), props, nodes):
            metadata = {**metadata, UNIQUE_KEY_METADATA: key_columns}
        if (promised := _contract_columns(props)) is not None:
            metadata = {**metadata, CONTRACT_METADATA: promised}
        if relation := metadata.get("phlo/relation"):
            tests = dbt_table_checks(str(unique_id), str(relation), nodes)
            metadata = {**metadata, **table_checks_metadata(tests)}

        checks = checks_by_asset.get(asset_key, [])
        if resource_type == "model":
            metadata.update(
                _dbt_transform_metadata(
                    unique_id,
                    props,
                    checks=checks,
                    sources=sources,
                    project_path=project_path,
                )
            )

        # Bind the model name and asset key via default arguments: a plain
        # closure would capture the loop variable by reference and every spec
        # would end up running whichever node was processed last.
        asset_test_names = test_names_by_asset.get(asset_key, ())

        def _runner(
            runtime: RuntimeContext,
            model=model_name,
            key=asset_key,
            uid=str(unique_id),
            test_names=asset_test_names,
        ) -> list[MaterializeResult | CheckResult]:
            """Execute one dbt-backed asset run and return materialization and
            check results for the bound model."""
            return _run_dbt_model(
                model_name=model,
                asset_key=key,
                project_dir=project_path,
                profiles_dir=profiles_path,
                runtime=runtime,
                manifest=manifest,
                translator=translator,
                test_names=test_names,
                unique_id=uid,
            )

        specs.append(
            AssetSpec(
                key=asset_key,
                group=group,
                description=description,
                kinds=kinds,
                tags=tags,
                metadata=metadata,
                # Seeds hold static reference data: one table, not one per day.
                partitions=None if resource_type == "seed" else PartitionSpec(kind="daily"),
                deps=deps,
                reads=reads,
                checks=checks,
                run=RunSpec(fn=_runner, group=run_group, cron=_model_cron(model_name, props)),
            )
        )

    logger.debug(
        "dbt_asset_specs_built",
        spec_count=len(specs),
        dbt_project_path=str(project_path),
    )
    return specs, asset_keys


def _domain_folder(project_path: Path, props: Mapping[str, Any]) -> str | None:
    """The domain folder that holds a model's file, also where dbt's project is elsewhere."""
    path = str(props.get("original_file_path") or "")
    if not path:
        return None
    file = Path(os.path.normpath(project_path / path))
    root = Path(os.path.normpath(resolve_project_root(None)))
    return folder_of(file.relative_to(root)) if file.is_relative_to(root) else folder_of(path)


def _contract_columns(props: Mapping[str, Any]) -> dict[str, str | None] | None:
    """The columns, with their types, of a model whose dbt contract is enforced."""
    config = props.get("config")
    contract = config.get("contract") if isinstance(config, Mapping) else None
    if not isinstance(contract, Mapping) or contract.get("enforced") is not True:
        return None
    columns = props.get("columns")
    return {
        str(name): str(column["data_type"]) if column.get("data_type") else None
        for name, column in (columns.items() if isinstance(columns, Mapping) else ())
        if isinstance(column, Mapping)
    }


def _model_approval(props: Mapping[str, Any]) -> dict[str, str]:
    """Read ``approve`` from a model's ``phlo:approve`` tag or ``meta.phlo.approve``."""
    return model_approval(tags=props.get("tags") or (), meta=_model_meta(props))


def _model_meta(props: Mapping[str, Any]) -> Any:
    config = props.get("config")
    return props.get("meta") or (config.get("meta") if isinstance(config, Mapping) else None)


def _model_cron(name: str, props: Mapping[str, Any]) -> str | None:
    """Read when a model is rebuilt by itself from ``meta.phlo.cron``."""
    meta = _model_meta(props)
    phlo_meta = meta.get("phlo") if isinstance(meta, Mapping) else None
    cron = phlo_meta.get("cron") if isinstance(phlo_meta, Mapping) else None
    if cron is None:
        return None
    problems = cron_problems(cron) if isinstance(cron, str) else ["It is not text."]
    if problems:
        raise PhloConfigError(
            message=f"The cron in meta.phlo of dbt model {name} cannot be used: "
            + " ".join(problems),
            suggestions=['Write a cron expression in quotes, such as cron: "0 6 * * *"'],
        )
    return cron


def build_dbt_source_checks() -> list[AssetCheckSpec]:
    """Build the checks for the dbt tests of sources, in every activated project.

    Projects that declare the same source with the same test share one check.
    """
    # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
    if active_transformation_provider() not in (None, "dbt"):
        return []
    settings = get_settings()
    checks: dict[tuple[str | None, str], AssetCheckSpec] = {}
    for project_path in settings.dbt_project_paths:
        if not (project_path / "dbt_project.yml").exists():
            continue
        profiles_path = settings.dbt_profiles_path_for(project_path)
        prefix = read_dbt_project_name(project_path) if settings.dbt_namespaced_asset_keys else None
        for check in source_test_checks(
            _load_project_manifest(project_path, profiles_path),
            DbtSpecTranslator(project_dir=project_path, key_prefix=prefix),
            project_dir=project_path,
            profiles_dir=profiles_path,
        ):
            checks.setdefault((check.table, check.name), check)
    return list(checks.values())


def build_dbt_asset_specs() -> list[AssetSpec]:
    """Build asset specifications for supported dbt nodes across all activated projects.

    Activates exactly one project by default (existing single-project
    behavior). When ``dbt_project_dirs`` (env ``DBT_PROJECT_DIRS``) lists
    several projects, each is compiled and merged into one asset graph.
    With ``dbt_namespaced_asset_keys`` (env ``DBT_NAMESPACED_ASSET_KEYS``),
    dbt-derived keys are prefixed with the project name to prevent
    cross-domain collisions. Collisions that survive namespacing raise
    ``PhloCapabilitySetupError``. Deps that no dbt project produces are
    recorded as ``phlo/external_deps`` metadata and validated against the
    complete asset graph by the capability aggregation point (see
    ``phlo.capabilities.external_refs``).
    """
    active_provider = active_transformation_provider()
    # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
    if active_provider not in (None, "dbt"):
        logger.debug("dbt_asset_specs_skipped_inactive_provider", active_provider=active_provider)
        return []

    settings = get_settings()
    project_paths = settings.dbt_project_paths
    namespaced = settings.dbt_namespaced_asset_keys

    if len(project_paths) > 1:
        logger.info(
            "dbt_multi_project_activation",
            project_count=len(project_paths),
            projects=[str(path) for path in project_paths],
        )

    all_specs: list[AssetSpec] = []
    key_owner: dict[str, Path] = {}
    seen_paths: set[Path] = set()
    seen_project_names: set[str] = set()
    for project_path in project_paths:
        resolved_path = project_path.resolve()
        if resolved_path in seen_paths:
            raise PhloCapabilitySetupError(
                capability="dbt",
                required=True,
                message=f"dbt project directory listed more than once: '{project_path}'",
                suggestions=[
                    "Remove the duplicate entry from DBT_PROJECT_DIRS",
                ],
            )
        seen_paths.add(resolved_path)
        project_name = read_dbt_project_name(project_path)
        if project_name in seen_project_names:
            raise PhloCapabilitySetupError(
                capability="dbt",
                required=True,
                message=(
                    f"dbt project name '{project_name}' is declared by more than one "
                    "activated project"
                ),
                suggestions=[
                    "Give each activated dbt project a unique name in its dbt_project.yml",
                ],
            )
        seen_project_names.add(project_name)
        key_prefix = project_name if namespaced else None
        specs, asset_keys = _build_project_asset_specs(
            project_path=project_path,
            project_name=project_name,
            key_prefix=key_prefix,
        )

        # A same-named model in two projects would silently merge into one
        # asset; namespacing prevents it, and any surviving collision must
        # fail loudly instead. Source-derived keys are exempt: two projects
        # declaring the same foreign source (e.g. another domain's raw table)
        # is the intended cross-domain reference pattern.
        for asset_key in sorted({spec.key for spec in specs}):
            owner = key_owner.get(asset_key)
            if owner is not None and owner != resolved_path:
                raise PhloCapabilitySetupError(
                    capability="dbt",
                    required=True,
                    message=(
                        f"dbt asset key collision across projects: '{asset_key}' is "
                        f"produced by both '{owner.name}' and '{project_name}'"
                    ),
                    suggestions=[
                        "Set DBT_NAMESPACED_ASSET_KEYS=1 to prefix dbt asset keys "
                        "with the dbt project name",
                        "Rename the colliding dbt model or source table",
                    ],
                )
            key_owner[asset_key] = resolved_path
        all_specs.extend(specs)

    # Deps that dbt itself does not produce are cross-provider references: the
    # asset a source names, or another project's models when this project
    # declares them as sources. Record
    # them so the capability aggregation point can validate them against the
    # complete asset graph once every provider has registered its specs.
    produced_keys = {spec.key for spec in all_specs}
    for spec in all_specs:
        external_deps = [dep for dep in spec.deps if dep not in produced_keys]
        if external_deps:
            spec.metadata[EXTERNAL_DEPS_METADATA_KEY] = sorted(external_deps)

    logger.debug(
        "dbt_asset_specs_built",
        spec_count=len(all_specs),
        project_count=len(project_paths),
    )
    return all_specs
