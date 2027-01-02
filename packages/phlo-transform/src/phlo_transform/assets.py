"""Asset specifications backed by a phlo-transform workspace.

Each compiled model becomes one asset whose dependencies come from the
engine's own graph report. Compatible assets share one engine run, with
per-model materialisations and owned test results. Extra dependency models
in the engine plan do not emit unrequested asset results.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Any

from phlo.ai_functions.in_models import ModelTexts, engine_reader
from phlo.application.live_policies import follow_labels_before_build
from phlo.capabilities import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
    RuntimeContext,
    resolve_capability,
    routing_from_context,
)
from phlo.capabilities.asset_roles import (
    ASSET_TYPE_TAG,
    CONTRACT_METADATA,
    DESCRIPTION_TAG,
    FULL_REFRESH_TAG,
    GENERATED,
    PRIVATE_RUN_TAG,
    SUPPORTED,
    TRANSFORM,
    UNIQUE_KEY_METADATA,
)
from phlo.capabilities.full_refresh import full_refresh_parts, is_full_refresh
from phlo.capabilities.interfaces import (
    EngineSession,
    RefQueryCatalogManager,
    SessionQueryEngine,
)
from phlo.capabilities.refs import is_owned_ref, is_try_ref
from phlo.capabilities.specs import DOMAIN_FOLDER_METADATA
from phlo.config.env import resolve_project_root
from phlo.config.transformation import active_transformation_provider
from phlo.exceptions import PhloCapabilitySetupError, PhloConfigError
from phlo.failed_rows import failed_rows, rows_text
from phlo.logging import get_logger
from phlo.project_layout import folder_of
from phlo.run_evidence.declared import evidence_providers_tag
from phlo.table_checks import TableCheck, not_empty, table_checks_metadata, unique
from phlo.wap_approval import model_approval

from phlo_transform.binary import Invocation, binary_capabilities, require_feature, run_json
from phlo_transform.evidence import BUILT, RunEvents
from phlo_transform.evidence import PROVIDER as EVIDENCE_PROVIDER
from phlo_transform.model_answers import (
    one_report,
    reads_answers,
    runs_with_answers,
    uses_ai_functions,
)
from phlo_transform.private_runs import (
    isolated_workspace,
    private_copy,
    refuse_without_copy,
    state_environment,
)
from phlo_transform.settings import TransformSettings, get_settings
from phlo_transform.translate import dbt_projects
from phlo_transform.workspace import (
    TransformWorkspace,
    WorkspaceModel,
    load_workspace,
    reported_errors,
)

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
    return bool(dbt_projects(project_root))


def provider_is_active(project_root: Path) -> bool:
    """Return True when the transform provider should own the asset graph."""

    active = active_transformation_provider(project_root)
    if active == "transform":
        return True
    # ast-grep-ignore: no-tool-name-check, reason: the value that selects dbt in place of this package
    if active == "dbt":
        return False
    return not has_dbt_project(project_root)


def _asset_key(model: WorkspaceModel, mode: str) -> str:
    return model.leaf_name if mode == "leaf" else model.name


def asset_keys(workspace: TransformWorkspace, mode: str) -> dict[str, str]:
    """Return the asset key of each model, refusing two models with one key."""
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


def _comment(sql: str) -> str:
    """What the author of a test wrote above it, without the lines that phlo-transform reads."""
    said: list[str] = []
    for line in sql.strip().splitlines():
        text = line.strip()
        if not text.startswith("--"):
            break
        words = text.lstrip("-").strip()
        if words and not words.startswith("@"):
            said.append(words)
    return " ".join(said)


def _check_words(test_name: str, key: tuple[str, ...], sql: str | None = None) -> str:
    """What a test looks for. The tests that a contract makes are only named after it."""
    if sql is not None and (said := _comment(sql)):
        return said
    made = test_name.rpartition(".generated.")[2] if ".generated." in test_name else ""
    if made.startswith("not_null_"):
        return f"{made.removeprefix('not_null_')} is never empty"
    if made.startswith("unique_"):
        columns = made.removeprefix("unique_")
        if len(key) > 1 and columns == "_".join(sorted(key)):
            columns = f"{', '.join(key[:-1])} and {key[-1]}"
        return f"No two rows have the same {columns}"
    return f"The test {test_name}"


def _check_specs(
    workspace: TransformWorkspace, model: WorkspaceModel, key: str
) -> list[AssetCheckSpec]:
    return [
        AssetCheckSpec(
            name=_check_name(test.name),
            asset_key=key,
            blocking=not test.warns,
            description=_check_words(test.name, model.key, workspace.test_sql(test)),
        )
        for test in workspace.tests_for(model.name)
    ]


def _table_checks(workspace: TransformWorkspace, model: WorkspaceModel) -> list[TableCheck]:
    """The model's tests as SQL, to run again without building it."""
    if model.relation is None:
        return []

    def named(made: str) -> str:
        return _check_name(f"{model.name}.generated.{made}")

    checks = [
        not_empty(model.relation, column, name=named(f"not_null_{column}")) for column in model.key
    ]
    if model.key:
        name = named(f"unique_{'_'.join(sorted(model.key))}")
        checks.append(unique(model.relation, model.key, name=name))
    for test in workspace.tests_for(model.name):
        sql = workspace.test_sql(test) if test.targets else None
        if sql is not None:
            words = _check_words(test.name, model.key, sql)
            checks.append(TableCheck(_check_name(test.name), words, sql, warns=test.warns))
    return checks


