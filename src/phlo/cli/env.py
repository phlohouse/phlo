"""
Environment Configuration Commands

Commands for exporting generated environment configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click
import yaml

from phlo.cli import show
from phlo.cli.commands.services.utils import inline_service_definitions
from phlo.cli.output import echo_json, json_option
from phlo.config.project_file import read_project_document
from phlo.config.project_secrets import read_project_secrets
from phlo.infrastructure.container_backend import (
    ContainerRuntimeUnavailable,
    project_container_host_identity,
)
from phlo.logging import get_logger
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery.services import (
    ServiceDefinition,
    ServiceDiscovery,
    disabled_with_dependents,
)

logger = get_logger(__name__)


@click.group()
def env() -> None:
    """Manage environment configuration."""


@env.command("export")
@click.option(
    "--include-secrets",
    is_flag=True,
    help="Include the project secrets environment in the export output.",
)
@click.option(
    "--output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write output to a file instead of stdout.",
)
@click.option(
    "--format",
    "_format",
    type=click.Choice(["dotenv"], case_sensitive=False),
    default="dotenv",
    help="Output format (dotenv only for now).",
)
@json_option
def export_env(include_secrets: bool, output: Path | None, _format: str, output_json: bool) -> None:
    """Export the generated environment configuration.

    Examples:
        phlo env export
        phlo env export --include-secrets
        phlo env export --output env.full

    With ``--include-secrets`` the output embeds real values from
    the project secrets file; do not write it to a committed location.

    """
    config = _load_project_config()
    env_overrides = _get_env_overrides(config)
    logger.info(
        "env_export_started",
        include_secrets=include_secrets,
        output_file=output is not None,
        output_format=_format,
    )

    discovery = ServiceDiscovery()
    all_services = discovery.discover()
    if not all_services:
        logger.warning("env_export_no_services_found")
        raise click.ClickException(
            "This project has no services. Add one, or go to the project's folder first."
        )

    services_to_install = _select_services(discovery, all_services, config)
    try:
        host_identity = project_container_host_identity()
    except ContainerRuntimeUnavailable as exc:
        raise click.ClickException(str(exc)) from None
    composer = ComposeGenerator(discovery, host_identity=host_identity)

    env_content = composer.generate_env(services_to_install, env_overrides=env_overrides)

    if include_secrets:
        existing_env_local = read_project_secrets(Path.cwd() / ".phlo", as_written=True)
        env_local_content = composer.generate_env_local(
            services_to_install,
            env_overrides=env_overrides,
            existing_values=existing_env_local,
        )
        content = f"{env_content.rstrip()}\n\n{env_local_content.lstrip()}"
    else:
        content = env_content

    if output:
        output.write_text(content)
        logger.info("env_export_succeeded", output_file=str(output))
        if output_json:
            echo_json({"written": str(output), "include_secrets": include_secrets})
            return
        show.done(
            f"The environment is in {output}",
            {
                "Secrets": "in it as they are, so keep it to yourself"
                if include_secrets
                else "left out"
            },
        )
    elif output_json:
        logger.info("env_export_succeeded", output_file=None)
        variables = {}
        for line in content.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key, _, value = stripped.partition("=")
                variables[key.strip()] = value.strip()
        echo_json({"include_secrets": include_secrets, "variables": variables})
    else:
        logger.info("env_export_succeeded", output_file=None)
        show.raw(content)


def _load_project_config() -> dict[str, Any]:
    config_path = Path.cwd() / "phlo.yaml"
    if not config_path.exists():
        return {}
    try:
        return read_project_document(config_path.parent)
    except (OSError, yaml.YAMLError):
        logger.warning("env_export_config_load_failed", path=str(config_path), exc_info=True)
        raise click.ClickException(f"Failed to read {config_path}.") from None


def _get_env_overrides(config: dict[str, Any]) -> dict[str, Any]:
    env_overrides = config.get("env", {}) if isinstance(config, dict) else {}
    return env_overrides if isinstance(env_overrides, dict) else {}


def _select_services(
    discovery: ServiceDiscovery,
    all_services: dict[str, ServiceDefinition],
    config: dict[str, Any],
) -> list[ServiceDefinition]:
    user_overrides = config.get("services", {}) if isinstance(config, dict) else {}

    disabled_services = {
        name
        for name, cfg in user_overrides.items()
        if isinstance(cfg, dict) and cfg.get("enabled") is False
    }

    default_services = discovery.get_default_services(disabled_services=disabled_services)
    blocked = disabled_with_dependents(all_services.values(), disabled_services)
    profile_services = [
        service
        for service in all_services.values()
        if service.profile and service.name not in blocked
    ]

    return default_services + profile_services + inline_service_definitions(config)
