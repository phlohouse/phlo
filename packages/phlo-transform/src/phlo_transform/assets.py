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
from phlo.capabilities.interfaces import (
    EngineSession,
    RefQueryCatalogManager,
    SessionQueryEngine,
)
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


# Execution adapters the phlo-transform binary ships, by the SQL dialect they
# speak. This describes the binary, not the project: the project's query engine
# names its dialect through ``SessionQueryEngine.engine_session``.
BINARY_ADAPTERS = ("trino", "duckdb")


def _query_engine_resolution(runtime: RuntimeContext | None, *, discover: bool = False):
    if runtime is None and not discover:
        return None
    try:
        resolution = resolve_capability("query_engine", runtime=runtime)
        if resolution is None and discover:
            # A CLI process has not discovered plugins yet; do it once.
            from phlo.application.discovery import discover_capabilities

            discover_capabilities()
            resolution = resolve_capability("query_engine", runtime=runtime)
        return resolution
    # reason: capability lookup must not break discovery; settings fallback follows.
    except Exception:  # noqa: BLE001 - adapter resolution failure falls back to settings
        logger.warning("phlo_transform_query_engine_resolution_failed", exc_info=True)
        return None


def _engine_session(resolution: Any) -> EngineSession | None:
    """Return the session the resolved engine describes, if it describes one."""
    provider = getattr(resolution, "provider", None)
    if not isinstance(provider, SessionQueryEngine):
        return None
    return provider.engine_session(read_only=False)


def _run_catalog(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    resolution: Any,
    session: EngineSession | None,
) -> tuple[str | None, str | None]:
    """Return the target catalog and environment ref for a service-engine run."""

    ref: str | None = None
    if runtime is not None:
        routing = routing_from_context(runtime)
        ref = routing.ref
    catalog = settings.trino_catalog or (session.catalog if session is not None else None)
    if ref and ref != "main" and session is not None:
        provider = getattr(resolution, "provider", None)
        if isinstance(provider, RefQueryCatalogManager):
            catalog = provider.provision_ref_query_catalog(ref)
    return catalog, ref


def _resolve_adapter(
    settings: TransformSettings,
    resolution: Any,
    session: EngineSession | None,
    *,
    infer: bool,
) -> tuple[str | None, EngineSession | None]:
    """Pick the binary adapter and the engine session that targets it."""

    adapter = (settings.adapter or "").strip().lower() or None
    engine = getattr(resolution, "name", None) if resolution is not None else None
    if adapter is None and session is not None:
        adapter = session.dialect.lower()
    if adapter is None and engine is not None and session is None:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                f"The project's query engine '{engine}' does not describe a session "
                "phlo-transform can open"
            ),
            suggestions=[
                f"Select a query engine phlo-transform runs on ({', '.join(BINARY_ADAPTERS)}) "
                "with capabilities.defaults.query_engine",
                "Or configure the target explicitly with PHLO_TRANSFORM_ADAPTER",
            ],
        )
    # A session describes its own dialect; it is never another adapter's target.
    if session is not None and session.dialect.lower() != adapter:
        session = None
    if adapter is None:
        if settings.trino_endpoint:
            adapter = "trino"
        elif infer:
            adapter = "duckdb"
        else:
            return None, None
    if adapter not in BINARY_ADAPTERS:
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
                f"Select a query engine phlo-transform runs on ({', '.join(BINARY_ADAPTERS)}) "
                "with capabilities.defaults.query_engine",
                "Or set PHLO_TRANSFORM_ADAPTER to one of them",
            ],
        )

    return adapter, session


def adapter_invocation(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    *,
    infer: bool = True,
    discover: bool = False,
) -> tuple[list[str], dict[str, str | None]]:
    """Return the binary's adapter flags and the environment that carries secrets.

    The project's query engine supplies the target through
    ``SessionQueryEngine``: its dialect picks the binary adapter, a service
    engine gives the endpoint, and an in-process engine gives setup SQL that
    attaches the project's tables. Explicit ``PHLO_TRANSFORM_*`` settings win.
    Passwords and setup SQL travel in the environment, never on the command
    line. ``infer`` is False for CLI calls where the engine's own default and
    error guidance should apply when nothing at all is configured.
    """

    resolution = _query_engine_resolution(runtime, discover=discover)
    session = _engine_session(resolution) if resolution is not None else None
    adapter, session = _resolve_adapter(settings, resolution, session, infer=infer)
    if adapter is None:
        return [], {}

    environment: dict[str, str | None] = {}
    if session is not None and session.ca_file:
        environment["SSL_CERT_FILE"] = session.ca_file

    if adapter == "duckdb":
        args = ["--adapter", "duckdb"]
        if settings.duckdb_path:
            args.extend(["--duckdb-path", settings.duckdb_path])
        elif session is not None and session.setup_sql:
            # The setup attaches the project's tables; nothing is kept locally.
            args.extend(["--duckdb-path", ":memory:"])
        if session is not None and session.setup_sql and not settings.duckdb_path:
            environment["PHLO_TRANSFORM_DUCKDB_SETUP"] = ";\n".join(session.setup_sql) + ";"
        return args, environment

    endpoint = settings.trino_endpoint or (session.endpoint if session is not None else None)
    args = ["--adapter", "trino", "--trino-endpoint", endpoint or DEFAULT_TRINO_ENDPOINT]
    catalog, ref = _run_catalog(runtime, settings, resolution, session)
    if catalog:
        args.extend(["--catalog", catalog])
        args.extend(["--trino-catalog", catalog])
    if settings.trino_schema:
        args.extend(["--trino-schema", settings.trino_schema])
    user = settings.trino_user or (session.user if session is not None else None)
    if user:
        args.extend(["--trino-user", user])
    password = settings.trino_password or (session.password if session is not None else None)
    if password:
        environment["PHLO_TRINO_PASSWORD"] = password
    if ref and ref != "main":
        args.extend(["--environment", ref])
    return args, environment


def adapter_args(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    *,
    infer: bool = True,
) -> list[str]:
    """Return only the adapter flags; secrets need ``adapter_invocation``'s environment."""

    args, _environment = adapter_invocation(runtime, settings, infer=infer)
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
    adapter, environment = adapter_invocation(runtime, settings)
    args.extend(["--jobs", str(settings.jobs), *adapter])
    payload, invocation = run_json(
        workspace.binary,
        args,
        settings=settings,
        root=workspace.root,
        environment=environment,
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
    "adapter_invocation",
    "build_transform_asset_specs",
    "build_workspace_asset_specs",
    "has_dbt_project",
    "provider_is_active",
]