# Adapters a binary that cannot be asked is assumed to ship: callers without
# an installed binary (previews, tests) validate against these. Every run asks
# the installed binary through ``capabilities --json`` instead.
DEFAULT_ADAPTERS = ("trino", "duckdb")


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
    except Exception:  # reason: adapter resolution failure falls back to settings
        logger.warning("phlo_transform_query_engine_resolution_failed", exc_info=True)
        return None


def _engine_session(resolution: Any, copy: str | None = None) -> EngineSession | None:
    """Return the session the resolved engine describes, if it describes one.

    ``copy`` is the ref of the private copy the session must be on.
    """
    provider = getattr(resolution, "provider", None)
    if not isinstance(provider, SessionQueryEngine):
        return None
    if copy is None:
        return provider.engine_session(read_only=False)
    if not isinstance(provider, RefQueryCatalogManager):
        return None
    return provider.engine_session(read_only=False, ref=copy)


def _branch_catalog(resolution: Any, ref: str, live: str | None) -> str:
    """Return the catalogue in which the query engine sees the branch ``ref``."""
    provider = resolution.provider
    if is_owned_ref(ref) and isinstance(provider, RefQueryCatalogManager):
        return provider.provision_ref_query_catalog(ref)
    catalog = None
    if callable(getattr(provider, "for_ref", None)):
        try:
            catalog = provider.for_ref(ref).engine_session(read_only=False).catalog
        except (PhloConfigError, ValueError):
            logger.debug("phlo_transform_branch_refused", ref=ref, exc_info=True)
    if catalog is None or catalog == live:
        # A run would change the live tables, and name only its state after the branch.
        raise PhloConfigError(
            message=f"The {resolution.name!r} query engine has no branch {ref!r}, "
            "so a run would change the live tables",
            suggestions=["Leave out --ref", "To build a model in a copy first, use `phlo try`"],
        )
    return catalog


def _run_catalog(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    resolution: Any,
    session: EngineSession | None,
    ref: str | None,
) -> tuple[str | None, str | None]:
    """Return the target catalogue and environment ref for a service-engine run.

    ``ref`` is the one that a person named; a run brings its own.
    """

    if runtime is not None:
        ref = routing_from_context(runtime).ref
    if is_try_ref(ref) and session is not None:
        # The session is on the copy already. Its state is a copy too, kept
        # under the live environment, so there is no other one to name.
        return session.catalog, None
    catalog = settings.trino_catalog or (session.catalog if session is not None else None)
    if ref and ref != "main" and session is not None:
        catalog = _branch_catalog(resolution, ref, session.catalog)
    return catalog, ref


