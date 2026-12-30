"""
phlo CLI Main Entry Point

Provides command-line interface for phlo pipelines.
Entry module for the phlo console script; imported by the phlo-mcp server and
covered extensively by the CLI and integration test suites.
"""

from __future__ import annotations

import functools
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import click

import phlo.cli._interrupts  # noqa: F401  # reason: imported for its side effect
import phlo.cli._warning_filters  # noqa: F401
from phlo.cli.contract import HELP_OPTION_NAMES, disable_color
from phlo.cli.lazy import COMMAND_LINE, LazyPhloGroup
from phlo.cli.output import echo_json, is_interactive, json_envelope, json_option, user_error
from phlo.cli.python_support import NEWEST_SUPPORTED
from phlo.cli.templates.stacks import DEFAULT_STACK, ORCHESTRATORS, STACKS, TRANSFORMS, ProjectStack

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from phlo.cli.templates.models import TemplateMetadata


class _LazyLogger:
    """Defer importing phlo.logging (structlog + pydantic_settings) until first log call."""

    __slots__ = ("_resolved",)

    def __init__(self) -> None:
        self._resolved: Any = None

    def __getattr__(self, name: str) -> Any:
        if self._resolved is None:
            from phlo.logging import get_logger

            self._resolved = get_logger(__name__, service="phlo-cli")
        return getattr(self._resolved, name)


logger = _LazyLogger()


