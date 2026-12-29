"""Development server command for local Dagster development.

This module implements the `phlo dev` CLI command, which starts a local
Dagster development server for iterative pipeline development. It wraps
the `dagster dev` command with Phlo-specific configuration.

Features:
    - Automatic pipelines directory creation
    - Project validation (pyproject.toml check)
    - Configurable host and port binding
    - Environment variable injection for Phlo configuration
    - Keyboard interrupt handling for clean shutdown
    - Process lifecycle logging

Environment Setup:
    Sets PHLO_DOMAINS_PATH to enable framework definitions discovery, and
    keeps runs in .phlo/state/dagster unless DAGSTER_HOME is already set.
    Validates project structure before starting server.

Requirements:
    - pyproject.toml in current directory
    - Dagster installed in environment
    - Pipelines directory (auto-created if missing)

Example:
    CLI usage::

        phlo dev                                    # Default host/port
        phlo dev --host 0.0.0.0 --port 8080        # Custom binding
        phlo dev --domains-path custom_pipelines  # Non-standard path

"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import click
from phlo.cli.contract import refuses_json
from phlo.config.env import load_project_env
from phlo.logging import get_logger
from phlo.project_layout import refuse_old_layout

logger = get_logger(__name__)


def dev_dagster_home(project_root: Path) -> Path:
    """Where ``phlo dev`` keeps Dagster's runs and loaded partitions."""
    return project_root / ".phlo" / "state" / "dagster"


@refuses_json("it runs until you stop it")
@click.command("dev")
@click.option("--host", default="127.0.0.1", help="Host to bind to")
@click.option("--port", default=3000, type=int, help="Port to bind to")
@click.option("--domains-path", default="domains", help="Folder that holds the project's domains")
def dev(host: str, port: int, domains_path: str) -> None:
    """Start the Dagster development server for your pipelines.

    Exits when pyproject.toml is not found or the dagster command fails.
    """
    click.echo("Starting Phlo development server...\n")
    logger.info(
        "dagster_dev_command_started",
        host=host,
        port=port,
        domains_path=domains_path,
    )

    if not Path("pyproject.toml").exists():
        logger.error("dagster_dev_project_not_initialized", domains_path=domains_path)
        click.echo("Error: No pyproject.toml found", err=True)
        click.echo("\nAre you in a Phlo project directory?", err=True)
        click.echo("Initialize a new project with: phlo init", err=True)
        sys.exit(1)

    refuse_old_layout(Path.cwd())
    domains_dir = Path(domains_path)
    if not domains_dir.exists():
        logger.warning(
            "dagster_dev_pipelines_dir_missing_creating",
            domains_path=domains_path,
        )
        click.echo(f"Warning: Pipelines directory not found: {domains_path}")
        click.echo("Creating empty pipelines directory...")
        domains_dir.mkdir(parents=True, exist_ok=True)
        (domains_dir / "__init__.py").write_text(
            '"""One folder for each domain of the project."""\n'
        )

    project_root = Path.cwd().resolve()
    child_env = os.environ.copy()
    for key, value in load_project_env(project_root, include_os=False).items():
        child_env.setdefault(key, value)
    child_env["PHLO_DOMAINS_PATH"] = domains_path
    child_env["DOMAINS_PATH"] = domains_path
    child_env.setdefault("PHLO_DAGSTER_DEV", "1")
    child_env["PHLO_PROJECT_PATH"] = str(project_root)
    # The journal behind `phlo logs`, which the stack's containers keep too.
    child_env.setdefault("PHLO_RUN_JOURNAL", "true")
    if not child_env.get("DAGSTER_HOME"):
        # Without a home, Dagster keeps runs and loaded partitions in a
        # temporary folder and deletes it when the server stops.
        home = dev_dagster_home(project_root)
        home.mkdir(parents=True, exist_ok=True)
        child_env["DAGSTER_HOME"] = str(home)

    click.echo(f"Pipelines directory: {domains_path}")
    click.echo(f"Starting server at http://{host}:{port}\n")

    cmd = [
        "dagster",
        "dev",
        "-m",
        "phlo_dagster.framework.definitions",
        "-h",
        host,
        "-p",
        str(port),
    ]
    logger.info(
        "dagster_dev_process_launching",
        host=host,
        port=port,
        domains_path=domains_path,
    )

    try:
        subprocess.run(cmd, check=True, env=child_env)
        logger.info("dagster_dev_process_exited_cleanly")
    except KeyboardInterrupt:
        logger.info("dagster_dev_process_interrupted")
        click.echo("\n\nShutting down Dagster development server...")
    except FileNotFoundError:
        logger.error("dagster_dev_binary_not_found", binary="dagster")
        click.echo("Error: dagster command not found", err=True)
        click.echo("\nInstall Phlo with: pip install -e .", err=True)
        sys.exit(1)
    except subprocess.CalledProcessError as exc:
        logger.error(
            "dagster_dev_process_failed",
            returncode=exc.returncode,
            exc_info=True,
        )
        click.echo(f"\nDagster failed with exit code {exc.returncode}", err=True)
        sys.exit(exc.returncode)