def _resolve_adapter(
    settings: TransformSettings,
    resolution: Any,
    session: EngineSession | None,
    *,
    infer: bool,
    adapters: tuple[str, ...] = DEFAULT_ADAPTERS,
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
                f"Select a query engine phlo-transform runs on ({', '.join(adapters)}) "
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
    if adapter not in adapters:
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
                f"Select a query engine phlo-transform runs on ({', '.join(adapters)}) "
                "with capabilities.defaults.query_engine",
                "Or set PHLO_TRANSFORM_ADAPTER to one of them",
            ],
        )

    return adapter, session


def planned_adapter(settings: TransformSettings, binary: Path | None) -> str | None:
    """Return the engine adapter that a run would use, or None when nothing decides it.

    Raises ``PhloCapabilitySetupError`` for one that the engine does not have.
    """

    resolution = _query_engine_resolution(None, discover=True)
    adapters = (
        binary_capabilities(binary, settings).adapters if binary is not None else DEFAULT_ADAPTERS
    )
    adapter, _ = _resolve_adapter(
        settings, resolution, _engine_session(resolution), infer=False, adapters=adapters
    )
    return adapter


def _env_name(dialect: str, setting: str) -> str:
    return f"PHLO_{dialect}_{setting}".upper().replace("-", "_")


def _session_environment(adapter: str, session: EngineSession | None) -> dict[str, str | None]:
    """Carry a session to an adapter through its ``PHLO_<DIALECT>_*`` variables.

    The engine reads every adapter's connection from variables named after the
    dialect (``PHLO_CLICKHOUSE_ENDPOINT``, ``PHLO_SNOWFLAKE_ACCOUNT``), so a
    session's endpoint, user, password and named options map onto them without
    phlo knowing the adapter. Variables the session does not set are cleared,
    so an inherited value never points a run at another target.
    """

    if session is None:
        return {}
    environment: dict[str, str | None] = {
        _env_name(adapter, "endpoint"): session.endpoint,
        _env_name(adapter, "user"): session.user,
        _env_name(adapter, "password"): session.password,
    }
    for name, value in session.options.items():
        environment[_env_name(adapter, name)] = value
    return environment


def adapter_invocation(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    *,
    infer: bool = True,
    discover: bool = False,
    binary: Path | None = None,
    ref: str | None = None,
) -> tuple[list[str], dict[str, str | None]]:
    """Return the binary's adapter flags and the environment that carries secrets.

    The project's query engine supplies the target through
    ``SessionQueryEngine``: its dialect picks the binary adapter, a service
    engine gives the endpoint, and an in-process engine gives setup SQL that
    attaches the project's tables. Explicit ``PHLO_TRANSFORM_*`` settings win.
    Passwords and setup SQL travel in the environment, never on the command
    line. ``infer`` is False for CLI calls where the engine's own default and
    error guidance should apply when nothing at all is configured. With
    ``binary``, the adapter must be one the binary reports it ships. ``ref`` is
    the branch that a person asked for, which the query engine must have.
    """

    copy = private_copy(runtime)
    resolution = _query_engine_resolution(runtime, discover=discover)
    session = _engine_session(resolution, copy) if resolution is not None else None
    adapters = (
        binary_capabilities(binary, settings).adapters if binary is not None else DEFAULT_ADAPTERS
    )
    adapter, session = _resolve_adapter(
        settings, resolution, session, infer=infer, adapters=adapters
    )
    if copy is not None:
        refuse_without_copy(settings, adapter, session)
    # ast-grep-ignore: no-tool-name-check, reason: the engine's other adapters take no catalogue of a branch
    if ref and ref != "main" and session is not None and adapter != "trino":
        # The other adapters take no catalog of a branch, so this always refuses.
        _branch_catalog(resolution, ref, session.catalog)
    if adapter is None:
        return [], {}

    environment: dict[str, str | None] = {}
    if session is not None and session.ca_file:
        environment["SSL_CERT_FILE"] = session.ca_file

    # ast-grep-ignore: no-tool-name-check, reason: the engine takes other flags for each of its adapters
    if adapter not in {"trino", "duckdb"}:
        # Every other adapter takes its connection from the environment only.
        environment.update(_session_environment(adapter, session))
        return ["--adapter", adapter], environment

    # ast-grep-ignore: no-tool-name-check, reason: the engine takes other flags for each of its adapters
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
    catalog, ref = _run_catalog(runtime, settings, resolution, session, ref)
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


