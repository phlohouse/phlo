"""Asset specifications backed by a Phlo Transform workspace.

Each compiled model becomes one asset whose dependencies come from the
engine's own graph report. Compatible assets share one engine run, with
per-model materialisations and owned test results. Extra dependency models
in the engine plan do not emit unrequested asset results.
"""

from __future__ import annotations

from dataclasses import replace
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Any

from phlo.capabilities import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
    RuntimeContext,
    resolve_capability,
    routing_from_context,
)
from phlo.capabilities.asset_roles import ASSET_TYPE_TAG, TRANSFORM
from phlo.capabilities.interfaces import RefQueryCatalogManager
from phlo.config.env import resolve_project_root
from phlo.config.transformation import active_transformation_provider
from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger
from phlo.transform import get_transform_assets
from phlo.wap_approval import model_approval

from phlo_transform.binary import run_json
from phlo_transform.settings import TransformSettings, get_settings
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel, load_workspace

logger = get_logger(__name__)

DEFAULT_TRINO_ENDPOINT = "http://localhost:8080"


def has_dbt_project(project_root: Path) -> bool:
    """Return True when a dbt project exists in the project tree.

    Used only to pick the default owner when the project has not selected a
    transformation provider: existing dbt projects keep the graph they had
    before ``phlo-transform`` was installed. Once selected explicitly, the
    provider marker or environment variable always wins.
    """

    if (project_root / "dbt_project.yml").is_file():
        return True
    for marker in project_root.glob("workflows/**/dbt_project.yml"):
        if "dbt_packages" in marker.parts:
            continue
        return True
    return False


def provider_is_active(project_root: Path) -> bool:
    """Return True when the transform provider should own the asset graph."""

    active = active_transformation_provider(project_root)
    if active == "transform":
        return True
    if active == "dbt":
        return False
    return not has_dbt_project(project_root)


def _asset_key(model: WorkspaceModel, mode: str) -> str:
    return model.leaf_name if mode == "leaf" else model.name


def _key_map(workspace: TransformWorkspace, mode: str) -> dict[str, str]:
    keys: dict[str, str] = {}
    owners: dict[str, str] = {}
    for model in workspace.models:
        key = _asset_key(model, mode)
        owner = owners.get(key)
        if owner is not None and owner != model.name:
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=(
                    f"transform asset key collision: '{key}' is produced by both "
                    f"'{owner}' and '{model.name}'"
                ),
                suggestions=[
                    "Set PHLO_TRANSFORM_ASSET_KEY=logical to keep namespace-qualified keys",
                    "Rename one of the models",
                ],
            )
        owners[key] = model.name
        keys[model.name] = key
    return keys


def _check_name(test_name: str) -> str:
    return test_name.replace(".", "_").replace(" ", "_")


def _check_specs(
    workspace: TransformWorkspace, model: WorkspaceModel, key: str
) -> list[AssetCheckSpec]:
    return [
        AssetCheckSpec(
            name=_check_name(test.name),
            asset_key=key,
            blocking=True,
            description=f"phlo-transform test {test.name}",
        )
        for test in workspace.tests_for(model.name)
    ]


def _query_engine_resolution(runtime: RuntimeContext | None):
    if runtime is None:
        return None
    try:
        return resolve_capability("query_engine", runtime=runtime)
    # reason: capability lookup must not break discovery; settings fallback follows.
    except Exception:  # noqa: BLE001 - adapter resolution failure falls back to settings
        logger.warning("phlo_transform_query_engine_resolution_failed", exc_info=True)
        return None


def _trino_catalog(
    runtime: RuntimeContext | None, settings: TransformSettings
) -> tuple[str | None, str | None]:
    """Return the target catalog and environment ref for a run."""

    ref: str | None = None
    if runtime is not None:
        routing = routing_from_context(runtime)
        ref = routing.ref
    catalog = settings.trino_catalog
    resolution = _query_engine_resolution(runtime)
    # Only the Trino engine's catalog and branch catalogs apply to the Trino adapter.
    if resolution is not None and str(resolution.name).lower() != "trino":
        resolution = None
    if catalog is None and resolution is not None and resolution.metadata.get("default_catalog"):
        catalog = str(resolution.metadata["default_catalog"])
    if ref and ref != "main":
        provider = resolution.provider if resolution is not None else None
        if isinstance(provider, RefQueryCatalogManager):
            catalog = provider.provision_ref_query_catalog(ref)
    return catalog, ref


