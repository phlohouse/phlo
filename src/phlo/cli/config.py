"""
Configuration Management Commands

Commands for managing phlo.yaml infrastructure configuration.
"""

import sys
from collections.abc import Mapping
from difflib import get_close_matches
from pathlib import Path
from typing import Any

import click
import yaml
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.syntax import Syntax
from rich.table import Table

from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_envelope, json_option, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.migrations import CURRENT_FORMAT_VERSION, ConfigFormatError, format_version
from phlo.config.project_file import JOINED_LISTS, read_project_document, read_project_files
from phlo.config_schema import InfrastructureConfig, ProjectConfig
from phlo.infrastructure.config import (
    ProjectConfigError,
    clear_config_cache,
    load_infrastructure_config,
)
from phlo.logging import get_logger
from phlo.yaml_writer import dump_yaml

console = Console()
error_console = Console(stderr=True)
logger = get_logger(__name__)


def _load_phlo_yaml(config_path: Path) -> dict:
    try:
        return read_project_document(config_path.parent)
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("config_yaml_invalid", path=str(config_path), error=str(exc))
        raise user_error("invalid phlo.yaml", details={"File": config_path, "Error": exc}) from exc


def _misspelled(document: Mapping[str, Any]) -> list[str]:
    """A warning for each block that nothing reads and that looks like one phlo knows.

    Packages read blocks of their own, so an unknown name by itself is no error.
    """
    known = [*ProjectConfig.model_fields, "settings", "workflows", *JOINED_LISTS]
    warnings = []
    for name in document:
        if name not in known and (close := get_close_matches(str(name), known, 1, 0.8)):
            warnings.append(f"phlo has no setting called {name}. Did you mean {close[0]}?")
    return warnings


@click.group(cls=PhloGroup)
def config():
    """Manage infrastructure configuration."""


