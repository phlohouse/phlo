"""CLI plugin for dbt-related commands.

This module provides the dbt CLI command group for the phlo CLI, enabling
dbt operations like compile, run, and test to be executed either locally or
within the orchestrator container. It also handles lineage import after successful runs.

Example:
    >>> # Via CLI:
    >>> # phlo dbt compile
    >>> # phlo dbt run --target prod --select mrt_orders
    >>> # phlo dbt test --select tag:orders
    >>>
    >>> # Programmatically:
    >>> from phlo_dbt.cli_plugin import DbtCliPlugin
    >>> plugin = DbtCliPlugin()
    >>> commands = plugin.get_cli_commands()

Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Composes dbt commands from phlo.cli infrastructure/output helpers and phlo.plugins.base.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.commands.services.utils import ensure_phlo_dir
from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, user_error
from phlo.cli.starts_runs import starts_runs
from phlo.logging import get_logger
from phlo.plugins.base import cli_command_plugin_class
from phlo.plugins.compose.secret_env import with_secret_env

from phlo_dbt.authorization import get_dbt_adapter
from phlo_dbt.cli_adopt import adopt_cmd, portability_cmd
from phlo_dbt.exec_env import exec_command
from phlo_dbt.hooks import declares_packages
from phlo_dbt.runtime_config import DEFAULT_DBT_TARGET, ensure_dbt_profile

DBT_PROJECT_HELP = (
    "Create or copy a dbt project under domains/, for example "
    "dbt or domains/<name>/transform/dbt, or set DBT_PROJECT_DIR."
)


def _container_path(path: Path, *, project_root: Path) -> str:
    """Translate a project-local host path into the orchestrator container mount path.

    Converts a local filesystem path to the corresponding path inside the
    Docker container where the project is mounted (typically under /app).

    Example:
        >>> from pathlib import Path
        >>> local = Path("dbt")
        >>> container = _container_path(local, project_root=Path("."))
        >>> print(container)
        /app/dbt
    """
    relative = path.resolve().relative_to(project_root.resolve())
    return str(Path("/app") / relative)


def _should_run_in_container(local: bool) -> bool:
    """Choose the default execution environment for dbt commands.

    Determines whether dbt commands should run in the orchestrator container
    or on the local host. Container execution is preferred when a phlo
    project directory exists and the orchestrator runs assets in a container.

    Example:
        >>> # In a project with .phlo directory
        >>> should_container = _should_run_in_container(local=False)
        >>> print(should_container)
        True
        >>>
        >>> # Force local execution
        >>> should_local = _should_run_in_container(local=True)
        >>> print(should_local)
        False
    """
    if local:
        return False
    try:
        ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return False
    return _exec_service_name() is not None


def _exec_service_name() -> str | None:
    """The service the active orchestrator runs assets in, or None when it runs them here."""
    from phlo.orchestrators import get_active_orchestrator

    return get_active_orchestrator().exec_service_name()


def _import_manifest_lineage(manifest_path: Path) -> dict[str, int]:
    """Import dbt lineage lazily to avoid plugin discovery-time import cycles."""
    from phlo.orchestrators.pipelines import import_project_pipelines

    from phlo_dbt.lineage_import import import_manifest_lineage

    # The project's loads declare which source tables they write.
    import_project_pipelines()
    return import_manifest_lineage(manifest_path)


def _activated_dbt_projects() -> list[Path]:
    """Return every activated dbt project that exists on disk.

    Raises a user error when none of the activated projects exist, keeping
    the original single-project error semantics.
    """
    from phlo_dbt.settings import get_settings

    settings = get_settings()
    existing = [
        project for project in settings.dbt_project_paths if (project / "dbt_project.yml").exists()
    ]
    if not existing:
        raise user_error(
            "no dbt project found",
            missing=settings.dbt_project_paths[0] / "dbt_project.yml",
            details=[DBT_PROJECT_HELP],
            run="phlo pipeline create --help",
        )
    return existing


def _run_dbt_in_container(
    *,
    subcommand: str,
    target: str,
    select_expr: str | None = None,
) -> None:
    """Run dbt inside the active orchestrator service container.

    Runs once per activated dbt project and exits with the worst return code.
    """
    from phlo.application.live_policies import follow_labels_before_build

    from phlo_dbt.settings import get_settings
    from phlo_dbt.transformer import read_models

    logger = get_logger(f"phlo.dbt.{subcommand}")
    settings = get_settings()
    project_root = Path.cwd()
    projects = _activated_dbt_projects()
    exec_service_name = _exec_service_name()
    if exec_service_name is None:
        raise click.ClickException("The active orchestrator runs assets without a container.")

    phlo_dir = ensure_phlo_dir()
    compose_cmd = compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name())
    worst_returncode = 0
    for project_dir in projects:
        profiles_dir = settings.dbt_profiles_path_for(project_dir)
        container_project = _container_path(project_dir, project_root=project_root)
        dbt_cmd = ["dbt", subcommand]
        dbt_cmd.extend(["--project-dir", container_project])
        dbt_cmd.extend(["--profiles-dir", _container_path(profiles_dir, project_root=project_root)])
        dbt_cmd.extend(["--target", target])
        if select_expr is not None:
            dbt_cmd.extend(["--select", select_expr])
        # Credentials live in the service's secret_env file, not its environment,
        # and the profile refers to some of them by variables the exec_env
        # wrapper sets inside the container.
        in_container = [
            *compose_cmd,
            "exec",
            "-T",
            # As the host user, so dbt's target/ in the project stays writable (#1542).
            *host_identity_exec_args(exec_service_name),
            exec_service_name,
        ]
        if subcommand == "compile" and declares_packages(project_dir):
            deps = ["dbt", "deps", *dbt_cmd[2:6]]
            _install_packages([*in_container, *with_secret_env(deps)])
        if subcommand == "run":
            follow_labels_before_build(read_models=partial(read_models, project_dir, profiles_dir))
        cmd = [
            *in_container,
            *with_secret_env(exec_command(dbt_cmd, project_dir=container_project, target=target)),
        ]

        show.note(f"dbt {subcommand} in {exec_service_name}, of {project_dir}")
        logger.debug(
            "dbt_command_container_started",
            subcommand=subcommand,
            project_dir=str(project_dir),
            service_name=exec_service_name,
            target=target,
            select=select_expr,
        )
        try:
            result = subprocess.run(cmd, check=False)
        except FileNotFoundError:
            raise user_error("docker is not installed, and dbt runs in a container") from None
        if result.returncode == 0:
            _import_lineage_after_run(subcommand=subcommand, project_dir=project_dir, logger=logger)
        worst_returncode = max(worst_returncode, result.returncode)
    sys.exit(worst_returncode)


def _install_packages(command: list[str], cwd: str | None = None) -> None:
    """Install the packages that a dbt project declares; dbt reads no model without them.

    A failure is only reported: packages that are there already may do, and dbt
    says so if they do not.
    """
    show.note("Installing the project's dbt packages")
    with suppress(FileNotFoundError):  # Without dbt or docker, the command itself says so.
        if subprocess.run(command, cwd=cwd, check=False).returncode != 0:
            show.warning("The dbt packages could not be installed")


def _import_lineage_after_run(
    *,
    subcommand: str,
    project_dir: Path,
    logger: Any,
) -> None:
    """Import manifest lineage after a successful dbt CLI run."""
    if subcommand != "run":
        return

    manifest_path = project_dir / "target" / "manifest.json"
    try:
        summary = _import_manifest_lineage(manifest_path)
    except Exception:
        logger.warning(
            "dbt_cli_lineage_import_failed",
            manifest_path=str(manifest_path),
            exc_info=True,
        )
        return

    logger.info(
        "dbt_cli_lineage_import_succeeded",
        manifest_path=str(manifest_path),
        asset_edge_count=summary["asset_edges"],
        column_mapping_count=summary["column_mappings"],
    )


def _run_dbt_local(subcommand: str, target: str, select_expr: str | None = None) -> None:
    """Run a dbt subcommand against every activated local project.

    Exits with the worst return code across projects; single-project
    activation keeps the original behavior.
    """
    from phlo.application.discovery import discover_resources
    from phlo.application.live_policies import follow_labels_before_build

    from phlo_dbt.model_answers import answers_environment, dbt_command
    from phlo_dbt.settings import get_settings
    from phlo_dbt.transformer import read_models, resolve_dbt_executable

    # The profile is written for the project's query engine, which has to be known.
    # Not the assets: a model that does not compile must not stop dbt from saying so.
    discover_resources()
    logger = get_logger(f"phlo.dbt.{subcommand}")
    settings = get_settings()
    projects = _activated_dbt_projects()

    worst_returncode = 0
    for project_dir in projects:
        profiles_dir = settings.dbt_profiles_path_for(project_dir)
        ensure_dbt_profile(profiles_dir, target=target, project_dir=project_dir)

        if subcommand == "compile" and declares_packages(project_dir):
            _install_packages(
                [resolve_dbt_executable(), "deps", "--profiles-dir", str(profiles_dir)],
                cwd=str(project_dir),
            )
        if subcommand == "run":
            follow_labels_before_build(read_models=partial(read_models, project_dir, profiles_dir))
        cmd = [
            *dbt_command(resolve_dbt_executable(), project_dir),
            subcommand,
            "--profiles-dir",
            str(profiles_dir),
            "--target",
            target,
        ]
        if select_expr is not None:
            cmd.extend(["--select", select_expr])

        show.note(f"dbt {subcommand} of {project_dir}")
        logger.debug(
            "dbt_command_started",
            subcommand=subcommand,
            project_dir=str(project_dir),
            target=target,
            select=select_expr,
        )
        try:
            result = subprocess.run(
                cmd, cwd=str(project_dir), check=False, env={**os.environ, **answers_environment()}
            )
        except FileNotFoundError:
            raise user_error("dbt is not installed", run="uv add phlo-dbt") from None
        if result.returncode == 0:
            _import_lineage_after_run(subcommand=subcommand, project_dir=project_dir, logger=logger)
        worst_returncode = max(worst_returncode, result.returncode)
    sys.exit(worst_returncode)


def _run_dbt(
    subcommand: str,
    target: str,
    select_expr: str | None = None,
    *,
    local: bool,
    output_json: bool = False,
) -> None:
    """Run a dbt subcommand locally or inside the orchestrator container.

    With ``output_json`` the outcome is the result: dbt's own output is reported as
    warnings, and the exit status is dbt's.
    """
    try:
        if _should_run_in_container(local):
            _run_dbt_in_container(subcommand=subcommand, target=target, select_expr=select_expr)
        else:
            _run_dbt_local(subcommand, target, select_expr)
    except SystemExit as exc:
        if not output_json:
            raise
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        echo_json(
            {
                "command": f"dbt {subcommand}",
                "target": target,
                "select": select_expr,
                "exit_code": code,
            }
        )
        raise
    if output_json:
        echo_json(
            {
                "command": f"dbt {subcommand}",
                "target": target,
                "select": select_expr,
                "exit_code": 0,
            }
        )


@click.group("dbt")
def dbt_group() -> None:
    """Dbt commands (adopt, compile, run, test, portability)."""


@dbt_group.command("compile")
@click.option("--target", default=DEFAULT_DBT_TARGET, help="dbt target profile")
@click.option(
    "--local", is_flag=True, help="Run dbt on the host instead of in the orchestrator container."
)
@json_option
def compile_cmd(target: str, local: bool, output_json: bool) -> None:
    """Compile dbt models in the local project."""
    _run_dbt("compile", target, local=local, output_json=output_json)


@dbt_group.command("run")
@click.option("--target", default=DEFAULT_DBT_TARGET, help="dbt target profile")
@click.option("--select", "select_exprs", multiple=True, help="dbt model selector")
@click.option(
    "--local", is_flag=True, help="Run dbt on the host instead of in the orchestrator container."
)
@json_option
@starts_runs
def run_cmd(target: str, select_exprs: tuple[str, ...], local: bool, output_json: bool) -> None:
    """Run dbt models in the local project."""
    enforce_surface_mutation_authorization("dbt.run", get_dbt_adapter)
    _run_dbt("run", target, " ".join(select_exprs) or None, local=local, output_json=output_json)


@dbt_group.command("test")
@click.option("--target", default=DEFAULT_DBT_TARGET, help="dbt target profile")
@click.option("--select", "select_exprs", multiple=True, help="dbt model selector")
@click.option(
    "--local", is_flag=True, help="Run dbt on the host instead of in the orchestrator container."
)
@json_option
def test_cmd(target: str, select_exprs: tuple[str, ...], local: bool, output_json: bool) -> None:
    """Run dbt tests in the local project."""
    _run_dbt("test", target, " ".join(select_exprs) or None, local=local, output_json=output_json)


dbt_group.add_command(adopt_cmd)
dbt_group.add_command(portability_cmd)


DbtCliPlugin = cli_command_plugin_class(
    "DbtCliPlugin",
    name="dbt",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="dbt CLI commands",
    commands=[dbt_group],
)