def adapter_args(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    *,
    infer: bool = True,
) -> list[str]:
    """Build adapter flags from settings and the resolved query engine.

    ``infer`` distinguishes orchestrated asset runs (where the Phlo query
    engine supplies the target) from the CLI (where the engine's own default
    and error guidance should apply unless an adapter was configured).
    """

    adapter = (settings.adapter or "").strip().lower() or None
    resolution = _query_engine_resolution(runtime)
    engine = getattr(resolution, "name", None) if resolution is not None else None
    if adapter is None and engine is not None:
        # The project's query engine picks the adapter by name; an engine the
        # binary has no adapter for fails below rather than borrowing Trino's.
        adapter = str(engine).lower()
    # Engine metadata describes the selected engine; it is never another
    # adapter's endpoint.
    same_engine = engine is None or str(engine).lower() == adapter
    metadata = resolution.metadata if resolution is not None and same_engine else {}
    endpoint = settings.trino_endpoint
    if endpoint is None and metadata.get("host"):
        endpoint = f"http://{metadata['host']}:{metadata.get('port', 8080)}"
    if adapter is None:
        if endpoint:
            adapter = "trino"
        elif infer:
            adapter = "duckdb"
        else:
            return []
    if adapter == "duckdb":
        args = ["--adapter", "duckdb"]
        if settings.duckdb_path:
            args.extend(["--duckdb-path", settings.duckdb_path])
        return args
    if adapter != "trino":
        source = (
            f"the project's query engine '{engine}'"
            if settings.adapter is None and engine is not None
            else f"adapter '{adapter}'"
        )
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"phlo-transform has no adapter for {source}",
            suggestions=[
                "Set PHLO_TRANSFORM_ADAPTER to trino or duckdb, or select a query engine "
                "phlo-transform supports with capabilities.defaults.query_engine"
            ],
        )

    args = ["--adapter", "trino", "--trino-endpoint", endpoint or DEFAULT_TRINO_ENDPOINT]
    catalog, ref = _trino_catalog(runtime, settings)
    if catalog:
        args.extend(["--catalog", catalog])
        args.extend(["--trino-catalog", catalog])
    if settings.trino_schema:
        args.extend(["--trino-schema", settings.trino_schema])
    if settings.trino_user:
        args.extend(["--trino-user", settings.trino_user])
    if settings.trino_password:
        args.extend(["--trino-password", settings.trino_password])
    if ref and ref != "main":
        args.extend(["--environment", ref])
    return args


def _column_lineage_metadata(
    workspace: TransformWorkspace,
    model: WorkspaceModel,
    settings: TransformSettings,
) -> dict[str, Any]:
    """Attach the engine's column inputs as Dagster column-lineage metadata."""
    try:
        from dagster import MetadataValue, TableColumnDep, TableColumnLineage
    except ImportError:
        return {}

    payload, invocation = run_json(
        workspace.binary,
        ["explain", model.name],
        settings=settings,
        root=workspace.root,
    )
    if payload is None or not invocation.ok:
        logger.warning("phlo_transform_column_lineage_unavailable", model=model.name)
        return {}

    model_payload = payload.get("model")
    model_payload = model_payload if isinstance(model_payload, dict) else {}
    columns = model_payload.get("columns")
    if not isinstance(columns, list):
        nested = model_payload.get("model")
        columns = nested.get("columns") if isinstance(nested, dict) else None
    if not isinstance(columns, list):
        return {}

    keys = _key_map(workspace, settings.asset_key_mode)
    lineage: dict[str, list[Any]] = {}
    for column in columns:
        if not isinstance(column, dict):
            continue
        name = column.get("name")
        inputs = column.get("inputs")
        if not isinstance(name, str) or not isinstance(inputs, list):
            continue
        dependencies: list[Any] = []
        for input_ref in inputs:
            if not isinstance(input_ref, str):
                continue
            relation, _, column_name = input_ref.rpartition(".")
            asset_key = keys.get(relation) or workspace.source_assets.get(relation)
            if not relation or not column_name or asset_key is None:
                continue
            dependency = TableColumnDep(asset_key=asset_key, column_name=column_name)
            if dependency not in dependencies:
                dependencies.append(dependency)
        if dependencies:
            lineage[name] = dependencies

    if not lineage:
        return {}
    return {
        "column_lineage": MetadataValue.column_lineage(
            TableColumnLineage(lineage),
        )
    }


