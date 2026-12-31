"""``phlo transform`` CLI commands.

The group is a thin, testable wrapper around the engine's own commands: it
resolves the workspace and binary, forwards selection and adapter flags, and
prints the engine's report. Semantic answers always come from the binary, so
the CLI cannot drift from the engine's compiler or planner.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from pathlib import Path

import click
from phlo.ai_functions.in_models import ModelTexts, engine_reader
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error
from phlo.cli.starts_runs import starts_runs
from phlo.config.env import load_project_env, resolve_project_root
from phlo.config.transformation import (
    KNOWN_PROVIDERS,
    active_transformation_provider,
    normalise_provider,
    set_active_transformation_provider,
)
from phlo.exceptions import PhloCapabilitySetupError
from phlo.plugins.base import cli_command_plugin_class

from phlo_transform.assets import adapter_invocation, asset_keys, planned_adapter
from phlo_transform.authorization import get_transform_adapter
from phlo_transform.binary import (
    Invocation,
    binary_version,
    find_binary,
    install_binary,
    install_from_source,
    run_cli,
)
from phlo_transform.contract import (
    add_contract,
    contract_file,
    contract_text,
    existing_columns,
    model_columns,
)
from phlo_transform.model_answers import (
    one_report,
    planned_models,
    runs_with_answers,
    uses_ai_functions,
    with_model_answers,
)
from phlo_transform.settings import TransformSettings, get_settings
from phlo_transform.translate import translate_dbt_project
from phlo_transform.workspace import TransformWorkspace, load_workspace


def _project_root() -> Path:
    return resolve_project_root()


def _settings(root: Path | None = None) -> TransformSettings:
    return get_settings(root or _project_root())


def _require_workspace(settings: TransformSettings) -> TransformWorkspace:
    project_root = _project_root()
    workspace = load_workspace(project_root, settings)
    if workspace is None:
        raise user_error(
            "no phlo-transform workspace found",
            missing=project_root / "phlo.toml",
            details=[
                "Create phlo.toml with the line [transform] in it, and put models in domains/<domain>/transform/",
                "Or set PHLO_TRANSFORM_ROOT to the folder that has one",
            ],
        )
    return workspace


def _forward(
    workspace: TransformWorkspace,
    command: str,
    args: list[str],
    *,
    settings: TransformSettings,
    as_json: bool,
    include_adapter: bool = False,
    adapter_override: str | None = None,
    ref: str | None = None,
    partition_key: str | None = None,
) -> None:
    environment: dict[str, str | None] = {}
    adapter: list[str] = []
    if include_adapter:
        effective = (
            settings.model_copy(update={"adapter": adapter_override})
            if adapter_override
            else settings
        )
        adapter, environment = adapter_invocation(
            None, effective, infer=False, discover=True, binary=workspace.binary, ref=ref
        )
    asks = command in {"plan", "run"} and any(
        uses_ai_functions(workspace, model) for model in workspace.models
    )
    if asks and adapter:
        runs: Iterator[tuple[TransformWorkspace, list[str]]] = _with_answers(
            workspace,
            command,
            args,
            adapter,
            settings=settings,
            environment=environment,
            ref=ref,
            partition_key=partition_key,
        )
    else:
        runs = iter([(workspace, [*args, *adapter])])
    said: list[str] = []
    for place, given in runs:
        invocation = _engine(place, command, given, settings, as_json, environment)
        if invocation.stdout:
            said.append(invocation.stdout.rstrip())
            if not as_json:
                show.raw(said[-1])
        if invocation.stderr:
            show.raw(invocation.stderr.rstrip(), err=True)
        if not invocation.ok:
            break
    if as_json and len(said) > 1:
        show.raw(json.dumps(one_report([json.loads(report) for report in said]), indent=2))
    elif as_json and said:
        show.raw(said[0])
    if not invocation.ok:
        raise SystemExit(invocation.returncode)


def _engine(
    workspace: TransformWorkspace,
    command: str,
    args: list[str],
    settings: TransformSettings,
    as_json: bool,
    environment: dict[str, str | None],
) -> Invocation:
    return run_cli(
        workspace.binary,
        [command, *args],
        settings=settings,
        root=workspace.root,
        extra_args=["--json"] if as_json else None,
        environment=environment,
    )


def _with_answers(
    workspace: TransformWorkspace,
    command: str,
    args: list[str],
    adapter: list[str],
    *,
    settings: TransformSettings,
    environment: dict[str, str | None],
    ref: str | None,
    partition_key: str | None,
) -> Generator[tuple[TransformWorkspace, list[str]]]:
    """Where to run the engine, and with what, when a model uses the ``ai_`` functions."""
    texts = ModelTexts(_project_root(), engine_reader(ref=ref), ask=command == "run", say=_say)
    if command == "run":
        yield from runs_with_answers(
            workspace,
            args,
            adapter,
            texts,
            settings=settings,
            environment=environment,
            partition_key=partition_key,
        )
        return
    given = [*args, *adapter]
    with with_model_answers(
        workspace,
        planned_models(workspace, given, settings=settings, environment=environment),
        texts,
        dialect=adapter[adapter.index("--adapter") + 1],
        partition_key=partition_key,
    ) as answered:
        yield answered, given


def _say(words: str) -> None:
    show.meanwhile(words)


@click.group("transform")
def transform_group() -> None:
    """phlo-transform workspace commands (check, plan, run, test, lineage)."""


@transform_group.command("install")
@click.option(
    "--from-source",
    is_flag=True,
    help="Build the engine with Rust's cargo instead of downloading it (15 to 20 minutes).",
)
@click.option("--force", is_flag=True, help="Replace an already installed binary.")
@json_option
def install_cmd(output_json: bool, from_source: bool, force: bool) -> None:
    """Install the engine this phlo is tested with into .phlo/bin.

    Commands outside the stack download it by themselves when they first need
    it; use this to have it ready before then.
    """
    enforce_surface_mutation_authorization("transform.install", get_transform_adapter)
    settings = _settings()
    if from_source:
        binary = install_from_source(_project_root(), settings, force=force)
    else:
        binary = install_binary(_project_root(), force=force)
    reported = binary_version(binary, settings)
    if output_json:
        echo_json({"binary": str(binary), "version": reported or None})
        return
    show.done("Installed the phlo-transform engine", [("File", binary), ("Version", reported)])


@transform_group.command("check")
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def check_cmd(as_json: bool) -> None:
    """Compile the workspace and print diagnostics."""
    settings = _settings()
    workspace = _require_workspace(settings)
    asset_keys(workspace, settings.asset_key)
    planned_adapter(settings, workspace.binary)
    _forward(workspace, "check", [], settings=settings, as_json=as_json)


@transform_group.command("plan")
@click.option("--select", "select", multiple=True, help="Model selector (repeatable).")
@click.option("--exclude", "exclude", multiple=True, help="Exclude selector (repeatable).")
@click.option("--upstream", is_flag=True, help="Include transitive dependencies.")
@click.option("--downstream", is_flag=True, help="Include transitive dependents.")
@click.option("--force", is_flag=True, help="Plan a rebuild regardless of state.")
@click.option("--full-refresh", is_flag=True, help="Plan rebuilding selected models from scratch.")
@click.option(
    "--partition-key", default=None, help="Plan one day (YYYY-MM-DD) of partition models."
)
@click.option("--ref", default=None, help="Logical environment / Nessie reference.")
@click.option(
    "--adapter",
    default=None,
    help="Execution adapter (one the engine reports: phlo-transform capabilities).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def plan_cmd(
    select: tuple[str, ...],
    exclude: tuple[str, ...],
    upstream: bool,
    downstream: bool,
    force: bool,
    full_refresh: bool,
    partition_key: str | None,
    ref: str | None,
    adapter: str | None,
    as_json: bool,
) -> None:
    """Explain what would change and why."""
    settings = _settings()
    args = _selection_args(select, exclude, upstream, downstream, force, ref)
    args.extend(_rebuild_args(full_refresh, partition_key))
    _forward(
        _require_workspace(settings),
        "plan",
        args,
        settings=settings,
        as_json=as_json,
        include_adapter=True,
        adapter_override=adapter,
        ref=ref,
        partition_key=partition_key,
    )


@transform_group.command("run")
@click.option("--select", "select", multiple=True, help="Model selector (repeatable).")
@click.option("--exclude", "exclude", multiple=True, help="Exclude selector (repeatable).")
@click.option("--upstream", is_flag=True, help="Include transitive dependencies.")
@click.option("--downstream", is_flag=True, help="Include transitive dependents.")
@click.option("--force", is_flag=True, help="Rebuild selected models regardless of state.")
@click.option(
    "--full-refresh",
    is_flag=True,
    help="Rebuild selected models from scratch; incremental tables are recreated.",
)
@click.option(
    "--partition-key",
    default=None,
    help="Rebuild one day (YYYY-MM-DD) of single-column partition models.",
)
@click.option("--ref", default=None, help="Logical environment / Nessie reference.")
@click.option(
    "--adapter",
    default=None,
    help="Execution adapter (one the engine reports: phlo-transform capabilities).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
@starts_runs
def run_cmd(
    select: tuple[str, ...],
    exclude: tuple[str, ...],
    upstream: bool,
    downstream: bool,
    force: bool,
    full_refresh: bool,
    partition_key: str | None,
    ref: str | None,
    adapter: str | None,
    as_json: bool,
) -> None:
    """Plan, apply, and test the selected models."""
    enforce_surface_mutation_authorization("transform.run", get_transform_adapter)
    settings = _settings()
    args = _selection_args(select, exclude, upstream, downstream, force, ref)
    args.extend(_rebuild_args(full_refresh, partition_key))
    _forward(
        _require_workspace(settings),
        "run",
        args,
        settings=settings,
        as_json=as_json,
        include_adapter=True,
        adapter_override=adapter,
        ref=ref,
        partition_key=partition_key,
    )


@transform_group.command("test")
@click.option("--select", "select", multiple=True, help="Model selector (repeatable).")
@click.option("--ref", default=None, help="Logical environment / Nessie reference.")
@click.option(
    "--adapter",
    default=None,
    help="Execution adapter (one the engine reports: phlo-transform capabilities).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def test_cmd(select: tuple[str, ...], ref: str | None, adapter: str | None, as_json: bool) -> None:
    """Run workspace tests against the selected models."""
    settings = _settings()
    args = _selection_args(select, (), False, False, False, ref)
    _forward(
        _require_workspace(settings),
        "test",
        args,
        settings=settings,
        as_json=as_json,
        include_adapter=True,
        adapter_override=adapter,
        ref=ref,
    )


@transform_group.command("list")
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def list_cmd(as_json: bool) -> None:
    """List compiled models, dependencies, and tests."""
    settings = _settings()
    _forward(_require_workspace(settings), "list", [], settings=settings, as_json=as_json)


@transform_group.command("explain")
@click.argument("model")
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def explain_cmd(model: str, as_json: bool) -> None:
    """Explain one model: SQL, columns, lineage, and state."""
    settings = _settings()
    _forward(_require_workspace(settings), "explain", [model], settings=settings, as_json=as_json)


@transform_group.command("contract")
@click.argument("model")
@click.option("--dry-run", is_flag=True, help="Print the contract without writing it.")
@json_option
def contract_cmd(output_json: bool, model: str, dry_run: bool) -> None:
    """Promise a model's columns: write them, with their types, into contracts/MODEL.toml.

    After that, a change that drops or renames one of them, or gives it another
    type, builds nothing.
    """
    if not dry_run:
        enforce_surface_mutation_authorization("transform.contract", get_transform_adapter)
    settings = _settings()
    workspace = _require_workspace(settings)
    found = workspace.model(model) or next(
        (item for item in workspace.models if item.leaf_name == model), None
    )
    if found is None:
        raise user_error(f"there is no model called {model}", run="phlo transform list")
    listed = existing_columns(workspace.root, found.name)
    columns = model_columns(workspace, found, settings)
    if listed:
        missing = [name for name in columns if name not in listed]
        raise user_error(
            f"{found.name} already has a contract",
            details=[
                f"Columns that it leaves out: {', '.join(missing)}"
                if missing
                else "It lists every column",
                f"To write it again, take its lines out of {contract_file(workspace.root, found.name)} first",
            ],
        )
    if not columns:
        raise user_error(
            f"nothing tells which columns {found.name} has yet",
            run=f"phlo run {found.leaf_name}",
        )
    text = contract_text(found.name, columns)
    path = None if dry_run else add_contract(workspace.root, found.name, text)
    if output_json:
        echo_json({"model": found.name, "columns": columns, "written": str(path) if path else None})
        return
    show.raw(text)
    if untyped := [name for name, kind in columns.items() if kind is None]:
        show.warning(f"No type is known for {show.names(untyped)}. Only the name is promised.")
    if path:
        show.done(f"Wrote the contract of {found.name}", [("File", path)])


@transform_group.command("lineage")
@click.option(
    "--format",
    "lineage_format",
    type=click.Choice(["graph", "openlineage"]),
    default="graph",
    show_default=True,
    help="Export format.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def lineage_cmd(lineage_format: str, as_json: bool) -> None:
    """Export the workspace lineage graph."""
    settings = _settings()
    args = ["--format", lineage_format]
    _forward(_require_workspace(settings), "lineage", args, settings=settings, as_json=as_json)


@transform_group.command("doctor")
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def doctor_cmd(as_json: bool) -> None:
    """Diagnose workspace, adapter, and state health."""
    settings = _settings()
    _forward(
        _require_workspace(settings),
        "doctor",
        [],
        settings=settings,
        as_json=as_json,
        include_adapter=True,
    )


@transform_group.command("translate")
@click.option("--from", "source", default="dbt", show_default=True, help="Source format.")
@click.option("--source-root", type=click.Path(file_okay=False, path_type=Path), default=None)
@click.option("--out", type=click.Path(file_okay=False, path_type=Path), default=None)
@click.option("--check", "check_only", is_flag=True, help="Analyse without writing.")
@click.option("--overwrite", is_flag=True, help="Overwrite existing files.")
@click.option("--verify", is_flag=True, help="Compile-check the generated workspace.")
@click.option("--json", "as_json", is_flag=True, help="Emit the engine's JSON report.")
def translate_cmd(
    source: str,
    source_root: Path | None,
    out: Path | None,
    check_only: bool,
    overwrite: bool,
    verify: bool,
    as_json: bool,
) -> None:
    """Translate a dbt project into a native transform workspace."""
    if source != "dbt":
        raise user_error(
            f"unsupported translation source '{source}'",
            details=["Only --from dbt is supported"],
        )
    if not check_only and out is None:
        raise user_error("translate needs --out or --check", run="phlo transform translate --help")
    if not check_only:
        enforce_surface_mutation_authorization("transform.translate", get_transform_adapter)
    settings = _settings()
    invocation = translate_dbt_project(
        _project_root(),
        settings,
        dbt_project=source_root,
        out=out,
        check_only=check_only,
        overwrite=overwrite,
        verify=verify,
        as_json=as_json,
    )
    show.raw(invocation.stdout.rstrip())
    if invocation.stderr:
        show.raw(invocation.stderr.rstrip(), err=True)
    if not invocation.ok:
        raise SystemExit(invocation.returncode)


@transform_group.command("use")
@click.argument("provider", required=False)
@click.option("--unset", is_flag=True, help="Clear the project choice.")
@json_option
def use_cmd(output_json: bool, provider: str | None, unset: bool) -> None:
    """Select the transformation provider that owns the asset graph."""
    enforce_surface_mutation_authorization("transform.use", get_transform_adapter)
    if unset == bool(provider):
        raise user_error("choose one provider or pass --unset", run="phlo transform use dbt")
    if unset:
        _refuse_when_set_elsewhere(None)
        set_active_transformation_provider(None)
        if output_json:
            echo_json({"provider": None})
        else:
            show.done("What is installed decides again which tool runs the models")
        return

    from phlo.plugins.discovery import discover_plugins, get_global_registry

    discover_plugins(plugin_type="transformation_provider", auto_register=True)
    installed = set(get_global_registry().list("transformation_provider"))
    canonical = normalise_provider(str(provider))
    if canonical not in installed:
        raise user_error(
            f"transformation provider '{provider}' is not installed",
            details=[
                f"Installed providers: {', '.join(sorted(installed)) or 'none'}",
                f"Known names: {', '.join(KNOWN_PROVIDERS)}",
            ],
        )
    _refuse_when_set_elsewhere(canonical)
    path = set_active_transformation_provider(canonical, _project_root())
    if output_json:
        echo_json({"provider": canonical, "written": str(path)})
        return
    show.done(
        f"{canonical} runs the models now",
        [("File", path)],
        next=[("phlo services restart", "have services that run use it for scheduled runs")],
    )


def _refuse_when_set_elsewhere(provider: str | None) -> None:
    """Refuse a choice that ``PHLO_TRANSFORMATION_PROVIDER`` would overrule."""
    configured = load_project_env(_project_root()).get("PHLO_TRANSFORMATION_PROVIDER")
    if not configured or normalise_provider(configured) == provider:
        return
    raise user_error(
        f"PHLO_TRANSFORMATION_PROVIDER is '{configured}', which counts before this choice",
        details=[
            f"Set it to '{provider}'" if provider else "Take it out",
            "It is in phlo.yaml (under env), .phlo/.env, .phlo/.env.local or the shell",
        ],
    )


@transform_group.command("status")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable status.")
def status_cmd(as_json: bool) -> None:
    """Show the active provider, workspace, binary, and compiled counts."""
    from phlo_transform.assets import provider_is_active

    project_root = _project_root()
    settings = _settings(project_root)
    binary = find_binary(project_root, settings)
    workspace = load_workspace(project_root, settings, require=False)
    try:
        adapter = planned_adapter(settings, binary)
    except PhloCapabilitySetupError as refused:
        adapter = f"none: {refused.message}"
    payload = {
        "active_provider": active_transformation_provider(project_root),
        "provider_active": bool(workspace) and provider_is_active(project_root),
        "project_root": str(project_root),
        "workspace": str(workspace.root) if workspace else None,
        "binary": str(binary) if binary else None,
        "binary_version": binary_version(binary, settings) if binary else None,
        "adapter": adapter,
        "asset_key_mode": settings.asset_key,
        "models": len(workspace.models) if workspace else 0,
        "models_that_cannot_be_built": [
            model.name for model in workspace.models if workspace.why_not_built(model.name)
        ]
        if workspace
        else [],
        "tests": len(workspace.tests) if workspace else 0,
    }
    if as_json:
        show.raw(json.dumps(payload, indent=2, sort_keys=True))
        return
    show.facts(
        [
            (
                label.replace("_", " ").capitalize(),
                ", ".join(value) if isinstance(value, list) else "-" if value is None else value,
            )
            for label, value in payload.items()
        ]
    )


def _selection_args(
    select: tuple[str, ...],
    exclude: tuple[str, ...],
    upstream: bool,
    downstream: bool,
    force: bool,
    ref: str | None,
) -> list[str]:
    args: list[str] = []
    for term in select:
        args.extend(["--select", term])
    for term in exclude:
        args.extend(["--exclude", term])
    if upstream:
        args.append("--upstream")
    if downstream:
        args.append("--downstream")
    if force:
        args.append("--force")
    if ref:
        args.extend(["--ref", ref])
    return args


def _rebuild_args(full_refresh: bool, partition_key: str | None) -> list[str]:
    if full_refresh and partition_key:
        raise click.UsageError("--full-refresh and --partition-key cannot be combined")
    if full_refresh:
        return ["--full-refresh"]
    if partition_key:
        return ["--partition-key", partition_key]
    return []


TransformCliPlugin = cli_command_plugin_class(
    "TransformCliPlugin",
    name="transform",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="phlo-transform workspace CLI commands",
    commands=[transform_group],
)
