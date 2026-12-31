"""Shared helpers for service CLI commands.

Parses and validates --service/--profile selections against discovered
profiles, reads service names from the compose file (a malformed file yields
no services rather than an error), and runs compose commands with uniform
ClickException error handling.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from subprocess import TimeoutExpired
from typing import TYPE_CHECKING, Any

import click
import yaml

from phlo.cli import show
from phlo.cli.infrastructure.command import run_command
from phlo.config.project import get_enabled_disabled_service_names
from phlo.config.project_file import read_project_document
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    import subprocess

logger = get_logger(__name__)


def service_names[R](text: str) -> Callable[[Callable[..., R]], Callable[..., R]]:
    """Let a command take services as plain names and as ``--service``, both in ``service``."""

    def decorate(command: Callable[..., R]) -> Callable[..., R]:
        @functools.wraps(command)
        def merged(*args: Any, **kwargs: Any) -> R:
            kwargs["service"] = (*kwargs.pop("names", ()), *(kwargs.get("service") or ()))
            return command(*args, **kwargs)

        argument = click.argument("names", nargs=-1, metavar="[SERVICE]...")
        option = click.option("--service", multiple=True, help=text)
        return argument(option(merged))

    return decorate


def parse_service_args(values: tuple[str, ...] | list[str]) -> list[str]:
    """Parse comma-separated and repeated --service arguments into a flat list."""
    names: list[str] = []
    for value in values:
        names.extend(part.strip() for part in value.split(",") if part.strip())
    return list(dict.fromkeys(names))


def validate_requested_profiles(profile_names: tuple[str, ...]) -> tuple[str, ...]:
    """Normalize and validate requested profile names.

    Raises click.ClickException for unknown profiles.
    """
    requested = tuple(dict.fromkeys(name.strip() for name in profile_names if name.strip()))
    if not requested:
        return ()

    available = ServiceDiscovery().get_available_profiles()
    unknown = sorted(set(requested) - available)
    if unknown:
        label = "profile" if len(unknown) == 1 else "profiles"
        raise click.ClickException(
            f"Invalid {label}: {', '.join(unknown)}. "
            f"Valid profile options: {', '.join(sorted(available)) or '(none)'}"
        )
    return requested


def load_compose_service_names(compose_file: Path) -> list[str]:
    """Load service names from a docker-compose.yml file."""
    import yaml

    from phlo.yaml_reader import load_yaml

    try:
        config = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        config = {}
    return list((config.get("services") or {}).keys())


def run_compose(
    cmd: list[str],
    *,
    check: bool = False,
    capture_output: bool = False,
) -> subprocess.CompletedProcess:
    """Run a compose command with standardized error handling.

    Raises click.ClickException on FileNotFoundError, TimeoutExpired, or OSError.
    """
    try:
        return run_command(cmd, check=check, capture_output=capture_output)
    except FileNotFoundError:
        backend = cmd[0] if cmd else "container"
        raise click.ClickException(
            f"{backend} command not found. Install or configure the selected container backend."
        ) from None
    except TimeoutExpired as exc:
        raise click.ClickException(f"container compose timed out: {' '.join(cmd)}") from exc
    except OSError as exc:
        raise click.ClickException(f"container compose failed unexpectedly: {exc}") from exc


def compose_failure(doing: str, cmd: Sequence[str], code: int) -> str:
    """What a person reads when the container engine failed; its own words are above it."""
    if show.verbose():
        show.detail(f"$ {' '.join(cmd)}")
    return (
        f"{Path(cmd[0]).name} could not {doing} (exit code {code})\n"
        "Add --verbose to see its command and all that it prints."
    )


def load_compose_services(compose_file: Path) -> dict[str, Any]:
    """Load the generated Compose services map used by readiness helpers."""
    try:
        compose = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise click.ClickException(
            f"Failed to read readiness contract from {compose_file}: {exc}"
        ) from exc
    services = compose.get("services") if isinstance(compose, dict) else None
    return services if isinstance(services, dict) else {}


def default_compose_service_names(
    compose_file: Path, enabled_names: Collection[str] = ()
) -> list[str]:
    """Return the services and dependencies a plain start brings up.

    That is every rendered service without a Compose profile, plus the rendered
    profile services the project enabled in phlo.yaml (``phlo services init
    --profile`` and ``phlo services add`` record them there), plus the rendered
    companions of what was selected: the Query page's read-only server belongs
    with the API and the engine it serves, although phlo.yaml never names it.
    """
    services = load_compose_services(compose_file)
    selected = {
        name
        for name, config in services.items()
        if isinstance(config, dict) and (not config.get("profiles") or name in enabled_names)
    }
    pending = list(selected)
    while pending:
        name = pending.pop()
        config = services.get(name)
        if not isinstance(config, dict):
            continue
        dependencies = config.get("depends_on") or {}
        dependency_names = dependencies if isinstance(dependencies, list) else dependencies.keys()
        for dependency in dependency_names:
            if dependency in services and dependency not in selected:
                selected.add(dependency)
                pending.append(dependency)
        if not pending:
            companions = _companions_of(selected, services)
            selected.update(companions)
            pending.extend(companions)
    return sorted(selected)


def _companions_of(selected: set[str], services: Mapping[str, Any]) -> list[str]:
    """Return the rendered services that run beside ``selected`` but are not in it yet."""
    left_out = [name for name in services if name not in selected]
    if not left_out:
        return []

    definitions = ServiceDiscovery().discover()
    return [
        name
        for name in left_out
        if (definition := definitions.get(name)) is not None
        and definition.companion_of
        and selected.issuperset(definition.companion_of)
    ]


def default_compose_profiles(
    compose_file: Path, enabled_names: Collection[str] = ()
) -> tuple[str, ...]:
    """Return the Compose profiles a plain start must activate for its selection."""
    services = load_compose_services(compose_file)
    profiles: set[str] = set()
    for name in default_compose_service_names(compose_file, enabled_names):
        config = services.get(name)
        if isinstance(config, dict):
            profiles.update(str(profile) for profile in config.get("profiles") or [])
    return tuple(sorted(profiles))


def load_enabled_service_names(project_root: Path) -> set[str]:
    """Load enabled service names from project config, tolerating missing/bad files."""
    return load_service_state_names(project_root)[0]


def load_service_state_names(project_root: Path) -> tuple[set[str], set[str]]:
    """Load enabled and disabled service names, tolerating missing or bad files."""
    config_file = project_root / "phlo.yaml"
    if not config_file.exists():
        return set(), set()

    try:
        config = read_project_document(project_root)
    except (OSError, yaml.YAMLError):
        logger.warning(
            "services_start_config_read_failed",
            config_file=str(config_file),
            exc_info=True,
        )
        return set(), set()

    enabled_names, disabled_names = get_enabled_disabled_service_names(config)
    return enabled_names - disabled_names, disabled_names