@config.command("inspect", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def show(output_json: bool = False):
    """Show the effective infrastructure configuration.

    \b
    Examples:
      phlo config inspect
      phlo config inspect --json
    """
    try:
        infra_config = load_infrastructure_config()
    except ProjectConfigError as exc:
        config_path = Path.cwd() / "phlo.yaml"
        logger.warning("config_show_yaml_invalid", path=str(config_path), error=str(exc))
        raise user_error("invalid phlo.yaml", details={"File": config_path, "Error": exc}) from exc
    logger.info("config_show_succeeded", output_format="json" if output_json else "yaml")

    if output_json:
        click.echo(json_envelope(data={"infrastructure": infra_config.model_dump(mode="json")}))
        return

    config_dict = infra_config.model_dump(exclude_none=False)
    yaml_output = dump_yaml(
        {"infrastructure": config_dict},
    )
    syntax = Syntax(yaml_output, "yaml", theme="monokai", line_numbers=False)
    console.print("\n[bold]Effective Infrastructure Configuration:[/bold]\n")
    console.print(syntax)


@config.command("validate", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit structured validation results.")
def validate(output_json: bool = False):
    """Validate infrastructure configuration in phlo.yaml.

    \b
    Examples:
      phlo config validate
    """
    config_path = Path.cwd() / "phlo.yaml"

    if not config_path.exists():
        logger.warning("config_validate_file_missing", path=str(config_path))
        raise user_error("No phlo.yaml found in current directory", run="phlo services init")

    if not output_json:
        console.print(f"Validating: {config_path}\n")

    project_config = _load_phlo_yaml(config_path)

    if not project_config:
        logger.warning("config_validate_empty_file", path=str(config_path))
        raise user_error("phlo.yaml is empty", run="phlo config validate")

    try:
        infra_config = ProjectConfig.model_validate(project_config).infrastructure
    except ValidationError as e:
        logger.warning(
            "config_validate_failed",
            path=str(config_path),
            error_count=len(e.errors()),
        )
        raise user_error(
            "Validation Error",
            details=[
                f"{' -> '.join(str(x) for x in error['loc'])}: {error['msg']}"
                for error in e.errors()
            ],
            run="phlo config validate",
        ) from e

    try:
        version = format_version(project_config)
    except ConfigFormatError as exc:
        raise user_error(str(exc)) from exc
    if version > CURRENT_FORMAT_VERSION:
        raise user_error(
            f"phlo.yaml has format {version}, and this phlo knows formats up to "
            f"{CURRENT_FORMAT_VERSION}. Install a newer phlo.",
            reason_code="format_too_new",
        )
    warnings = _misspelled(project_config)

    logger.info(
        "config_validate_succeeded",
        path=str(config_path),
        service_count=len(infra_config.services),
    )

    if output_json:
        if "infrastructure" not in project_config:
            warnings.append("No infrastructure section in phlo.yaml; using defaults.")
        click.echo(
            json_envelope(
                data={
                    "valid": True,
                    "path": str(config_path),
                    "service_count": len(infra_config.services),
                },
                warnings=warnings,
            )
        )
        return

    for warning in warnings:
        console.print(f"[yellow]Warning: {escape(warning)}[/yellow]")
    if "infrastructure" not in project_config:
        logger.info("config_validate_infrastructure_missing", path=str(config_path))
        console.print("[yellow]Warning: No infrastructure section in phlo.yaml[/yellow]")
        console.print(
            "Using default infrastructure configuration. Run [cyan]phlo config upgrade[/cyan] to add it.\n"
        )

    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="green")
    table.add_column("Details")

    table.add_row("Schema Validation", "✓ Valid", "All fields conform to schema")
    table.add_row(
        "Services Defined",
        "✓ Valid",
        f"{len(infra_config.services)} services configured",
    )
    table.add_row(
        "Naming Pattern",
        "✓ Valid",
        f"Pattern: {infra_config.container_naming_pattern}",
    )
    table.add_row(
        "Network Config",
        "✓ Valid",
        f"Driver: {infra_config.network.driver}",
    )

    console.print(table)
    console.print("\n[green]✓ Configuration is valid![/green]\n")


@config.command("upgrade")
@click.option("--force", is_flag=True, help="Overwrite existing infrastructure section")
@click.option(
    "--plan-only",
    is_flag=True,
    help="Print the ordered upgrade plan without applying it",
)
@json_option
def upgrade(force: bool, plan_only: bool, output_json: bool):
    """Add the default infrastructure section to phlo.yaml.

    This writes optional defaults. Rewrites between phlo.yaml formats (removed
    or renamed keys) are `phlo migrate config`, which `phlo upgrade apply`
    runs for you.

    \b
    Examples:
      phlo config upgrade
      phlo config upgrade --plan-only
      phlo config upgrade --force
    """
    config_path = Path.cwd() / "phlo.yaml"

    # --- detect ---
    if not config_path.exists():
        logger.warning("config_upgrade_file_missing", path=str(config_path))
        raise user_error(
            "No phlo.yaml found in current directory",
            missing=config_path,
            run="phlo services init",
            reason_code="project_missing",
        )

    project_config = _load_phlo_yaml(config_path)

    # --- plan ---
    has_infra = "infrastructure" in project_config
    steps = [
        {
            "step": "infrastructure",
            "action": "replace" if has_infra and force else ("skip" if has_infra else "add"),
        }
    ]
    if not output_json:
        console.print("[bold]Upgrade plan[/bold]")
        for step in steps:
            console.print(f"  {step['step']}: {step['action']}")

    if plan_only:
        if output_json:
            echo_json({"steps": steps, "applied": False})
            return
        console.print("Plan only; no changes applied.")
        return

    if has_infra and not force:
        logger.warning(
            "config_upgrade_skipped", path=str(config_path), reason="infrastructure_exists"
        )
        if output_json:
            raise user_error(
                "Infrastructure section already exists in phlo.yaml",
                details=["Pass --force to overwrite it."],
                reason_code="infrastructure_exists",
            )
        console.print("[yellow]Infrastructure section already exists in phlo.yaml[/yellow]")
        error_console.print("Use --force to overwrite")
        sys.exit(1)

    # --- apply ---
    default_infra = InfrastructureConfig()
    project_config["infrastructure"] = default_infra.model_dump(exclude_none=False, mode="python")

    # --- validate ---
    # Everything is worked out and checked before the first file is replaced; a rejected
    # candidate must never become the installed configuration.
    try:
        # Only the changed keys' lines are rewritten, so the files keep their comments.
        files = read_project_files(config_path.parent)
        after = files.holding(project_config)
        InfrastructureConfig.model_validate(after.document.get("infrastructure", {}))
    except Exception as exc:
        logger.warning("config_upgrade_validation_failed", path=str(config_path))
        error_console.print(f"[red]Upgrade validation failed; phlo.yaml unchanged: {exc}[/red]")
        sys.exit(1)
    changes = files.changes_to(after)
    write_settings(config_path.parent, changes)

    if output_json:
        clear_config_cache()
        echo_json({"steps": steps, "applied": True, "file": str(config_path)})
        return

    console.print(f"[green]✓ Updated {config_path}[/green]")
    console.print("Added infrastructure section\n")

    clear_config_cache()
    logger.info("config_upgrade_succeeded", path=str(config_path), force=force)

    console.print("Next steps:")
    console.print("  1. Review the infrastructure section in phlo.yaml")
    console.print("  2. Run [cyan]phlo config validate[/cyan] to verify")
    console.print("  3. Customize service names or container patterns if needed")