def _failure_detail(payload: dict[str, Any]) -> str:
    """Why the engine's failed models failed, so a run's error says it, not just a status."""
    reasons = []
    for entry in (*(payload.get("models") or ()), *(payload.get("tests") or ())):
        if not isinstance(entry, dict):
            continue
        if entry.get("test") and entry.get("status") == "blocked":
            continue  # It says which model failed, which that model says itself.
        failure = entry.get("failure")
        message = failure.get("message") if isinstance(failure, dict) else None
        if isinstance(message, str) and message.strip():
            name = entry.get("model") or entry.get("test") or entry.get("name") or "?"
            reasons.append(f"{name}: {message.strip()[:500]}")
    return ": " + "; ".join(reasons[:5]) if reasons else ""


class _WorkspaceRefused(Exception):
    """The engine's refusal to run a workspace it cannot compile, which may be any model's fault.

    ``error`` is what a person is told. ``broken`` has what is wrong with each model, when
    nothing else is wrong.
    """

    def __init__(self, error: PhloConfigError, broken: Mapping[str, str]) -> None:
        super().__init__(str(error))
        self.error = error
        self.broken = broken


def _workspace_errors(payload: dict[str, Any]) -> _WorkspaceRefused:
    found = reported_errors(payload)
    error = PhloConfigError(
        message="Nothing was built, because the transform workspace has errors: "
        + ("; ".join(found[:5]) or "the engine did not name them"),
        suggestions=["See them all: phlo transform plan"],
    )
    errors = [
        item
        for item in payload.get("diagnostics") or ()
        if isinstance(item, dict) and item.get("severity") == "error"
    ]
    broken: dict[str, str] = {}
    # A mistake in a test, or in the project itself, is not one to go on without.
    if not payload.get("error") and all(
        item.get("models") and not item.get("test") for item in errors
    ):
        broken = {str(name): str(item.get("message")) for item in errors for name in item["models"]}
    return _WorkspaceRefused(error, broken)


def adapter_args(
    runtime: RuntimeContext | None,
    settings: TransformSettings,
    *,
    infer: bool = True,
    binary: Path | None = None,
) -> list[str]:
    """Return only the adapter flags; secrets need ``adapter_invocation``'s environment."""

    args, _environment = adapter_invocation(runtime, settings, infer=infer, binary=binary)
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

    keys = asset_keys(workspace, settings.asset_key)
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
            if not relation or not column_name:
                continue
            upstream = [keys[relation]] if relation in keys else workspace.assets_behind(relation)
            for asset_key in upstream:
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
            replace(
                outcome,
                status="failure",
                metadata={
                    **outcome.metadata,
                    "error": outcome.metadata.get("error") or result.error,
                },
            )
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
    """Run selected models once, preserving node outcomes and invocation errors.

    The engine refuses a run that needs a model that it cannot build, so that model
    and those that read it fail here, and the others run without them. Some mistakes,
    such as a column that is not there, show only once the engine sees the tables.
    """
    refused = {
        key: _model_results(
            workspace,
            model,
            key,
            settings,
            {"models": [{"model": model.name, "status": "blocked", "failure": reason}]},
        )
        for key, model in models.items()
        if (reason := workspace.why_not_built(model.name))
    }
    models = {key: model for key, model in models.items() if key not in refused}
    if refused and not models:
        return RunGroupResult(outcomes=refused)
    try:
        result = _run_buildable(workspace, models, settings, runtime)
    except _WorkspaceRefused as refusal:
        found = _with_problems(workspace, refusal.broken)
        faulty = [model for model in models.values() if found.why_not_built(model.name)]
        # What stops all of them is said once, as the run's own error.
        if not faulty or len(faulty) == len(models):
            raise refusal.error from None
        result = _run_models(found, models, settings, runtime)
    return replace(result, outcomes={**refused, **result.outcomes})