def _run_model(
    workspace: TransformWorkspace,
    model: WorkspaceModel,
    key: str,
    settings: TransformSettings,
    runtime: RuntimeContext | None,
) -> list[MaterializeResult | CheckResult]:
    """Execute one model through the same report contract as a grouped run."""
    result = _run_models(workspace, {key: model}, settings, runtime)
    outcomes = list(result.outcomes[key])
    if result.error:
        outcomes = [
            replace(outcome, status="failure")
            if isinstance(outcome, MaterializeResult)
            else outcome
            for outcome in outcomes
        ]
    return outcomes


def _run_models(
    workspace: TransformWorkspace,
    models: dict[str, WorkspaceModel],
    settings: TransformSettings,
    runtime: RuntimeContext | None,
) -> RunGroupResult:
    """Run selected models once, preserving node outcomes and invocation errors."""
    if runtime is not None and runtime.tags.get("phlo/full_refresh_asset") in models:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message="Native full refresh is unsupported: --force does not replace incremental data",
            suggestions=[
                "Use an engine-supported replacement plan instead of phlo/full_refresh_asset"
            ],
        )
    args = ["run"]
    for model in models.values():
        args.extend(["--select", model.name])
    args.extend(["--jobs", str(settings.jobs), *adapter_args(runtime, settings)])
    payload, invocation = run_json(
        workspace.binary,
        args,
        settings=settings,
        root=workspace.root,
    )
    if payload is None:
        detail = (invocation.stderr or invocation.stdout).strip().splitlines()
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                "phlo-transform produced no run report" + (f": {detail[-1]}" if detail else "")
            ),
            suggestions=["Run the same command with --json to inspect the failure"],
        )

    status = payload.get("status")
    return RunGroupResult(
        outcomes={
            key: _model_results(workspace, model, key, settings, payload)
            for key, model in models.items()
        },
        error=(
            f"phlo-transform run failed (exit {invocation.returncode}, status {status})"
            if not invocation.ok or status != "passed"
            else None
        ),
    )


def _model_results(
    workspace: TransformWorkspace,
    model: WorkspaceModel,
    key: str,
    settings: TransformSettings,
    payload: dict,
) -> list[MaterializeResult | CheckResult]:
    """Attribute model and owned-test evidence without inheriting sibling failures."""
    model_report = next(
        (
            item
            for item in payload.get("models") or []
            if isinstance(item, dict) and item.get("model") == model.name
        ),
        {},
    )
    status = str(model_report.get("status") or "not_reported")
    test_results = {
        str(item.get("test")): item
        for item in payload.get("tests") or []
        if isinstance(item, dict) and item.get("test")
    }
    lineage_metadata = _column_lineage_metadata(workspace, model, settings)

    results: list[MaterializeResult | CheckResult] = []
    for test in workspace.tests_for(model.name):
        outcome = test_results.get(test.name)
        passed = outcome is not None and str(outcome.get("status")) == "passed"
        results.append(
            CheckResult(
                check_name=_check_name(test.name),
                asset_key=key,
                passed=passed,
                severity="error",
                metadata={
                    "test": test.name,
                    "status": str(outcome.get("status")) if outcome else "not_reported",
                    "row_count": outcome.get("row_count") if outcome else None,
                    "error": (
                        outcome.get("failure") or outcome.get("error")
                        if outcome
                        else "test did not report a result"
                    ),
                },
            )
        )

    results.append(
        MaterializeResult(
            status=(
                "success"
                if status in {"passed", "skipped", "cached"}
                and all(result.passed for result in results if isinstance(result, CheckResult))
                else "failure"
            ),
            metadata={
                "transform_model": model.name,
                "transform_target": model.target,
                "transform_materialization": model.materialization,
                "transform_version": model.version,
                "transform_workspace": str(workspace.root),
                "transform_run_id": payload.get("run_id"),
                "transform_plan_id": payload.get("plan_id"),
                "transform_status": status,
                "transform_action": model_report.get("action"),
                "transform_reasons": model_report.get("reasons") or [],
                "transform_previous_version": model_report.get("previous_version"),
                "transform_desired_version": model_report.get("desired_version"),
                "transform_sql_hash": model_report.get("sql_hash"),
                "transform_counts": payload.get("counts") or {},
                "transform_failure": model_report.get("failure"),
                "transform_duration_ms": model_report.get("duration_ms"),
                "transform_query_id": model_report.get("query_id"),
                "transform_tests": len(workspace.tests_for(model.name)),
                **lineage_metadata,
            },
        )
    )
    return results


