"""
Configuration Management Commands

Commands for managing phlo.yaml infrastructure configuration.
"""

from collections.abc import Mapping
from difflib import get_close_matches
from pathlib import Path
from typing import Any

import click
import yaml
from pydantic import ValidationError

from phlo.cli import show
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
    known = [*ProjectConfig.model_fields, "settings", *JOINED_LISTS]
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
def inspect_cmd(output_json: bool = False):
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
        show.raw(json_envelope(data={"infrastructure": infra_config.model_dump(mode="json")}))
        return

    config_dict = infra_config.model_dump(exclude_none=False)
    yaml_output = dump_yaml(
        {"infrastructure": config_dict},
    )
    show.raw(yaml_output.rstrip("\n"))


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
        show.raw(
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
        show.warning(warning)
    show.done(
        "phlo.yaml is valid",
        {
            "File": config_path,
            "Services": f"{len(infra_config.services)} with settings under infrastructure",
        },
    )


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
    if plan_only:
        if output_json:
            echo_json({"steps": steps, "applied": False})
            return
        show.heading("This would change phlo.yaml")
        show.line()
        show.facts([(step["step"], step["action"]) for step in steps])
        show.note("\nNothing changed: this only looked.")
        return

    if has_infra and not force:
        logger.warning(
            "config_upgrade_skipped", path=str(config_path), reason="infrastructure_exists"
        )
        raise user_error(
            "Infrastructure section already exists in phlo.yaml",
            details=["Pass --force to overwrite it."],
            reason_code="infrastructure_exists",
        )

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
        raise user_error(
            "the defaults do not fit this phlo.yaml, which stays as it was", details=[str(exc)]
        ) from exc
    changes = files.changes_to(after)
    write_settings(config_path.parent, changes)

    if output_json:
        clear_config_cache()
        echo_json({"steps": steps, "applied": True, "file": str(config_path)})
        return

    clear_config_cache()
    logger.info("config_upgrade_succeeded", path=str(config_path), force=force)

    show.done(
        "phlo.yaml has an infrastructure section",
        {"File": config_path, "Holds": "logging, memory limits and services, at their defaults"},
        next=[("phlo config validate", "check it after a change")],
    )