def _with_problems(
    workspace: TransformWorkspace, problems: Mapping[str, str]
) -> TransformWorkspace:
    return replace(
        workspace,
        models=tuple(
            replace(model, problem=model.problem or problems.get(model.name))
            for model in workspace.models
        ),
    )


def _run_buildable(
    workspace: TransformWorkspace,
    models: dict[str, WorkspaceModel],
    settings: TransformSettings,
    runtime: RuntimeContext | None,
) -> RunGroupResult:
    """Run models that the engine can build.

    A run rebuilds all of them from scratch, or none.
    """
    copy = private_copy(runtime)
    if copy is not None:
        workspace = isolated_workspace(workspace, copy, models.values(), settings)
    follow_labels_before_build()
    args = ["run"]
    for model in models.values():
        args.extend(["--select", model.name])
    full_refresh = runtime is not None and any(is_full_refresh(runtime.tags, key) for key in models)
    partition_key = runtime.partition_key if runtime is not None else None
    partitioned = [model.name for model in models.values() if model.partition_column]
    if full_refresh:
        require_feature(workspace.binary, settings, "full_refresh", "rebuild models from scratch")
        args.append("--full-refresh")
    elif partition_key and partitioned:
        if len(partitioned) != len(models):
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=(
                    f"partition {partition_key} was requested for a run that also selects "
                    "unpartitioned transform models"
                ),
                suggestions=["Run partitioned and unpartitioned models separately"],
            )
        require_feature(workspace.binary, settings, "partition_key", "run one partition")
        args.extend(["--partition-key", _partition_date(partition_key)])
    # Without a run there is no orchestrator that has discovered the query engine.
    adapter, environment = adapter_invocation(
        runtime, settings, discover=runtime is None, binary=workspace.binary
    )
    if copy is not None:
        environment.update(state_environment(workspace))
    args.extend(["--jobs", str(settings.jobs)])
    events = RunEvents(workspace, models, runtime, asset_keys(workspace, settings.asset_key))
    events.start()
    try:
        if reads_answers(workspace, [model.name for model in models.values()]):
            payload, invocation = _run_with_answers(
                workspace, args, adapter, settings, environment, runtime
            )
        else:
            payload, invocation = run_json(
                workspace.binary,
                [*args, *adapter],
                settings=settings,
                root=workspace.root,
                environment=environment,
            )
    except Exception as exc:
        events.finish(error=str(exc), payload=None)
        raise
    if payload is None:
        detail = (invocation.stderr or invocation.stdout).strip().splitlines()
        events.finish(error="phlo-transform produced no run report", payload=None)
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                "phlo-transform produced no run report" + (f": {detail[-1]}" if detail else "")
            ),
            suggestions=["Run the same command with --json to inspect the failure"],
        )

    if payload.get("blocked"):
        refused = _workspace_errors(payload)
        events.finish(error=str(refused), payload=None)
        raise refused

    if invocation.ok:
        payload = _with_other_tests(workspace, models, payload, adapter, settings, environment)
    status = payload.get("status")
    error = (
        f"phlo-transform run failed (exit {invocation.returncode}, status {status})"
        + _failure_detail(payload)
        if not invocation.ok or status != "passed"
        else None
    )
    outcomes = {
        key: _model_results(workspace, model, key, settings, payload, published=copy is None)
        for key, model in models.items()
    }
    events.finish(error=error, payload=payload, checks=_checks_that_ran(outcomes))
    return RunGroupResult(outcomes=outcomes, error=error)