def build_workspace_asset_specs(
    project_root: Path,
    settings: TransformSettings,
) -> list[AssetSpec]:
    """Build asset specs for every model in the project's transform workspace."""

    workspace = load_workspace(project_root, settings)
    if workspace is None:
        return []
    mode = settings.asset_key_mode
    keys = _key_map(workspace, mode)
    models = {keys[model.name]: model for model in workspace.models}

    def _group_runner(runtime: RuntimeContext, selected: frozenset[str]) -> RunGroupResult:
        return _run_models(
            workspace,
            {key: model for key, model in models.items() if key in selected},
            settings,
            runtime,
        )

    # Native tests run after all builds, so a checked parent must finish in
    # an earlier Dagster step before its descendants can execute.
    graph = {
        key: {keys[dep] for dep in model.depends_on if dep in keys} for key, model in models.items()
    }
    stages: dict[str, int] = {}
    for key in TopologicalSorter(graph).static_order():
        stages[key] = max(
            (stages[dep] + bool(workspace.tests_for(models[dep].name)) for dep in graph[key]),
            default=0,
        )
    run_groups = {
        stage: RunGroupSpec(name=f"transform_{stage}", fn=_group_runner)
        for stage in set(stages.values())
    }
    specs: list[AssetSpec] = []
    for model in workspace.models:
        key = keys[model.name]
        deps = [keys[dep] for dep in model.depends_on if dep in keys]
        source_assets = [
            workspace.source_assets[source]
            for source in model.sources
            if source in workspace.source_assets
        ]
        deps.extend(asset for asset in source_assets if asset not in deps)
        missing = [dep for dep in model.depends_on if dep not in keys]
        if missing:
            logger.warning(
                "phlo_transform_model_dependency_missing",
                model=model.name,
                missing=missing,
            )

        def _runner(
            runtime: RuntimeContext,
            bound_model: WorkspaceModel = model,
            bound_key: str = key,
        ) -> list[MaterializeResult | CheckResult]:
            return _run_model(
                workspace,
                bound_model,
                bound_key,
                settings,
                runtime,
            )

        specs.append(
            AssetSpec(
                key=key,
                group=model.group,
                description=f"Phlo Transform model {model.name}",
                kinds={"transform", "sql", model.materialization},
                tags={
                    "tool": "phlo-transform",
                    "provider": "transform",
                    ASSET_TYPE_TAG: TRANSFORM,
                    **model_approval(tags=tuple(model.tags)),
                },
                metadata={
                    "transform_engine": "phlo-transform",
                    "transform_model": model.name,
                    "transform_target": model.target,
                    "transform_materialization": model.materialization,
                    "transform_version": model.version,
                    "transform_path": model.path,
                    "transform_tags": list(model.tags),
                    "transform_test_names": [test.name for test in workspace.tests_for(model.name)],
                    "transform_sources": list(model.sources),
                    "transform_source_assets": source_assets,
                    "transform_workspace": str(workspace.root),
                },
                deps=deps,
                checks=_check_specs(workspace, model, key),
                run=RunSpec(
                    fn=_runner,
                    group=run_groups[stages[key]] if settings.group_execution else None,
                ),
            )
        )
    logger.info(
        "phlo_transform_asset_specs_built",
        workspace_root=str(workspace.root),
        spec_count=len(specs),
    )
    return specs


def build_transform_asset_specs(project_root: Path | None = None) -> list[AssetSpec]:
    """Return every transform asset: Python declarations plus workspace models.

    ``phlo.transform.sql`` declarations are ordinary Python assets and stay
    available regardless of which execution engine owns SQL workspaces. The
    native workspace contributes assets only when it is the active provider.
    """

    root = resolve_project_root(project_root)
    specs = list(get_transform_assets())
    settings = get_settings(root)
    if not provider_is_active(root):
        logger.info(
            "phlo_transform_provider_inactive",
            active_provider=active_transformation_provider(root),
            workspace=settings.root,
        )
        return specs
    specs.extend(build_workspace_asset_specs(root, settings))
    return specs


__all__ = [
    "adapter_args",
    "build_transform_asset_specs",
    "build_workspace_asset_specs",
    "has_dbt_project",
    "provider_is_active",
]