def _require_mutation_authorization_lazy(
    command: str, *, when: Callable[[dict[str, Any]], bool] | None = None
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Defer importing authorization_wrappers (audit + logging) until the command runs."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        wrapped: Callable[..., Any] | None = None

        @functools.wraps(func)
        def runner(*args: Any, **kwargs: Any) -> Any:
            nonlocal wrapped
            if wrapped is None:
                from phlo.cli.authorization_wrappers import require_mutation_authorization

                wrapped = require_mutation_authorization(command, when=when)(func)
            return wrapped(*args, **kwargs)

        return runner

    return decorator


@click.group(cls=LazyPhloGroup, context_settings={"help_option_names": list(HELP_OPTION_NAMES)})
@click.version_option(version=version("phlo"), prog_name="phlo")
@click.option("--no-color", is_flag=True, help="Disable colored terminal output.")
@click.pass_context
def cli(ctx: click.Context, no_color: bool) -> None:
    """
    phlo - Modern Data Lakehouse Framework

    Build and inspect lakehouse pipelines locally with minimal boilerplate.

    Documentation: https://phlohouse.com/docs
    """
    if no_color or os.environ.get("NO_COLOR"):
        disable_color(ctx)
    _refuse_below_the_project(ctx)
    from phlo.logging import setup_logging

    setup_logging()


# These do not read the project they run in.
_ANYWHERE = frozenset({"init", "help", "commands", "support", "mcp"})


def _refuse_below_the_project(ctx: click.Context) -> None:
    """Stop in a folder inside a project: from there, its settings and tables look missing."""
    from phlo.config.env import resolve_project_root
    from phlo.config.project_file import PROJECT_FILE

    words = ctx.meta.get(COMMAND_LINE, [])
    if (
        ctx.invoked_subcommand in _ANYWHERE
        or words[:2] == ["plugin", "create"]
        or any(word in HELP_OPTION_NAMES for word in words)
    ):
        return
    here = resolve_project_root()
    if (here / PROJECT_FILE).exists() or here != Path.cwd().resolve():
        return
    root = next((above for above in here.parents if (above / PROJECT_FILE).is_file()), None)
    if root is not None:
        raise user_error(
            f"This folder is inside the project {root.name}. phlo runs from the folder "
            f"with {PROJECT_FILE}.",
            run=f"cd {shlex.quote(str(root))}",
            reason_code="below_the_project",
        )


@click.command("help")
@click.argument("path", nargs=-1)
@click.pass_context
def help_cmd(ctx: click.Context, path: tuple[str, ...]) -> None:
    """Show help for phlo or one of its commands, like `phlo COMMAND --help`.

    Examples:
        phlo help
        phlo help services start
    """
    context = ctx.find_root()
    command = context.command
    for index, name in enumerate(path):
        found = command.get_command(context, name) if isinstance(command, click.Group) else None
        if found is None:
            parent = " ".join(("phlo", *path[:index]))
            raise click.UsageError(
                f"Unknown command {name} for {parent}.\n\nSee its commands:\n    {parent} --help"
            )
        context = click.Context(found, info_name=name, parent=context)
        command = found
    click.echo(context.get_help())


cli.add_command(help_cmd)

_BUILTIN_COMMANDS = {
    "commands": (
        "phlo.cli.commands.commands:commands_cmd",
        "List installed commands and their output, preview, and confirmation options.",
    ),
    "doctor": (
        "phlo.cli.commands.doctor:doctor_cmd",
        "Diagnose local phlo setup and service health.",
    ),
    "support": (
        "phlo.cli.commands.support:support_group",
        "Inspect the bundled, offline support contract.",
    ),
    "assets": (
        "phlo.cli.commands.assets:assets_group",
        "List the project's assets, say their domain, and turn them off and on.",
    ),
    "approved": (
        "phlo.cli.commands.approved:approved_group",
        "Do what someone approved on a page of Observatory.",
    ),
    "assistant": (
        "phlo.cli.commands.assistant:assistant_group",
        "Choose the language model that helps in Observatory, or turn it off.",
    ),
    "audit": ("phlo.cli.commands.audit:audit_group", "Inspect local phlo audit records."),
    "authz": (
        "phlo.cli.commands.authz:authz_group",
        "Manage RBAC authorization policies and backend synchronization.",
    ),
    "backup": (
        "phlo.cli.commands.backup:backup_group",
        "Back up the whole lakehouse: databases, object storage, secrets and state.",
    ),
    "compliance": (
        "phlo.cli.commands.compliance:compliance_group",
        "Manage compliance features and evidence.",
    ),
    "connect": (
        "phlo.cli.commands.connect:connect_cmd",
        "Connect BI tools, SQL clients and engines to this lakehouse.",
    ),
    "connections": (
        "phlo.cli.commands.connections:connections_group",
        "Warehouses and other databases outside the stack that pipelines read and write.",
    ),
    "change": (
        "phlo.cli.commands.change:change_group",
        "Put a change to a model live, or undo it.",
    ),
    "products": (
        "phlo.cli.commands.products:products_group",
        "Review and publish the data products you offer.",
    ),
    "deploy": (
        "phlo.cli.commands.deploy:deploy_cmd",
        "Put one version of this project live, or go back to the one before it.",
    ),
    "exports": (
        "phlo.cli.commands.exports:exports_group",
        "Deliver export sets to named destinations: client buckets, SFTP servers, warehouses.",
    ),
    "host": (
        "phlo.cli.commands.host:host_group",
        "Run this project on a machine that sleeps between its loads.",
    ),
    "helper": (
        "phlo.cli.commands.helper:helper_group",
        "The process that does on this machine what Observatory asks for.",
    ),
    "governance": (
        "phlo.cli.commands.governance:governance_group",
        "Check and export governance readiness from phlo declarations.",
    ),
    "metrics": (
        "phlo.cli.commands.metrics:metrics_group",
        "How recent runs went: counts, durations, and data written.",
    ),
    "migrate": ("phlo.cli.commands.migrate:migrate_group", "Data migration commands."),
    "operations": (
        "phlo.cli.commands.operations:operations_group",
        "Guarded plan-first operations (table maintenance).",
    ),
    "packages": (
        "phlo.cli.commands.packages:packages_group",
        "Find, install and update the packages of this project.",
    ),
    "plugin": (
        "phlo.cli.commands.plugin:plugin_group",
        "Write a plugin for phlo, and check it.",
    ),
    "query": (
        "phlo.cli.commands.query:query_cmd",
        "Run one read-only SQL query on the lakehouse and print the rows.",
    ),
    "restore": (
        "phlo.cli.commands.backup:restore_cmd",
        "Restore a backup into this project's stack, replacing its current data.",
    ),
    "retention": (
        "phlo.cli.commands.retention:retention_group",
        "Enforce opt-in data retention: delete rows older than a configured window.",
    ),
    "semantic": (
        "phlo.cli.commands.semantic:semantic_group",
        "Metrics and dimensions defined once in domains/*/metrics/*.yml, served everywhere.",
    ),
    "secrets": (
        "phlo.cli.commands.secrets:secrets_group",
        "Read and change the project's secrets, wherever the project keeps them.",
    ),
    "contracts": (
        "phlo.cli.commands.schema_registry_cli:contracts",
        "Schema registry and data contract management.",
    ),
    "storage": (
        "phlo.cli.commands.storage:storage_group",
        "See what takes up space, and choose where tables are kept.",
    ),
    "settings": (
        "phlo.cli.commands.settings:settings_group",
        "See what you can choose in phlo.yaml, and change it.",
    ),
    "agents": (
        "phlo.cli.commands.agents:agents_group",
        "See and change what agents may do without asking.",
    ),
    "tables": (
        "phlo.cli.commands.tables:tables_group",
        "List and inspect the project's tables.",
    ),
    "services": (
        "phlo.cli.commands.services:_register_commands",
        "Add tools, and start, stop and look at the project's services.",
    ),
    "share": (
        "phlo.cli.commands.share:share_group",
        "Open Observatory to people in your private network, each under their own name.",
    ),
    "logs": (
        "phlo.cli.commands.services.logs:logs_cmd",
        "Show the logs of the project's services.",
    ),
    "why": (
        "phlo.cli.commands.why:why_cmd",
        "Say why an asset or a run failed, from what its runs recorded.",
    ),
    "try": (
        "phlo.cli.commands.try_model:try_group",
        "Try a changed model on a private copy of the lakehouse and see what differs.",
    ),
    "upgrade": (
        "phlo.cli.commands.upgrade:upgrade_group",
        "Upgrade this lakehouse to a newer phlo release, with backup and rollback.",
    ),
    "wap": (
        "phlo.cli.commands.wap:wap_group",
        "Look at write-audit-publish runs whose data did not go live.",
    ),
    "pipeline": ("phlo.cli.commands.pipeline:pipeline_group", "Manage pipelines."),
    "config": ("phlo.cli.config:config", "Manage infrastructure configuration."),
    "env": ("phlo.cli.env:env", "Manage environment configuration."),
}
cli.lazy_commands.update(_BUILTIN_COMMANDS)
cli.hidden_commands = frozenset({"approved"})


def _load_cli_plugin_commands() -> None:
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    logger.debug("cli_plugin_discovery_started")
    discover_plugins(plugin_type="cli_command", auto_register=True, failure_level="debug")
    _add_plugin_commands(get_global_registry().list("cli_command"))


def _load_cli_plugin_commands_for(command: str) -> None:
    """Load only the extensions whose bundled help names ``command``.

    Importing every CLI extension costs seconds; a command an extension is
    known to provide needs only that one. Unknown commands fall back to the
    full scan.
    """
    from phlo.cli._plugin_help import plugins_providing
    from phlo.plugins.discovery._plugin_loading import load_named_plugins

    names = plugins_providing(command)
    if names:
        _add_plugin_commands(
            plugin.metadata.name
            for plugin in load_named_plugins("cli_command", names, failure_level="debug")
        )


def _add_plugin_commands(plugin_names: Iterable[str]) -> None:
    from phlo.plugins.base.cli import CliCommandPlugin
    from phlo.plugins.discovery.registry import get_global_registry

    registry = get_global_registry()
    plugins: list[CliCommandPlugin] = []
    for name in plugin_names:
        plugin = registry.get("cli_command", name)
        if plugin is None:
            logger.warning("cli_plugin_missing_in_registry", plugin_name=name)
            continue
        plugins.append(cast(CliCommandPlugin, plugin))
    if any(getattr(plugin, "orchestrator", None) for plugin in plugins):
        from phlo.orchestrators.selection import active_orchestrator_name

        active = active_orchestrator_name()
        # Commands bound to an orchestrator the project does not run on would
        # talk to services it does not have, so only the active one's are added;
        # they come first, so a shared name (materialize) is the active one's.
        plugins = [
            plugin for plugin in plugins if getattr(plugin, "orchestrator", None) in (None, active)
        ]
        plugins.sort(key=lambda plugin: 0 if getattr(plugin, "orchestrator", None) else 1)
    added_count = 0
    for plugin in plugins:
        name = plugin.metadata.name
        for command in plugin.get_cli_commands():
            if (
                command.name is None
                or command.name in cli.commands
                or command.name in cli.lazy_commands
            ):
                logger.debug("cli_command_skipped", plugin_name=name, command_name=command.name)
                continue
            cli.add_command(command)
            added_count += 1
            logger.debug("cli_command_added", plugin_name=name, command_name=command.name)
    logger.debug("cli_plugin_discovery_completed", command_count=added_count)


def _plugin_help() -> dict[str, str]:
    from phlo.cli._plugin_help import get_plugin_help

    return get_plugin_help()


cli.load_plugins = _load_cli_plugin_commands
cli.load_plugins_for = _load_cli_plugin_commands_for
cli.plugin_help = _plugin_help


def _missing_test_file(test_file: str, output_json: bool) -> NoReturn:
    logger.warning("test_file_not_found", test_file=test_file)
    available = sorted(f.name for f in Path("tests").glob("test_*.py"))
    if output_json:
        raise user_error(
            f"Test file not found: {test_file}",
            details=[f"Available: {', '.join(available)}"],
            reason_code="test_file_not_found",
        )
    click.echo(f"Error: Test file not found: {test_file}", err=True)
    click.echo("\nAvailable test files:", err=True)
    for name in available:
        click.echo(f"  - {name}", err=True)
    sys.exit(1)


def _run_tests_json(command: list[str], *, allow_empty: bool) -> None:
    """Run pytest, report the outcome as a result, and exit with its status."""
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    ok = completed.returncode == 0 or (completed.returncode == 5 and allow_empty)
    echo_json(
        {
            "command": command,
            "exit_code": completed.returncode,
            "passed": ok,
            "output": completed.stdout,
            "stderr": completed.stderr,
        }
    )
    if not ok:
        detail = (completed.stderr.strip().splitlines() or [""])[-1]
        click.echo(
            detail or f"Tests failed (pytest exit code {completed.returncode})",
            err=True,
        )
    sys.exit(0 if ok else completed.returncode)


@cli.command()
@click.argument("asset_name", required=False)
@click.option("--local", is_flag=True, help="Run tests locally without Docker")
@click.option("--coverage", is_flag=True, help="Report which lines of domains/ the tests ran")
@click.option("-v", "--verbose", is_flag=True, help="Verbose output")
@click.option("-m", "--marker", help="Run tests with specific pytest marker")
@json_option
def test(
    asset_name: str | None,
    local: bool,
    coverage: bool,
    verbose: bool,
    marker: str | None,
    output_json: bool,
):
    """
    Run tests for phlo pipelines.

    Examples:
        phlo test                          # Run all tests
        phlo test weather_observations     # Run tests for specific asset
        phlo test --local                  # Run without Docker
        phlo test --coverage               # Generate coverage report
        phlo test -m integration           # Run integration tests only
    """
    say = (lambda *args, **kwargs: None) if output_json else click.echo
    say("Running phlo tests...\n")

    # Build pytest command
    pytest_args = ["pytest"]

    if asset_name:
        # Run tests for specific asset
        test_file = f"tests/test_{asset_name}.py"
        if Path(test_file).exists():
            pytest_args = ["pytest", test_file]
        else:
            _missing_test_file(test_file, output_json)

    if marker and local:
        pytest_args.extend(["-m", f"({marker}) and not integration"])
    elif marker:
        pytest_args.extend(["-m", marker])
    elif local:
        pytest_args.extend(["-m", "not integration"])

    if local:
        os.environ["PHLO_TEST_LOCAL"] = "1"
        say("Local test mode enabled (PHLO_TEST_LOCAL=1)\n")

    if verbose:
        pytest_args.append("-v")

    if coverage:
        pytest_args.extend(["--cov=domains", "--cov-report=html", "--cov-report=term"])

    command = pytest_args
    if shutil.which("uv") and Path("pyproject.toml").exists():
        # New projects do not declare pytest-cov, so uv adds it for this run only.
        extra = ["--with", "pytest-cov"] if coverage else []
        command = ["uv", "run", *extra, *pytest_args]

    # Run pytest
    try:
        if output_json:
            _run_tests_json(command, allow_empty=asset_name is None)
        result = subprocess.run(command, check=False)
        if result.returncode == 5 and asset_name is None:
            click.echo("\nNo tests were collected. Add tests under tests/ to enable this gate.")
            sys.exit(0)
        sys.exit(result.returncode)
    except FileNotFoundError:
        logger.error("pytest_binary_not_found")
        click.echo("Error: pytest not found. Install with: uv add --dev pytest", err=True)
        sys.exit(1)


def _display_created_structure(project_dir: Path, selected_template, notes: list[str]) -> None:
    click.echo("Created structure:")
    click.echo(f"  {project_dir}/")
    click.echo("  ├── phlo.yaml            # Project configuration")
    click.echo("  ├── pyproject.toml       # Project dependencies")
    click.echo("  ├── .env.example         # Local secrets template")
    click.echo("  ├── .gitignore")
    click.echo("  ├── README.md")
    click.echo("  ├── domains/             # One folder for each topic")
    click.echo("  └── tests/               # Pipeline tests")
    common_paths = {
        "phlo.yaml",
        "pyproject.toml",
        ".env.example",
        ".gitignore",
        "README.md",
        "domains/__init__.py",
        "tests/__init__.py",
    }
    extra_paths = tuple(
        path for path in selected_template.metadata.generated_paths if path not in common_paths
    )
    if extra_paths:
        click.echo("  Template additions:")
        for path in extra_paths:
            click.echo(f"    - {path}")
    for note in notes:
        click.echo(f"  {note}")


def _render_next_steps(selected_template, orchestrator: str, stack: str) -> list[str]:
    """Return the commands that take a new project from files to a running stack.

    The generated pyproject depends on the stack's extras, so ``uv sync`` installs
    its plugins and every later command runs in the project environment.
    """
    from phlo.cli.templates.stacks import runs_here

    template_steps = [
        step
        for step in selected_template.metadata.next_steps
        if orchestrator == "dagster" or "dagster-code" not in step
    ]
    if runs_here(orchestrator, stack):
        own = [step for step in template_steps if not step.startswith("phlo services")]
        return ["uv sync", *(f"uv run {step}" for step in ["phlo doctor", *own])]
    service_start_steps = [
        step for step in template_steps if step.startswith("phlo services start")
    ] or ["phlo services start"]
    steps = ["uv sync", "phlo services init", *service_start_steps, "phlo doctor"]
    steps.extend(
        step
        for step in template_steps
        if step != "phlo services init" and not step.startswith("phlo services start")
    )
    return [step if step.startswith("uv ") else f"uv run {step}" for step in dict.fromkeys(steps)]


def _has_existing_content(project_dir: Path) -> bool:
    """Return whether the folder holds anything besides phlo's own startup logs.

    Every phlo command writes ``.phlo/logs`` before it runs, so a freshly
    created folder already contains it by the time ``phlo init`` checks.
    """
    for entry in project_dir.iterdir():
        if entry.name == ".DS_Store":
            continue
        only_logs = (
            entry.name == ".phlo"
            and entry.is_dir()
            and all(
                path.relative_to(entry).parts[0] == "logs" or path.name == ".DS_Store"
                for path in entry.rglob("*")
            )
        )
        if not only_logs:
            return True
    return False


@cli.command("init")
@click.argument("project_name", required=False)
@click.option(
    "--template",
    default="minimal",
    show_default=True,
    help="Project template to use",
)
@click.option(
    "--stack",
    type=click.Choice(list(STACKS)),
    default=None,
    show_default=DEFAULT_STACK,
    help=" ".join(
        ["Data stack.", *(f"{stack.name}: {stack.description}." for stack in STACKS.values())]
    ),
)
@click.option(
    "--transform",
    type=click.Choice(TRANSFORMS),
    default=None,
    show_default="phlo-transform on puddle and pond, dbt on lake and in dbt templates",
    help=(
        "SQL transformation engine: dbt, or phlo-transform (a phlo.toml workspace "
        "run by the phlo-transform engine)."
    ),
)
@click.option(
    "--orchestrator",
    type=click.Choice(ORCHESTRATORS),
    default=None,
    show_default="dbos on puddle and pond, dagster on lake",
    help=(
        "Orchestrator that runs the project's assets and schedules: dagster, airflow "
        "(Apache Airflow 3), or dbos (a library: no server, and no Docker on puddle)."
    ),
)
@click.option(
    "--object-store",
    "object_store",
    metavar="URL",
    default=None,
    help=(
        "With --stack lake, keep tables in your own bucket instead of the bundled MinIO, for example "
        "s3://acme-lake/phlo, gs://acme-lake/phlo or "
        "abfss://lake@acme.dfs.core.windows.net/phlo. The bucket must exist."
    ),
)
@click.option(
    "--region",
    default=None,
    help="Region of the --object-store bucket (S3), for example eu-west-2.",
)
@click.option(
    "--wap/--no-wap",
    "wap",
    default=None,
    show_default="off; a terminal asks when the catalogue has branches",
    help=(
        "Write-audit-publish: runs write to a private copy, which goes live when their "
        "checks pass. Needs a catalogue with branches, such as Nessie on a lake."
    ),
)
@click.option("--force", is_flag=True, help="Initialize in non-empty directory")
@click.option("--list-templates", is_flag=True, help="List available project templates and exit.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@_require_mutation_authorization_lazy("init", when=lambda params: not params.get("list_templates"))
def init(
    project_name: str | None,
    template: str,
    stack: str | None,
    transform: str | None,
    orchestrator: str | None,
    object_store: str | None,
    region: str | None,
    wap: bool | None,
    force: bool,
    list_templates: bool,
    output_json: bool,
):
    """
    Initialize a new phlo project.

    Creates a minimal project structure for using phlo as an installable package.
    Users only need to maintain pipeline files, not the entire framework.

    Examples:
        phlo init my-data-project          # A puddle: tables on this disk, no Docker
        phlo init . --force                # Initialize in current directory
        phlo init weather-pipeline --template csv-batch
        phlo init shop --stack pond        # One shared machine, few services
        phlo init shop --stack lake        # Many people and tools at once
        phlo init shop --transform dbt     # SQL models in dbt
        phlo init shop --stack lake --orchestrator airflow  # Run assets on Apache Airflow
        phlo init shop --stack lake --wap  # Check new data before anyone sees it
        phlo init shop --stack lake --object-store s3://acme-lake/phlo --region eu-west-2
        phlo init shop --stack lake --object-store gs://acme-lake/phlo  # Google Cloud Storage
        phlo init shop --stack lake --object-store abfss://lake@acme.dfs.core.windows.net/phlo
    """
    if list_templates:
        from phlo.cli.templates.registry import list_templates as get_project_templates

        items = [
            {
                "name": item.metadata.name,
                "description": item.metadata.description,
                "required_packages": list(item.metadata.required_packages),
                "generated_paths": list(item.metadata.generated_paths),
                "next_steps": list(item.metadata.next_steps),
            }
            for item in get_project_templates()
        ]
        if output_json:
            click.echo(json_envelope(data={"items": items}))
            return
        for item in get_project_templates():
            packages = ", ".join(item.metadata.required_packages)
            click.echo(f"{item.metadata.name:<20} {item.metadata.description:<36} {packages}")
        return

    if not output_json:
        click.echo("New phlo project\n")

    # Determine project directory and metadata-safe project name
    if project_name is None or project_name == ".":
        project_dir = Path.cwd()
        project_metadata_name = project_dir.name
        if not output_json:
            click.echo(f"Initializing in current directory: {project_dir}")
    else:
        requested_path = Path(project_name).expanduser()
        project_dir = (
            requested_path if requested_path.is_absolute() else (Path.cwd() / requested_path)
        )
        project_metadata_name = project_dir.name
        if not output_json:
            click.echo(f"Creating new project: {project_dir}")

    own = _template_choices(template)
    stack = stack or own.stack or DEFAULT_STACK
    orchestrator = orchestrator or STACKS[stack].orchestrator
    transform = transform or own.transform or STACKS[stack].transform
    _check_object_store_options(stack, object_store, region)
    can_wap = wap is not False and _has_branches(STACKS[stack], needed=bool(wap))

    # Check if directory exists and is not empty
    if project_dir.exists() and _has_existing_content(project_dir) and not force:
        raise user_error(
            f"Directory {project_dir} is not empty",
            details=["Use --force to initialize anyway."],
            reason_code="directory_not_empty",
        )
    if wap is None and can_wap and is_interactive():
        wap = _ask_for_wap()
    # Made somewhere else first: a template that fails leaves nothing behind, and what
    # someone wrote in the folder can be compared with what phlo would write.
    notes: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="phlo-init-") as folder:
            made = Path(folder) / "project"
            selected_template = _create_project_structure(
                made,
                project_metadata_name,
                template,
                stack,
                transform,
                object_store,
                region,
                orchestrator=orchestrator,
                wap=bool(wap),
            )
            from phlo.cli.templates.existing import put_project

            notes = put_project(made, project_dir)
        next_steps = _with_object_store_steps(
            _render_next_steps(selected_template, orchestrator, stack), object_store
        )

        if output_json:
            click.echo(
                json_envelope(
                    data={
                        "project_dir": str(project_dir),
                        "project_name": project_metadata_name,
                        "template": selected_template.metadata.name,
                        "stack": stack,
                        "object_store": object_store,
                        "transform": transform,
                        "orchestrator": orchestrator,
                        "wap": bool(wap),
                        "generated_paths": list(selected_template.metadata.generated_paths),
                        "notes": notes,
                        "next_steps": (
                            [f"cd {project_dir}", *next_steps]
                            if project_dir != Path.cwd()
                            else next_steps
                        ),
                    }
                )
            )
            return

        click.echo(f"\nSuccessfully initialized phlo project: {project_dir}\n")
        click.echo(f"Stack: {stack}. {STACKS[stack].description}\n")
        _display_created_structure(project_dir, selected_template, notes)

        click.echo("\nNext steps:")
        step_number = 1
        if project_dir != Path.cwd():
            click.echo(f"  {step_number}. cd {project_dir}")
            step_number += 1
        for next_step in next_steps:
            click.echo(f"  {step_number}. {next_step}")
            step_number += 1

        click.echo(
            f"{_wap_note(wap) if can_wap else ''}\nDocumentation: https://phlohouse.com/docs"
        )

    except click.ClickException:
        raise
    except Exception as e:
        logger.exception(
            "project_initialization_failed",
            project_dir=str(project_dir),
            error=str(e),
        )
        raise click.ClickException("could not initialize project") from e


def _template_choices(name: str) -> TemplateMetadata:
    """What the template needs where nobody chose; an unknown one is refused later."""
    from phlo.cli.templates.models import TemplateMetadata
    from phlo.cli.templates.registry import get_template

    try:
        return get_template(name).metadata
    except KeyError:
        return TemplateMetadata(name=name, description="")


def _check_object_store_options(stack: str, object_store: str | None, region: str | None) -> None:
    """Refuse ``--region`` alone, and ``--object-store`` on a stack without one."""
    if region and not object_store:
        raise click.UsageError("--region needs --object-store")
    if object_store and stack != "lake":
        raise click.UsageError(
            f"--object-store needs --stack lake. The {stack} stack keeps tables in DuckLake; "
            "docs/guides/run-a-puddle-or-pond.md says how to put its data in a bucket"
        )


def _has_branches(stack: ProjectStack, *, needed: bool) -> bool:
    """Whether the catalogue a new project gets keeps branches; an error if ``needed``."""
    from phlo.wap_offer import stack_branches

    found = stack_branches(stack)
    if needed and not found:
        raise click.UsageError(
            "--wap needs a catalogue with branches, such as Nessie: add --stack lake. "
            f"The {stack.name} stack uses {stack.capabilities['catalog']}, which has none"
        )
    return found


def _wap_note(wap: bool | None) -> str:
    """What init's last lines say about write-audit-publish."""
    from phlo.wap_offer import WAP_OFFER

    if wap:
        return (
            "\nWrite-audit-publish is on: new data goes live when its checks pass.\n"
            "Start runs with `phlo run`, a schedule or Observatory.\n"
        )
    return f"\n{WAP_OFFER}\n"


def _ask_for_wap() -> bool:
    """Offer write-audit-publish, with what it costs. Enter leaves it off."""
    click.echo(
        "\nWrite-audit-publish keeps new data in a private copy until its checks pass.\n"
        "Data then appears up to a minute later, and someone has to look at a failed check.\n"
        "You can change this later."
    )
    return click.confirm("Turn it on?", default=False)


def _with_object_store_steps(next_steps: list[str], object_store: str | None) -> list[str]:
    """Put the bucket's credentials in right after ``uv sync``, before anything talks to it."""
    if not object_store:
        return next_steps
    from phlo.cli.templates.stacks import object_store_for

    secret_steps = [
        command.replace("phlo secrets", "uv run phlo secrets", 1)
        for command in object_store_for(object_store).secret_steps()
    ]
    return [next_steps[0], *secret_steps, *next_steps[1:]]


def _create_project_structure(
    project_dir: Path,
    project_name: str,
    template: str,
    stack: str,
    transform: str,
    object_store: str | None = None,
    region: str | None = None,
    *,
    orchestrator: str,
    wap: bool = False,
):
    """Resolve the named project template, validate its packages, apply stack and transform."""
    from phlo.cli.templates.stacks import (
        apply_object_store,
        apply_orchestrator,
        apply_stack,
        apply_transform,
        apply_write_audit_publish,
        object_store_for,
    )

    if object_store:
        try:
            object_store_for(object_store)
        except ValueError as exc:
            raise click.BadParameter(str(exc), param_hint="--object-store") from exc

    from phlo.cli.templates.models import TemplateRenderContext
    from phlo.cli.templates.registry import get_template, missing_required_packages
    from phlo.cli.templates.registry import list_templates as get_project_templates

    try:
        selected_template = get_template(template)
    except KeyError as exc:
        available = ", ".join(item.metadata.name for item in get_project_templates())
        raise click.ClickException(
            f"Unknown template '{template}'. Available templates: {available}"
        ) from exc
    missing = missing_required_packages(selected_template)
    if missing:
        with_packages = " ".join(f"--with {package}" for package in missing)
        raise click.ClickException(
            f"Template '{template}' requires missing package(s): {', '.join(missing)}. "
            f"Run it with: uvx --python {'.'.join(map(str, NEWEST_SUPPORTED))} --from 'phlo[puddle]' "
            f"{with_packages} phlo init --template {template}"
        )
    selected_template.render(
        TemplateRenderContext(project_dir=project_dir, project_name=project_name)
    )
    try:
        apply_stack(project_dir, STACKS[stack], orchestrator)
    except ValueError as exc:
        raise click.ClickException(
            f"Template '{template}' cannot use stack '{stack}': {exc}"
        ) from exc
    try:
        apply_transform(project_dir, transform)
    except ValueError as exc:
        raise click.ClickException(
            f"Template '{template}' cannot use transform '{transform}': {exc}"
        ) from exc
    try:
        apply_orchestrator(project_dir, orchestrator, stack)
    except ValueError as exc:
        raise click.ClickException(
            f"Template '{template}' cannot use orchestrator '{orchestrator}': {exc}"
        ) from exc
    if object_store:
        try:
            apply_object_store(project_dir, object_store, region)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    if wap:
        try:
            apply_write_audit_publish(project_dir)
        except ValueError as exc:
            raise click.ClickException(f"Template '{template}' cannot use --wap: {exc}") from exc
    return selected_template


def _is_settings_store_unavailable(exc: BaseException) -> bool:
    # Matched by name: importing the settings module costs every command ~0.4 s.
    # Only the exact class: a subclass such as StorageCorruptionError (malformed
    # stored settings) is not fixed by starting the stack.
    cls = type(exc)
    return (
        cls.__name__ == "StorageUnavailableError"
        and cls.__module__ == "phlo.plugins.observatory_settings"
    )


def _no_settings_store() -> str:
    from phlo.cli.output import no_service_here_error
    from phlo.config.project import runs_without_containers

    if runs_without_containers(Path.cwd()):
        return no_service_here_error("phlo's settings in Postgres").message
    return (
        "Can't read phlo's settings: the PostgreSQL that holds them does not answer.\n\n"
        "Start the project's services, then run the command again:\n    phlo services start"
    )


def main():
    """Main entry point for CLI."""
    from phlo.cli.launcher_link import stop_with_launcher
    from phlo.config.env import use_project_env_in_commands
    from phlo.config.project import ProjectConfigError
    from phlo.config.project_file import ProjectFileError
    from phlo.config.project_secrets import ProjectSecretsError
    from phlo.config.source_cache import fall_back_on
    from phlo.exceptions import PhloError

    use_project_env_in_commands()
    # Forwarded into the stack by another phlo command: stop when it does.
    stop_with_launcher()
    try:
        cli()
    except BrokenPipeError:
        # Whoever read the output stopped, as `| head` does. Python would complain once
        # more about the text that is left when it exits.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)
    except (ProjectConfigError, ProjectFileError, ProjectSecretsError) as exc:
        # Raised below a command (for example while Compose is prepared) when
        # phlo.yaml or the project's secrets cannot be read; say why instead of
        # a traceback.
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except PhloError as exc:
        # A phlo error already says what is wrong and what to do (for example
        # WAP enabled on a catalogue without branches): show that, not a traceback.
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except Exception as exc:
        if not _is_settings_store_unavailable(exc):
            raise
        # Settings live in the project's PostgreSQL; a command that needs them
        # while it does not run stops here (fail closed) and says why.
        click.echo(f"Error: {_no_settings_store()}", err=True)
        sys.exit(1)
    finally:
        fall_back_on(None)


if __name__ == "__main__":
    main()