def _checks_that_ran(
    outcomes: dict[str, list[MaterializeResult | CheckResult]],
) -> dict[str, list[dict[str, Any]]]:
    """What the run's event says of each model's tests, without those that did not run."""
    ran = {
        key: [
            {
                "check_name": result.check_name,
                "passed": result.passed,
                "severity": result.severity,
            }
            for result in results
            if isinstance(result, CheckResult) and not result.metadata.get("not_run")
        ]
        for key, results in outcomes.items()
    }
    return {key: checks for key, checks in ran.items() if checks}


def _with_other_tests(
    workspace: TransformWorkspace,
    models: dict[str, WorkspaceModel],
    payload: dict[str, Any],
    adapter: list[str],
    settings: TransformSettings,
    environment: dict[str, str | None],
) -> dict[str, Any]:
    """The report with the tests that a run leaves out, since they also read a model that the
    run has nothing to do with. That model's table is there already."""
    reported = {item.get("test") for item in payload.get("tests") or [] if isinstance(item, dict)}
    left_out = [
        test
        for model in models.values()
        for test in workspace.tests_for(model.name)
        if test.targets and test.name not in reported
    ]
    if not left_out:
        return payload
    names = sorted({target for test in left_out for target in test.targets})
    select = [arg for name in names for arg in ("--select", name)]
    found, _ = run_json(
        workspace.binary,
        ["test", *select, *adapter],
        settings=settings,
        root=workspace.root,
        environment=environment,
    )
    wanted = {test.name for test in left_out}
    ran = [item for item in (found or {}).get("tests") or [] if item.get("test") in wanted]
    failed = any(item.get("status") not in _HELD for item in ran)
    return {
        **payload,
        "tests": [*(payload.get("tests") or []), *ran],
        "status": "failed" if failed else payload.get("status"),
    }


def _run_with_answers(
    workspace: TransformWorkspace,
    args: list[str],
    adapter: list[str],
    settings: TransformSettings,
    environment: dict[str, str | None],
    runtime: RuntimeContext | None,
) -> tuple[dict[str, Any] | None, Invocation]:
    """Run models that need answers from a model, in as many parts as that takes."""
    key = runtime.partition_key if runtime is not None else None
    texts = ModelTexts(
        resolve_project_root(None),
        engine_reader(runtime, routing_from_context(runtime).ref if runtime is not None else None),
    )
    reports: list[dict[str, Any]] = []
    runs = runs_with_answers(
        workspace,
        args[1:],
        adapter,
        texts,
        settings=settings,
        environment=environment,
        partition_key=_partition_date(key) if key else None,
    )
    with closing(runs):
        for inputs, given in runs:
            payload, invocation = run_json(
                workspace.binary,
                [args[0], *given],
                settings=settings,
                root=inputs.root,
                environment=environment,
            )
            if payload is None or payload.get("blocked"):
                return payload, invocation
            reports.append(payload)
            if not invocation.ok:
                break
    return one_report(reports), invocation


def _partition_date(partition_key: str) -> str:
    """Return the ISO day of a daily partition key (``2026-09-10``)."""

    return partition_key.strip()[:10]


_DONE = BUILT | {"inlined"}
# How a test ends that did not look at anything.
_NOT_RUN = frozenset({"not_reported", "blocked", "cancelled"})
# How a test ends when nothing has to stop for it.
_HELD = frozenset({"passed", "warned"})


def _said(failure: object) -> object:
    """What a failure in a report says, without the rest that is recorded of it."""
    return failure.get("message") or failure if isinstance(failure, dict) else failure


def _failure_text(
    status: str,
    model_report: dict,
    results: list[MaterializeResult | CheckResult],
    refused: list[str],
) -> dict[str, str]:
    """The failed result's ``error``: the model's own failure, else its failed tests.

    ``refused`` is why the engine built nothing, for a model that it does not report.
    """
    if status not in _DONE:
        reason = _said(model_report.get("failure")) or "; ".join(refused[:5])
        return {"error": str(reason or f"the engine reported status {status!r}")}
    failed = [
        f"{result.check_name} failed ({result.metadata.get('error') or result.metadata['status']})"
        for result in results
        if isinstance(result, CheckResult) and not result.passed and result.severity == "error"
    ]
    rows = "".join(
        rows_text(
            result.check_name,
            result.metadata.get("failed_rows") or [],
            result.metadata.get("failed_count"),
        )
        for result in results
        if isinstance(result, CheckResult) and not result.passed and result.severity == "error"
    )
    return {"error": "; ".join(failed) + rows} if failed else {}


