"""The settings that services cannot start without, and where a missing one belongs."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import click
import yaml

from phlo.cli.commands.services.ports import (
    _load_environment,
)
from phlo.cli.commands.services.processes import _load_project_config
from phlo.config.layout import env_defaults_path, env_secrets_path
from phlo.config.project_secrets import (
    is_managed,
    secrets_form,
)
from phlo.logging import get_logger
from phlo.plugins.compose.env import unsupported_env_settings
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from phlo.plugins.discovery.services import ServiceDefinition

logger = get_logger(__name__)


def missing_required_env_vars(
    *,
    phlo_dir: Path,
    project_root: Path,
    services: list[ServiceDefinition],
) -> dict[str, list[str]]:
    """Return, per service, the required env values left unset.

    A value is required when it has no default and is not marked
    ``required: false`` (compose derives those when they are empty).
    """
    if not services:
        return {}

    env = _load_environment(phlo_dir, _load_project_config(project_root))
    return unset_required(services, env, _compose_provided_values(phlo_dir))


def unset_required(
    services: list[ServiceDefinition],
    env: Mapping[str, str],
    baked: Mapping[str, set[str]],
) -> dict[str, list[str]]:
    """Return, per service, the required values that neither ``env`` nor its Compose file has."""
    missing: dict[str, list[str]] = {}
    for service in services:
        for env_name, spec in sorted((service.env_vars or {}).items()):
            if not isinstance(spec, dict) or "default" in spec or spec.get("required") is False:
                continue
            value = env.get(env_name)
            if (value is None or value == "") and env_name not in baked.get(service.name, ()):
                missing.setdefault(service.name, []).append(env_name)
    return missing


def _compose_provided_values(phlo_dir: Path) -> dict[str, set[str]]:
    """Return, per service, the settings the generated Compose file already supplies.

    `phlo services upgrade` never edits env files: it writes the settings it
    derives (such as the local sign-in issuer) as Compose defaults instead.
    """
    try:
        document = load_yaml((phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return provided_values(document)


def provided_values(document: object) -> dict[str, set[str]]:
    """Return, per service of a Compose document, the settings it already supplies."""
    services = document.get("services") if isinstance(document, dict) else None
    provided: dict[str, set[str]] = {}
    for name, config in (services or {}).items():
        environment = config.get("environment") if isinstance(config, dict) else None
        if not isinstance(environment, dict):
            continue
        for key, value in environment.items():
            text = "" if value is None else str(value)
            default = re.fullmatch(rf"\$\{{{re.escape(str(key))}:?-(.+)\}}", text)
            if default or (text and "${" not in text):
                provided.setdefault(str(name), set()).add(str(key))
    return provided


def _project_relative(phlo_dir: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(phlo_dir.resolve().parent))
    except ValueError:
        return str(path)


def describe_missing_env(phlo_dir: Path, service: ServiceDefinition, names: list[str]) -> str:
    """Say which values a service needs and the project file each one belongs in."""
    env_vars = service.env_vars or {}
    secrets = [n for n in names if isinstance(env_vars.get(n), dict) and env_vars[n].get("secret")]
    settings = [n for n in names if n not in secrets]
    parts = []
    if settings:
        target = _project_relative(phlo_dir, env_defaults_path(phlo_dir))
        parts.append(f"set {', '.join(settings)} in {target} (or phlo.yaml env:)")
    if secrets:
        if is_managed(secrets_form(phlo_dir)):
            parts.append(f"set {', '.join(secrets)} with `phlo secrets set NAME`")
        else:
            target = _project_relative(phlo_dir, env_secrets_path(phlo_dir))
            parts.append(f"set {', '.join(secrets)} in {target}")
    return "; ".join(parts)


def _preflight_required_env_vars(
    *,
    phlo_dir: Path,
    project_root: Path,
    services: list[ServiceDefinition],
) -> None:
    """Fail before compose start when selected services are missing required env values."""
    missing = missing_required_env_vars(
        phlo_dir=phlo_dir, project_root=project_root, services=services
    )
    unsupported = unsupported_env_settings(
        services, _load_environment(phlo_dir, _load_project_config(project_root))
    )
    if unsupported:
        raise click.ClickException(" ".join(unsupported))
    if not missing:
        return

    rendered = ", ".join(f"{name}: {env}" for name, envs in missing.items() for env in envs)
    logger.warning(
        "services_start_required_env_missing",
        missing=rendered,
        service_count=len(services),
    )
    by_name = {service.name: service for service in services}
    details = " ".join(
        f"{name} needs configuration: {describe_missing_env(phlo_dir, by_name[name], envs)}."
        for name, envs in missing.items()
    )
    raise click.ClickException(
        f"required environment values are missing for selected services: {rendered}. {details}"
    )