def _model_results(
    workspace: TransformWorkspace,
    model: WorkspaceModel,
    key: str,
    settings: TransformSettings,
    payload: dict,
    *,
    published: bool = True,
) -> list[MaterializeResult | CheckResult]:
    """Attribute model and owned-test evidence without inheriting sibling failures.

    ``published`` is false when the run wrote private copies, whose rows the
    project's query engine does not serve.
    """
    model_report = next(
        (
            item
            for item in payload.get("models") or []
            if isinstance(item, dict) and item.get("model") == model.name
        ),
        {},
    )
    # An ephemeral model has no table: the engine puts its SQL in the models that read
    # it, and has nothing to report of it.
    inlined = model.materialization == "ephemeral"
    status = str(model_report.get("status") or ("inlined" if inlined else "not_reported"))
    test_results = {
        str(item.get("test")): item
        for item in payload.get("tests") or []
        if isinstance(item, dict) and item.get("test")
    }
    lineage_metadata = _column_lineage_metadata(workspace, model, settings)
    built = status in _DONE

    results: list[MaterializeResult | CheckResult] = []
    for test in workspace.tests_for(model.name):
        outcome = test_results.get(test.name)
        ended = str(outcome.get("status")) if outcome else "not_reported"
        rows = (
            failed_rows(outcome.get("sql"), resolve_project_root(None))
            if outcome is not None and published
            else []
        )
        results.append(
            CheckResult(
                check_name=_check_name(test.name),
                asset_key=key,
                passed=ended == "passed",
                severity="warn" if ended == "warned" else "error",
                metadata={
                    "test": test.name,
                    "status": ended,
                    "failed_count": outcome.get("row_count") if outcome else None,
                    "error": (
                        _said(outcome.get("failure") or outcome.get("error"))
                        if outcome
                        else "test did not report a result"
                    ),
                    **({"failed_rows": rows} if rows else {}),
                    **({"not_run": True} if ended in _NOT_RUN else {}),
                },
            )
        )

    results.append(
        MaterializeResult(
            status=(
                "success"
                if built
                and all(
                    result.passed or result.severity == "warn"
                    for result in results
                    if isinstance(result, CheckResult)
                )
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
                **_failure_text(status, model_report, results, reported_errors(payload)),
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
    mode = settings.asset_key
    keys = asset_keys(workspace, mode)
    models = {keys[model.name]: model for model in workspace.models}

    def _group_runner(runtime: RuntimeContext, selected: frozenset[str]) -> RunGroupResult:
        outcomes: dict[str, Any] = {}
        for part, _full_refresh in full_refresh_parts(selected, runtime.tags, graph):
            built = _run_models(
                workspace,
                {key: model for key, model in models.items() if key in part},
                settings,
                runtime,
            )
            outcomes.update(built.outcomes)
            if built.error is not None:
                return RunGroupResult(outcomes=outcomes, error=built.error)
        return RunGroupResult(outcomes=outcomes, error=None)

    # Tests that can stop something run after all builds, so a checked parent must
    # finish in an earlier step before its descendants can execute. (Tests of
    # sources run before the builds, and the engine stops the readers.) So must the
    # parents of a model whose texts phlo reads before it runs the engine.
    graph = {
        key: {keys[dep] for dep in workspace.built_before(model.name) if dep in keys}
        for key, model in models.items()
    }
    asking = {key for key, model in models.items() if uses_ai_functions(workspace, model)}
    stopping = {
        key
        for key, model in models.items()
        if any(test.targets and not test.warns for test in workspace.tests_for(model.name))
    }
    stages: dict[str, int] = {}
    for key in TopologicalSorter(graph).static_order():
        stages[key] = max(
            (stages[dep] + (key in asking or dep in stopping) for dep in graph[key]),
            default=0,
        )

    # A run's assets share one partitioning, so daily-partitioned models
    # group apart from unpartitioned ones at the same stage.
    def _group_of(key: str) -> tuple[int, bool]:
        return stages[key], models[key].partition_column is not None

    run_groups = {
        group: RunGroupSpec(
            name=f"transform_{group[0]}" + ("_daily" if group[1] else ""),
            fn=_group_runner,
        )
        for group in {_group_of(key) for key in models}
    }
    specs: list[AssetSpec] = []
    for model in workspace.models:
        key = keys[model.name]
        reason = workspace.why_not_built(model.name)
        deps = [keys[dep] for dep in workspace.built_before(model.name) if dep in keys]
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
                # The SQL says how it is made. What it is, people say in `descriptions/`.
                description=None,
                kinds={"transform", "sql", model.materialization},
                tags={
                    "tool": "phlo-transform",
                    "provider": "transform",
                    ASSET_TYPE_TAG: TRANSFORM,
                    DESCRIPTION_TAG: GENERATED,
                    FULL_REFRESH_TAG: SUPPORTED,
                    PRIVATE_RUN_TAG: SUPPORTED,
                    **model_approval(tags=tuple(model.tags)),
                    **evidence_providers_tag(EVIDENCE_PROVIDER),
                },
                metadata={
                    "transform_engine": "phlo-transform",
                    "transform_model": model.name,
                    **({"phlo/relation": model.relation} if model.relation else {}),
                    **({UNIQUE_KEY_METADATA: list(model.key)} if model.key else {}),
                    **(
                        {CONTRACT_METADATA: workspace.contracts[model.name]}
                        if model.name in workspace.contracts
                        else {}
                    ),
                    **table_checks_metadata(_table_checks(workspace, model)),
                    **({"owner": model.owner} if model.owner else {}),
                    "transform_target": model.target,
                    "transform_materialization": model.materialization,
                    "transform_version": model.version,
                    "transform_path": model.path,
                    **(
                        {DOMAIN_FOLDER_METADATA: folder}
                        if (folder := folder_of(model.path or ""))
                        else {}
                    ),
                    **({"transform_problem": reason} if reason else {}),
                    "transform_tags": list(model.tags),
                    "transform_test_names": [test.name for test in workspace.tests_for(model.name)],
                    "transform_sources": list(model.sources),
                    "transform_source_assets": source_assets,
                    "transform_workspace": str(workspace.root),
                    **(
                        {"transform_partition_column": model.partition_column}
                        if model.partition_column
                        else {}
                    ),
                },
                deps=deps,
                reads={
                    source: None
                    for source in model.sources
                    if source not in workspace.source_assets
                },
                partitions=PartitionSpec(kind="daily") if model.partition_column else None,
                checks=_check_specs(workspace, model, key),
                run=RunSpec(
                    fn=_runner,
                    cron=workspace.cron_for(model.name),
                    group=run_groups[_group_of(key)] if settings.group_execution else None,
                ),
            )
        )
    logger.debug(
        "phlo_transform_asset_specs_built",
        workspace_root=str(workspace.root),
        spec_count=len(specs),
    )
    return specs


def build_transform_asset_specs(project_root: Path | None = None) -> list[AssetSpec]:
    """Return one asset per workspace model, when this is the active provider."""

    root = resolve_project_root(project_root)
    settings = get_settings(root)
    if not provider_is_active(root):
        logger.debug(
            "phlo_transform_provider_inactive",
            active_provider=active_transformation_provider(root),
            workspace=settings.root,
        )
        return []
    return build_workspace_asset_specs(root, settings)


__all__ = [
    "adapter_args",
    "adapter_invocation",
    "asset_keys",
    "build_transform_asset_specs",
    "build_workspace_asset_specs",
    "has_dbt_project",
    "provider_is_active",
]
