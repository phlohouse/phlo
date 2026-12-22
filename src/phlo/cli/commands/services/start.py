"""Start command for Phlo infrastructure services.

Builds a preflight plan (requested services, profiles, host ports, required
env) and fails before touching the container backend if anything is missing.
Supports compose-backed and native subprocess modes; starting is a mutation
and requires authorization via services.start.
"""

from __future__ import annotations

import asyncio
import errno
import os
import re
import signal
import socket
import subprocess
import time
from collections.abc import Callable, Collection, Coroutine
from dataclasses import replace
from pathlib import Path
from time import monotonic as _readiness_monotonic
from time import sleep as _readiness_sleep
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.common import (
    load_compose_service_names,
    parse_service_args,
    validate_requested_profiles,
)
from phlo.cli.commands.services.planner import StartPreflightPlan, build_start_preflight_plan
from phlo.cli.commands.services.ports import (
    _load_environment,
    _parse_compose_port_spec,
    _resolve_host_port,
)
from phlo.cli.commands.services.utils import (
    _emit_service_lifecycle_events,
    _get_service_overrides,
    _load_native_state,
    _run_service_hooks,
    _save_native_state,
    _stop_native_processes,
    ensure_phlo_dir,
    get_enabled_disabled_service_names,
    get_profile_service_names,
    inline_service_definitions,
    prepare_api_runtime_directories,
    require_container_backend,
    stage_uv_lock_metadata,
    stale_generated_build_inputs,
)
from phlo.cli.infrastructure.command import run_command
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import (
    ContainerBackend,
    ContainerRuntimeUnavailable,
    ServiceStatus,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import json_option, json_result, missing_compose_file_error, user_error
from phlo.config.layout import env_defaults_path, env_secrets_path
from phlo.config.project_secrets import (
    is_managed,
    project_env_layers,
    secrets_form,
    update_project_secrets,
)
from phlo.logging import get_logger
from phlo.plugins.compose.env import missing_generated_secrets, unsupported_env_settings
from phlo.plugins.discovery._service_definition import ServicePortRangeError
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

if TYPE_CHECKING:
    from phlo.plugins.compose.native import NativeProcessManager

logger = get_logger(__name__)

READINESS_TIMEOUT_SECONDS = 60
READINESS_POLL_SECONDS = 1


def _load_compose_services(compose_file: Path) -> dict[str, Any]:
    """Load the generated Compose services map used by readiness helpers."""
    try:
        compose = yaml.safe_load(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise click.ClickException(
            f"Failed to read readiness contract from {compose_file}: {exc}"
        ) from exc
    services = compose.get("services") if isinstance(compose, dict) else None
    return services if isinstance(services, dict) else {}


def _declared_healthcheck_services(compose_file: Path, service_names: list[str]) -> set[str]:
    """Return selected services that declare a Compose healthcheck.

    Readiness is deliberately driven by the generated Compose contract rather
    than a backend-specific convention.  ``healthcheck: {disable: true}`` is
    an explicit opt-out and uses the stable-running-state condition instead.
    """
    services = _load_compose_services(compose_file)
    return {
        name
        for name in service_names
        if isinstance(services.get(name), dict)
        and isinstance(services[name].get("healthcheck"), dict)
        and not services[name]["healthcheck"].get("disable", False)
    }


def _declared_completed_successfully_services(
    compose_file: Path, service_names: list[str]
) -> set[str]:
    """Return selected services whose Compose contract defines a one-shot job.

    A ``service_completed_successfully`` dependency is the Compose contract
    that identifies a job whose successful exit is its ready state. Generated
    setup companions also use the explicit ``*-setup`` plus ``restart: "no"``
    contract: they prepare a dependency but need not have a downstream
    completion edge. Both forms avoid treating an arbitrary exited service as
    ready.
    """
    services = _load_compose_services(compose_file)
    selected_services = set(service_names)
    completed_successfully = {
        name
        for name in selected_services
        if name.endswith("-setup")
        and isinstance(services.get(name), dict)
        and services[name].get("restart") == "no"
    }
    for config in services.values():
        if not isinstance(config, dict):
            continue
        dependencies = config.get("depends_on")
        if not isinstance(dependencies, dict):
            continue
        for dependency, dependency_config in dependencies.items():
            if (
                dependency in selected_services
                and isinstance(dependency_config, dict)
                and dependency_config.get("condition") == "service_completed_successfully"
            ):
                completed_successfully.add(dependency)
    return completed_successfully


def _default_compose_service_names(
    compose_file: Path, enabled_names: Collection[str] = ()
) -> list[str]:
    """Return the services and dependencies a plain start brings up.

    That is every rendered service without a Compose profile, plus the rendered
    profile services the project enabled in phlo.yaml (``phlo services init
    --profile`` and ``phlo services add`` record them there).
    """
    services = _load_compose_services(compose_file)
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
    return sorted(selected)


def _default_compose_profiles(
    compose_file: Path, enabled_names: Collection[str] = ()
) -> tuple[str, ...]:
    """Return the Compose profiles a plain start must activate for its selection."""
    services = _load_compose_services(compose_file)
    profiles: set[str] = set()
    for name in _default_compose_service_names(compose_file, enabled_names):
        config = services.get(name)
        if isinstance(config, dict):
            profiles.update(str(profile) for profile in config.get("profiles") or [])
    return tuple(sorted(profiles))


def _project_service_statuses(
    backend: ContainerBackend,
    project_name: str,
    *,
    deadline: float,
) -> list[ServiceStatus] | None:
    """Read readiness states while retaining compatibility with legacy backends.

    Third-party and test backends that predate the explicit readiness method
    still provide the running-state observation used by earlier CLI versions.
    Returns None when the inspection timed out, which is no observation at all.
    """
    status_reader = getattr(backend, "project_service_statuses", None)
    if callable(status_reader):
        try:
            return status_reader(project_name, deadline=deadline)
        except subprocess.TimeoutExpired:
            return None
    return []


def _format_service_statuses(
    service_names: list[str],
    statuses: list[ServiceStatus],
) -> str:
    """Render one actionable state for every requested service."""
    by_service: dict[str, list[ServiceStatus]] = {}
    for status in statuses:
        by_service.setdefault(status.service, []).append(status)
    rendered: list[str] = []
    for service in sorted(service_names):
        entries = by_service.get(service)
        if not entries:
            rendered.append(f"{service} (not created)")
            continue
        rendered.extend(
            f"{service} (state={entry.state or 'unknown'}"
            + (f", health={entry.health}" if entry.health else "")
            + (f", exit_code={entry.exit_code}" if entry.exit_code is not None else "")
            + ")"
            for entry in entries
        )
    return ", ".join(rendered)


def _wait_for_services_ready(
    *,
    backend: ContainerBackend,
    project_name: str,
    compose_file: Path,
    service_names: list[str],
    timeout_seconds: float = READINESS_TIMEOUT_SECONDS,
    poll_seconds: float = READINESS_POLL_SECONDS,
) -> list[str]:
    """Wait for every selected compose service to meet its declared readiness.

    A declared Compose healthcheck must report ``healthy``. Services without
    one are ready once their container reports ``running``, except a service
    named by a ``service_completed_successfully`` dependency or with the
    generated ``*-setup``/``restart: "no"`` contract, which is ready after
    exiting with status 0. No containers are stopped on timeout: the final
    state and log command make partial startup inspectable and recoverable.
    """
    healthcheck_services = _declared_healthcheck_services(compose_file, service_names)
    completed_successfully_services = _declared_completed_successfully_services(
        compose_file, service_names
    )
    if not callable(getattr(backend, "project_service_statuses", None)):
        # Backends created before the explicit readiness contract retain the
        # previous successful-start behavior until they opt into it.
        return sorted(service_names)
    deadline = _readiness_monotonic() + timeout_seconds
    latest: list[ServiceStatus] = []
    has_observation = False
    while True:
        # Do not replace the last observed state with a no-budget inspection
        # after polling has already reached the readiness deadline.
        if has_observation and _readiness_monotonic() >= deadline:
            rendered = _format_service_statuses(service_names, latest)
            logger.error(
                "services_start_readiness_timeout",
                project_name=project_name,
                timeout_seconds=timeout_seconds,
                services=rendered,
            )
            raise user_error(
                f"services did not become ready within {timeout_seconds:g}s: {rendered}. "
                "Containers were left running for inspection; "
                "`phlo services logs <service>` shows why a service is not ready.",
                run="phlo services list",
                reason_code="services_not_ready",
            )
        observed = _project_service_statuses(backend, project_name, deadline=deadline)
        if observed is None or (not observed and latest and _readiness_monotonic() >= deadline):
            # The inspection ran out of time: it says nothing about the
            # services, so keep the last real observation for the report
            # rather than calling every service "not created".
            observed = latest
        latest = observed
        has_observation = True
        by_service: dict[str, list[ServiceStatus]] = {}
        for status in latest:
            by_service.setdefault(status.service, []).append(status)
        ready = True
        for service in service_names:
            entries = by_service.get(service, [])
            if not entries:
                ready = False
                break
            if service in completed_successfully_services:
                if any(entry.state != "exited" or entry.exit_code != 0 for entry in entries):
                    ready = False
                    break
                continue
            if any(entry.state != "running" for entry in entries):
                ready = False
                break
            if service in healthcheck_services and any(
                entry.health != "healthy" for entry in entries
            ):
                ready = False
                break
        if ready:
            return sorted(service_names)
        if _readiness_monotonic() >= deadline:
            rendered = _format_service_statuses(service_names, latest)
            logger.error(
                "services_start_readiness_timeout",
                project_name=project_name,
                timeout_seconds=timeout_seconds,
                services=rendered,
            )
            raise user_error(
                f"services did not become ready within {timeout_seconds:g}s: {rendered}. "
                "Containers were left running for inspection; "
                "`phlo services logs <service>` shows why a service is not ready.",
                run="phlo services list",
                reason_code="services_not_ready",
            )
        _readiness_sleep(poll_seconds)


def _load_native_env_overrides(project_root: Path) -> dict[str, str]:
    """Load project env values for native service subprocesses."""
    env_values: dict[str, str] = {}
    for _, values in project_env_layers(project_root / ".phlo", strip_quotes=True):
        for key, value in values.items():
            env_values[key.strip()] = value
    return env_values


def _native_service_environment(project_root: Path) -> dict[str, dict[str, str]]:
    """Each service's phlo.yaml ``environment``, as Compose gives its container.

    Native processes get the same values, after the project env files.
    """
    from phlo.plugins.compose.env import normalize_env_overrides

    result: dict[str, dict[str, str]] = {}
    for name, override in _get_service_overrides(_load_project_config(project_root)).items():
        environment = override.get("environment")
        if isinstance(environment, dict):
            result[name] = normalize_env_overrides(environment)
    return result


def _load_disabled_service_names(project_root: Path) -> set[str]:
    """Load disabled service names from project config, tolerating missing/bad files."""
    return _load_service_state_names(project_root)[1]


def _load_enabled_service_names(project_root: Path) -> set[str]:
    """Load enabled service names from project config, tolerating missing/bad files."""
    return _load_service_state_names(project_root)[0]


def _load_service_state_names(project_root: Path) -> tuple[set[str], set[str]]:
    """Load enabled and disabled service names, tolerating missing or bad files."""
    config_file = project_root / "phlo.yaml"
    if not config_file.exists():
        return set(), set()

    try:
        config = yaml.safe_load(config_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        logger.warning(
            "services_start_config_read_failed",
            config_file=str(config_file),
            exc_info=True,
        )
        return set(), set()

    enabled_names, disabled_names = get_enabled_disabled_service_names(
        config if isinstance(config, dict) else {}
    )
    return enabled_names - disabled_names, disabled_names


def _load_project_config(project_root: Path) -> dict[str, Any]:
    """Load project config for service startup checks."""
    config_file = project_root / "phlo.yaml"
    if not config_file.exists():
        return {}

    try:
        config = yaml.safe_load(config_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        logger.warning(
            "services_start_config_read_failed",
            config_file=str(config_file),
            exc_info=True,
        )
        return {}

    return config if isinstance(config, dict) else {}


def _is_host_port_available(port: int) -> bool:
    """Return whether the local host can bind the given TCP port."""
    bind_targets = [(socket.AF_INET, ("0.0.0.0", port))]
    if hasattr(socket, "AF_INET6"):
        bind_targets.append((socket.AF_INET6, ("::", port)))

    for family, address in bind_targets:
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(address)
        except AttributeError:
            continue
        except OSError as exc:
            # A host without IPv6 cannot bind "::" at all; that says nothing
            # about whether the port is free.
            if exc.errno in {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL} and family != socket.AF_INET:
                continue
            return False
    return True


def _preflight_requested_host_ports(
    *,
    plan: StartPreflightPlan,
) -> None:
    """Fail early when requested stopped services would collide with local host ports."""
    try:
        compose_config = yaml.safe_load(plan.compose_file.read_text()) or {}
    except OSError as exc:
        raise click.ClickException(f"Failed to read {plan.compose_file}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise click.ClickException(f"Failed to parse {plan.compose_file}: {exc}") from exc

    services = compose_config.get("services") or {}
    if not isinstance(services, dict):
        return

    selected_services = {
        name: service_config
        for name in plan.service_names
        if isinstance((service_config := services.get(name)), dict)
        and bool(service_config.get("ports"))
    }
    if not selected_services:
        return

    config = _load_project_config(plan.project_root)
    env = _load_environment(plan.phlo_dir, config)
    backend = select_project_container_backend(cli_backend=plan.backend_name)
    try:
        containers = backend.list_project_containers(plan.project_name)
    except ContainerRuntimeUnavailable as exc:
        raise click.ClickException(str(exc)) from exc
    running_containers = {
        container.service: {"status": container.state, "ports": []} for container in containers
    }

    invalid_ports, requested_ports = _requested_host_ports(
        selected_services, running_containers, env
    )
    conflicts = [entry for entry in requested_ports if not _is_host_port_available(entry[1])]

    if invalid_ports:
        rendered = ", ".join(
            f"{service} -> {value}" + (f" ({env_var})" if env_var else f" in {port_spec}")
            for service, port_spec, env_var, value in invalid_ports
        )
        logger.warning(
            "services_start_invalid_host_ports",
            project_name=plan.project_name,
            invalid_ports=rendered,
        )
        raise click.ClickException(
            "invalid host port value before starting services: "
            f"{rendered}. Use a numeric TCP port in .phlo/.env.local or phlo.yaml env:."
        )

    if not conflicts:
        return

    rendered = ", ".join(
        f"{service} -> {port}" + (f" ({env_var})" if env_var else "")
        for service, port, env_var in conflicts
    )
    logger.warning(
        "services_start_host_port_conflicts",
        project_name=plan.project_name,
        conflicts=rendered,
    )
    raise click.ClickException(
        "host port already in use before starting services: "
        f"{rendered}. Stop the process using the port or set another one under env: in phlo.yaml."
    )


def _requested_host_ports(
    selected_services: dict[str, Any],
    running_containers: dict[str, Any],
    env: dict[str, str],
) -> tuple[list[tuple[str, str, str | None, str]], list[tuple[str, int, str | None]]]:
    """Resolve stopped services' ports without probing the host or starting containers."""
    requested_ports: list[tuple[str, int, str | None]] = []
    invalid_ports: list[tuple[str, str, str | None, str]] = []
    for service_name, service_config in selected_services.items():
        if service_name in running_containers:
            continue

        for port_entry in service_config.get("ports") or []:
            try:
                port_spec = _parse_compose_port_spec(port_entry)
            except ServicePortRangeError:
                continue  # Compose validates ranges; preflight probes only individual ports.
            except ValueError:
                invalid_ports.append((service_name, str(port_entry), None, str(port_entry)))
                continue
            if port_spec.env_var:
                resolved_value = env.get(port_spec.env_var)
                if resolved_value and not resolved_value.isdigit():
                    invalid_ports.append(
                        (service_name, str(port_entry), port_spec.env_var, resolved_value)
                    )
                    continue
            host_port, _, env_var = _resolve_host_port(
                port_spec=port_spec,
                service_name=service_name,
                container_port=int(port_spec.container_port),
                env=env,
                running_containers={},
            )

            if host_port is not None:
                requested_ports.append((service_name, host_port, env_var))
    return invalid_ports, requested_ports


def _expand_requested_services(
    discovery: ServiceDiscovery,
    service_names: list[str],
    compose_file: Path,
) -> list[ServiceDefinition]:
    """Resolve explicit or rendered default targets before partitioning execution modes."""
    discovered_services = dict(discovery.discover())
    inline_services = inline_service_definitions(_load_project_config(Path.cwd()))
    discovered_services.update({service.name: service for service in inline_services})
    compose_services = _load_compose_services(compose_file)
    all_services: dict[str, ServiceDefinition] = {}
    for name, config in compose_services.items():
        if not isinstance(config, dict):
            continue
        # Rendered dependencies include project overrides, which replace rather
        # than extend installed edges. Discovery supplies metadata, not extra
        # project members or setup companions.
        definition = discovered_services.get(name) or ServiceDefinition(name=name, description=name)
        all_services[name] = replace(definition, depends_on=list(config.get("depends_on") or []))
    if not service_names:
        service_names = _default_compose_service_names(
            compose_file, _load_enabled_service_names(Path.cwd())
        )
        # Compose owns the implicit selection. Installed optional services that
        # are absent from this project must not become native startup targets.
        all_services = {
            name: definition for name, definition in all_services.items() if name in service_names
        }
    unknown_services = [name for name in service_names if name not in all_services]
    uninstalled = sorted(
        set(unknown_services) & _load_enabled_service_names(Path.cwd()) - set(discovered_services)
    )
    if uninstalled:
        # A package stopped shipping the service, or was uninstalled, while
        # phlo.yaml still enables it: say so instead of suggesting a regenerate
        # that cannot bring it back.
        raise user_error(
            f"phlo.yaml enables {', '.join(uninstalled)}, which no installed package "
            "provides any more. Remove it, or install the package that provides it.",
            run=" && ".join(f"phlo services remove {name} --yes" for name in uninstalled),
            reason_code="service_not_installed",
        )
    if unknown_services:
        raise user_error(
            f"Unknown service name(s): {', '.join(unknown_services)}. "
            "Not present in generated Compose; check your service selection and "
            "regenerate it.",
            run="phlo services init --force",
            reason_code="unknown_service",
        )

    # Rendered dependencies already name the providers bound to each role.
    return ServiceManifestResolver.expand_dependencies(
        [all_services[name] for name in service_names],
        available_services=list(all_services.values()),
        bind_roles=False,
    )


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
    baked = _compose_provided_values(phlo_dir)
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
        document = yaml.safe_load((phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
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


def _generate_missing_secrets(
    phlo_dir: Path, compose_file: Path, discovery: ServiceDiscovery
) -> None:
    """Generate credentials a newer release added for the project's services.

    `phlo services init` generates every credential, but a project initialised
    by an earlier release lacks one that a service gained since, and an upgrade
    never rewrites the secrets file. Compose interpolates every service in the
    file, so this covers all of them, not only the ones being started.
    """
    from phlo.plugins.compose.query_auth import declare_project_user_secrets

    known = discovery.discover()
    services = [known[name] for name in load_compose_service_names(compose_file) if name in known]
    # Query users phlo.yaml adds later get their passwords here too.
    try:
        services = declare_project_user_secrets(services, _load_project_config(phlo_dir.parent))
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    path = env_secrets_path(phlo_dir)
    # A value set in any env layer is the project's choice and is kept. The
    # generated defaults layer is the exception: phlo rewrites it, and a value
    # there is a default an earlier release shipped (OPENMETADATA_PASSWORD=admin).
    defaults = env_defaults_path(phlo_dir)
    existing: dict[str, str] = {}
    for layer, values in project_env_layers(phlo_dir):
        if layer != defaults:
            existing.update({k: v for k, v in values.items() if v})
    existing.update({name: value for name, value in os.environ.items() if value})
    generated = missing_generated_secrets(services, existing)
    if not generated:
        return
    if is_managed(secrets_form(phlo_dir)):
        written = update_project_secrets(phlo_dir, generated)
        click.echo(
            f"Generated {', '.join(sorted(generated))} in {_project_relative(phlo_dir, written)}"
        )
        return
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    appended: list[str] = []
    for name, value in generated.items():
        # An empty assignment is replaced in place; anything else is appended.
        text, count = re.subn(
            rf"^{re.escape(name)}=[ \t]*$",
            lambda _, line=f"{name}={value}": line,
            text,
            flags=re.M,
        )
        if not count:
            appended.append(f"{name}={value}")
    if appended:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n# Generated by phlo services start for credentials added in a newer release\n"
        text += "\n".join(appended) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
    click.echo(f"Generated {', '.join(sorted(generated))} in {_project_relative(phlo_dir, path)}")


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


def _bind_sources(volumes: object) -> list[str]:
    sources: list[str] = []
    items: list[Any] = volumes if isinstance(volumes, list) else []
    for volume in items:
        if isinstance(volume, str) and volume.startswith((".", "/")):
            sources.append(volume.split(":", 1)[0])
        elif isinstance(volume, dict):
            entry = cast("dict[str, Any]", volume)
            source = entry.get("source")
            if entry.get("type") == "bind" and isinstance(source, str):
                sources.append(source)
    return sources


def _create_bind_mount_sources(phlo_dir: Path) -> None:
    """Create missing bind-mount directories in the project before Compose does.

    The container engine creates a missing bind source as root, so a directory
    such as ``.phlo/nessie`` that phlo writes into later as the host user would
    be unwritable (#1542). Creating it here gives it the host user's ownership.
    Only paths inside the project are created.
    """
    root = phlo_dir.parent.resolve()
    files = [phlo_dir / "docker-compose.yml", *sorted((phlo_dir / "overrides").glob("*.yaml"))]
    for compose_file in files:
        try:
            document = yaml.safe_load(compose_file.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        services = document.get("services") if isinstance(document, dict) else None
        for service in (services or {}).values():
            if not isinstance(service, dict):
                continue
            for source in _bind_sources(service.get("volumes")):
                if "$" in source:
                    continue
                path = (phlo_dir / source).resolve()
                if path.is_relative_to(root) and not path.exists():
                    path.mkdir(parents=True, exist_ok=True)


def _repair_host_overrides(phlo_dir: Path, backend_name: str | None) -> None:
    """Give services a newer release added the host identity before they start.

    A project upgraded from an older release keeps the host overrides that
    release wrote, so a new service such as dagster-code would run without the
    host user and fail to read the 0600 secrets file.
    """
    from phlo.infrastructure.container_backend import project_container_host_identity
    from phlo.plugins.compose.artifacts import HOST_OVERRIDES, repair_host_overrides

    added = repair_host_overrides(
        phlo_dir, project_container_host_identity(cli_backend=backend_name)
    )
    if added:
        click.echo(
            f"Added the host user to {', '.join(added)} in "
            f"{_project_relative(phlo_dir, phlo_dir / HOST_OVERRIDES)}"
        )


def _resolve_start_environment(phlo_dir: Path, project_root: Path) -> str:
    """Resolve the effective environment for the startup preflight gate."""
    env = _load_environment(phlo_dir, _load_project_config(project_root))
    return env.get("PHLO_ENVIRONMENT", "dev").strip().lower() or "dev"


_ALLOW_UNREADY_PRODUCTION_ENV = "PHLO_ALLOW_UNREADY_PRODUCTION"


def _apply_compose_layers_opt_out(flag: bool) -> None:
    """Make ``--allow-compose-layers`` visible to every Compose call of this run."""
    if flag:
        from phlo.infrastructure.container_backend import ALLOW_COMPOSE_LAYERS_ENV

        os.environ[ALLOW_COMPOSE_LAYERS_ENV] = "true"


def _unready_production_allowed(plan: StartPreflightPlan, flag: bool) -> bool:
    """Return whether the user explicitly chose to start production with failed checks."""
    if flag:
        return True
    from phlo.security.production_preflight import load_effective_environment

    value = load_effective_environment(plan.phlo_dir, plan.project_root).get(
        _ALLOW_UNREADY_PRODUCTION_ENV, ""
    )
    return value.strip().lower() in ("1", "true", "yes", "on")


def _run_production_preflight(plan: StartPreflightPlan, *, allow_unready: bool = False) -> None:
    """Run the production readiness evaluator before any backend contact.

    A failed report refuses the start unless the user explicitly chose
    ``--allow-unready-production`` (or ``PHLO_ALLOW_UNREADY_PRODUCTION=true``):
    each failed check is then reported as a warning and the start proceeds.
    """
    # Reuse the discovery and human rendering owned by `phlo services preflight`.
    from phlo.cli.commands.services.preflight import (
        _render_report,
        discover_readiness_capabilities,
    )
    from phlo.security.production_preflight import (
        ProductionReadinessState,
        run_production_readiness,
    )

    discover_readiness_capabilities()
    report = run_production_readiness(
        plan=plan,
        project_root=plan.project_root,
        environment=plan.environment or "production",
    )

    _render_report(report)

    if report.passed:
        return
    failing = [
        check
        for check in report.checks
        if check.state in (ProductionReadinessState.FAILED, ProductionReadinessState.UNAVAILABLE)
    ]
    failed_ids = [check.id.value for check in failing]
    if not _unready_production_allowed(plan, allow_unready):
        raise click.ClickException(
            "production readiness failed; checks: "
            + ", ".join(failed_ids)
            + ". Pass --allow-unready-production to start anyway."
        )
    logger.warning(
        "production_start_unready_allowed",
        project_name=plan.project_name,
        failed_checks=failed_ids,
    )
    click.echo(
        "WARNING: starting production although the readiness checks failed "
        "(--allow-unready-production). Missing or unverified:",
        err=True,
    )
    for check in failing:
        click.echo(f"WARNING: {check.id.value}: {check.message}", err=True)


@click.command("start", help="Start Phlo infrastructure services.")
@click.option(
    "-d",
    "--detach/--no-detach",
    default=True,
    help="Run in background",
)
@click.option("--build", is_flag=True, help="Build images before starting")
@click.option(
    "--profile",
    multiple=True,
    help="Enable optional profiles (e.g., observability, api)",
)
@click.option(
    "--service",
    multiple=True,
    help=(
        "Start only specific service(s), e.g. --service postgres,minio "
        "or --service postgres --service minio."
    ),
)
@click.option(
    "--native",
    is_flag=True,
    help="Run services with a native dev command as subprocesses (e.g., phlo-api, Observatory)",
)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@click.option(
    "--observatory-dev",
    is_flag=True,
    help="Set up and start a loopback-only local Observatory, then wait for dashboard readiness.",
)
@click.option(
    "--allow-unready-production",
    is_flag=True,
    help=(
        "In production, start even though the readiness checks fail: each failed check is "
        "reported as a warning (also PHLO_ALLOW_UNREADY_PRODUCTION=true)."
    ),
)
@click.option(
    "--allow-compose-layers",
    is_flag=True,
    help=(
        "In production, use Compose override layers (overrides/compose.yaml) instead of "
        "refusing them; warns that readiness checks do not see them "
        "(also PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS=true)."
    ),
)
@click.option(
    "--ready-timeout",
    type=click.FloatRange(min=1),
    default=None,
    help=(
        "Seconds to wait for every started service to report ready (default 60, or 180 "
        "with Observatory). Raise it on slow hosts, such as a small container VM."
    ),
)
@json_option
@json_result(
    lambda **options: {
        "project": get_project_name(),
        "services": parse_service_args(options["service"]),
        "profiles": list(options["profile"]),
        "native": options["native"],
    }
)
@require_mutation_authorization("services.start")
def start_cmd(
    detach: bool,
    build: bool,
    profile: tuple[str, ...],
    service: tuple[str, ...],
    native: bool,
    backend_name: str | None,
    observatory_dev: bool = False,
    allow_unready_production: bool = False,
    allow_compose_layers: bool = False,
    ready_timeout: float | None = None,
):
    """Start Phlo infrastructure services.

    Examples:
        phlo services start
        phlo services start --build
        phlo services start --profile observability
        phlo services start --service postgres
        phlo services start --native
    """
    from phlo.cli.commands.services.preflight import prepare_observatory_start

    _apply_compose_layers_opt_out(allow_compose_layers)

    # A previous observation is not evidence about this startup attempt.
    (Path.cwd() / ".phlo" / "observatory-ready.json").unlink(missing_ok=True)
    service, observatory_urls = prepare_observatory_start(
        project=_load_project_config(Path.cwd()),
        opt_in=observatory_dev,
        native=native,
        profile=profile,
        service=service,
        detach=detach,
        backend_name=backend_name,
    )
    phlo_dir = ensure_phlo_dir()
    compose_file = phlo_dir / "docker-compose.yml"
    project_name = get_project_name()
    lifecycle_request_id = uuid4().hex
    # Refresh the staged uv lock metadata so image rebuilds consume the
    # project's current lockfile rather than an init-time copy.
    stage_uv_lock_metadata(Path.cwd(), phlo_dir)
    logger.info(
        "services_start_requested",
        project_name=project_name,
        detach=detach,
        build=build,
        native=native,
        profile_count=len(profile),
        service_args_count=len(service),
    )

    if not compose_file.exists():
        logger.error(
            "services_start_missing_compose_file",
            project_name=project_name,
            compose_file=str(compose_file),
        )
        raise missing_compose_file_error(compose_file.relative_to(Path.cwd()))

    _repair_host_overrides(phlo_dir, backend_name)
    _create_bind_mount_sources(phlo_dir)

    profile = validate_requested_profiles(profile)

    # Parse comma-separated services
    services_list = parse_service_args(service)

    # When --profile is specified without --service, target only profile services
    # This prevents restarting already-running core services
    services_list = _resolve_start_targets(profile, services_list, project_name)
    # A plain start also brings up the profile services the project enabled
    # (`phlo services init --profile`, `phlo services add`), not just Compose defaults.
    enabled_names = _load_enabled_service_names(Path.cwd())
    compose_profiles = profile or (
        () if services_list else _default_compose_profiles(compose_file, enabled_names)
    )

    if services_list:
        click.echo(f"Starting services: {', '.join(services_list)}...")
    elif native:
        click.echo(f"Starting {project_name} infrastructure (native dev services enabled)...")
    else:
        click.echo(f"Starting {project_name} infrastructure...")

    discovery = ServiceDiscovery()
    resolved_services = _resolve_start_dependencies(
        services_list, discovery, project_name, compose_file
    )
    if not resolved_services:
        click.echo("No services selected to start.")
        return

    _generate_missing_secrets(phlo_dir, compose_file, discovery)
    _preflight_required_env_vars(
        phlo_dir=phlo_dir,
        project_root=Path.cwd(),
        services=resolved_services,
    )

    environment = _resolve_start_environment(phlo_dir, Path.cwd())

    # If native dev services are enabled, start Docker services excluding native ones,
    # then start native processes for the excluded services.
    skip_docker_compose, docker_services_list, native_to_start = _plan_start_modes(
        native, project_name, resolved_services
    )
    native = bool(native_to_start)

    docker_service_names: list[str] = []
    if not skip_docker_compose:
        docker_service_names = docker_services_list or load_compose_service_names(compose_file)
        prepare_api_runtime_directories(phlo_dir, docker_service_names)
        _emit_service_lifecycle_events(
            "pre_start",
            docker_service_names,
            project_name=project_name,
            project_root=Path.cwd(),
            request_id=lifecycle_request_id,
            metadata={"native": False},
        )

    _preflight_start_plan(
        skip_docker_compose,
        phlo_dir,
        compose_file,
        project_name,
        resolved_services,
        backend_name,
        docker_service_names,
        environment,
        build,
        allow_unready_production,
    )

    def _stop_docker_services(service_names: set[str]) -> None:
        if not service_names:
            return
        stop_cmd = compose_base_cmd(
            phlo_dir=phlo_dir,
            project_name=project_name,
            profiles=compose_profiles,
            backend_name=backend_name,
        )
        stop_cmd.append("stop")
        stop_cmd.extend(sorted(service_names))
        run_command(stop_cmd, check=False, capture_output=False)

    if skip_docker_compose:
        result = subprocess.CompletedProcess(args=[], returncode=0)
    else:
        cmd = _build_start_command(
            phlo_dir,
            project_name,
            compose_profiles,
            backend_name,
            detach,
            build,
            # Activating an enabled service's profile must not start the rest of
            # that profile, so a plain start with profiles names its targets.
            docker_services_list if services_list or native or compose_profiles else [],
            no_deps=native,
        )

    try:
        if not skip_docker_compose:
            result = run_command(cmd, check=False, capture_output=False)
            if result.returncode != 0:
                logger.error(
                    "services_start_docker_failed",
                    project_name=project_name,
                    returncode=result.returncode,
                    service_count=len(docker_service_names),
                    service_names=docker_service_names,
                )
            else:
                logger.info(
                    "services_start_docker_completed",
                    project_name=project_name,
                    service_count=len(docker_service_names),
                    service_names=docker_service_names,
                )

        if result.returncode == 0:
            if native and _start_native_processes(
                native_to_start,
                project_name,
                lifecycle_request_id,
                skip_docker_compose,
                detach,
                _stop_docker_services,
            ):
                return

            _wait_and_report_start(
                skip_docker_compose,
                compose_file,
                docker_services_list,
                backend_name,
                project_name,
                lifecycle_request_id,
                native,
                readiness_timeout=ready_timeout
                or (180 if observatory_urls else READINESS_TIMEOUT_SECONDS),
            )
            from phlo.cli.commands.services.preflight import report_observatory_start

            report_observatory_start(
                phlo_dir,
                observatory_urls,
                backend_name,
                started_observatory="observatory" in docker_service_names,
            )
        else:
            _report_start_failure(
                docker_service_names,
                project_name,
                lifecycle_request_id,
                result,
                cmd,
                build,
                discovery,
                phlo_dir,
            )
    except FileNotFoundError:
        logger.error(
            "services_start_container_backend_not_found",
            project_name=project_name,
            exc_info=True,
        )
        raise click.ClickException(
            "container backend command not found. Install or configure the selected backend."
        ) from None
    except (subprocess.SubprocessError, OSError) as exc:
        logger.error(
            "services_start_unexpected_error",
            project_name=project_name,
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise click.ClickException(f"container compose failed unexpectedly: {exc}") from exc


def _resolve_start_dependencies(
    services_list: list[str], discovery: ServiceDiscovery, project_name: str, compose_file: Path
) -> list[ServiceDefinition]:
    """Expand targets, retaining the command's dependency error contract."""
    try:
        return _expand_requested_services(discovery, services_list, compose_file)
    except ValueError as exc:
        logger.warning(
            "services_start_dependency_resolution_failed",
            project_name=project_name,
            service_names=services_list,
            error=str(exc),
        )
        raise click.ClickException(str(exc)) from exc


def _build_start_command(
    phlo_dir: Path,
    project_name: str,
    profile: tuple[str, ...],
    backend_name: str | None,
    detach: bool,
    build: bool,
    docker_services_list: list[str],
    *,
    no_deps: bool = False,
) -> list[str]:
    """Construct Compose argv without contacting the backend."""
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile,
        backend_name=backend_name,
    )
    cmd.append("up")

    if detach:
        cmd.append("-d")

    if build:
        cmd.append("--build")

    if no_deps:
        # The complete selection is already expanded. Compose must not launch
        # a container for a dependency assigned to the native process manager.
        cmd.append("--no-deps")

    # Add specific services if specified
    if docker_services_list:
        cmd.extend(docker_services_list)
    logger.info(
        "services_start_docker_started",
        project_name=project_name,
        detach=detach,
        build=build,
        service_count=len(docker_services_list),
        service_names=docker_services_list,
    )
    return cmd


def _preflight_start_plan(
    skip_docker_compose: bool,
    phlo_dir: Path,
    compose_file: Path,
    project_name: str,
    resolved_services: list[ServiceDefinition],
    backend_name: str | None,
    docker_service_names: list[str],
    environment: str,
    build: bool,
    allow_unready_production: bool = False,
) -> None:
    if not skip_docker_compose:
        preflight_plan = build_start_preflight_plan(
            phlo_dir=phlo_dir,
            compose_file=compose_file,
            project_root=Path.cwd(),
            project_name=project_name,
            services=resolved_services,
            backend_name=backend_name,
            service_names=docker_service_names,
            environment=environment,
        )
        if environment == "production":
            _run_production_preflight(preflight_plan, allow_unready=allow_unready_production)
        require_container_backend(backend_name)
        _preflight_requested_host_ports(
            plan=preflight_plan,
        )
    elif build:
        logger.warning(
            "services_start_build_ignored_native_only",
            project_name=project_name,
        )
        click.echo("Warning: --build ignored when starting native-only services.", err=True)


def _report_start_failure(
    docker_service_names,
    project_name,
    lifecycle_request_id,
    result,
    cmd,
    build,
    discovery,
    phlo_dir,
):
    _emit_service_lifecycle_events(
        "post_start",
        docker_service_names,
        project_name=project_name,
        project_root=Path.cwd(),
        request_id=lifecycle_request_id,
        status="failure",
        metadata={"native": False, "returncode": result.returncode},
    )
    logger.error(
        "services_start_failed",
        project_name=project_name,
        returncode=result.returncode,
        service_count=len(docker_service_names),
        service_names=docker_service_names,
    )
    message = f"container compose failed (exit {result.returncode}): {' '.join(cmd)}"
    if build:
        # `--build` compiles the committed .phlo copies, which a shared
        # layout preserves across regeneration: a project initialised by
        # an earlier phlo keeps failing on a build input that has since
        # been fixed, so name it and the command that refreshes it.
        project_config = _load_project_config(Path.cwd())
        stale_inputs = stale_generated_build_inputs(
            discovery,
            phlo_dir,
            docker_service_names,
            user_overrides=_get_service_overrides(project_config),
            project_config=project_config,
        )
        if stale_inputs:
            logger.warning(
                "services_start_stale_build_inputs",
                project_name=project_name,
                generated_files=stale_inputs,
            )
            message += (
                "\nGenerated build inputs differ from the installed phlo templates: "
                f"{', '.join(stale_inputs)}. Refresh them with `phlo services init --force`."
            )
    raise click.ClickException(message)


def _wait_and_report_start(
    skip_docker_compose: bool,
    compose_file: Path,
    docker_services_list: list[str],
    backend_name: str | None,
    project_name: str,
    lifecycle_request_id: str,
    native: bool,
    *,
    readiness_timeout: float = READINESS_TIMEOUT_SECONDS,
) -> None:
    """Wait for runtime readiness before publishing success and post-start hooks."""
    started_services: list[str] = []
    if not skip_docker_compose:
        # A zero exit from `compose up` only confirms container
        # creation.  Success is withheld until the backend confirms
        # the runtime state required by each Compose service.
        compose_service_names = load_compose_service_names(compose_file)
        if docker_services_list:
            selected_services = [
                name for name in docker_services_list if name in compose_service_names
            ]
        else:
            selected_services = _default_compose_service_names(
                compose_file, _load_enabled_service_names(Path.cwd())
            )
        backend = select_project_container_backend(cli_backend=backend_name)
        started_services = _wait_for_services_ready(
            backend=backend,
            project_name=project_name,
            compose_file=compose_file,
            service_names=selected_services,
            timeout_seconds=readiness_timeout,
        )

    _emit_service_lifecycle_events(
        "post_start",
        started_services,
        project_name=project_name,
        project_root=Path.cwd(),
        request_id=lifecycle_request_id,
        status="success",
        metadata={"native": False},
    )
    _run_service_hooks(
        "post_start",
        started_services,
        project_name=project_name,
        project_root=Path.cwd(),
    )

    from phlo.runs import recorder

    # From here on, what the containers do is kept for `phlo logs --run`.
    recorder.ensure_running()

    click.echo("")
    click.echo("Phlo infrastructure started.")
    if started_services:
        click.echo(f"Services running: {', '.join(sorted(started_services))}")
    logger.info(
        "services_start_completed",
        project_name=project_name,
        started_count=len(started_services),
        started_services=sorted(started_services),
        native=native,
    )


def _report_native_start(
    project_name: str,
    native_to_start: list[ServiceDefinition],
    started: dict[str, dict],
    failed: list[str],
) -> None:
    logger.info(
        "services_start_native_completed",
        project_name=project_name,
        requested_count=len(native_to_start),
        started_count=len(started),
        failed_count=len(failed),
        service_names=[svc.name for svc in native_to_start],
    )
    click.echo("")
    if started:
        click.echo(f"Native services started: {', '.join(started)}")
    else:
        click.echo("No native services started.")
    if failed:
        click.echo(f"Native services failed: {', '.join(failed)}", err=True)
        raise click.ClickException(f"native services failed to start: {', '.join(failed)}")


def _watch_native_services(native_to_start: list[ServiceDefinition], project_root: Path) -> None:
    def _stop_and_exit(_signum=None, _frame=None) -> None:
        """Stop native services for this invocation and exit cleanly."""
        click.echo("\nStopping native services...")
        _stop_native_processes(project_root, [svc.name for svc in native_to_start])
        raise SystemExit(0)

    old_sigterm = signal.signal(signal.SIGTERM, _stop_and_exit)
    try:
        click.echo("Press Ctrl+C to stop native services...")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        _stop_and_exit()
    finally:
        signal.signal(signal.SIGTERM, old_sigterm)


def _run_native_startup(
    _interrupt_native_startup: Callable[..., None],
    start_native_services: Callable[[], Coroutine[Any, Any, tuple[dict[str, dict], list[str]]]],
    _current_invocation_state: Callable[[], dict[str, dict]],
    invocation_started_names: set[str],
    project_root: Path,
    project_name: str,
    dev_manager: NativeProcessManager,
) -> tuple[dict[str, dict], list[str]]:
    """Restore signal handling and clean only this invocation after interrupted startup."""
    old_sigterm = signal.signal(signal.SIGTERM, _interrupt_native_startup)
    try:
        started, failed = asyncio.run(start_native_services())
    except (KeyboardInterrupt, SystemExit):
        current_state = _current_invocation_state()
        tracked_names = invocation_started_names | set(current_state)
        if current_state:
            persisted_state = _load_native_state(project_root)
            persisted_state.update(current_state)
            _save_native_state(project_root, persisted_state)
        logger.warning(
            "services_start_native_interrupted",
            project_name=project_name,
            started_service_names=sorted(tracked_names),
        )
        try:
            asyncio.run(dev_manager.stop_all())
        except BaseException:
            logger.exception(
                "services_start_native_interrupt_cleanup_failed",
                project_name=project_name,
            )
        finally:
            _stop_native_processes(project_root, sorted(tracked_names))
            # Fallback cleanup kills by PID; reap the manager's handles and close logs.
            for name in tracked_names:
                native_process = dev_manager.get_process(name)
                if native_process is not None and not native_process.is_running:
                    native_process.process.wait()
                    native_process.close_log_file()
        raise click.ClickException(
            "Native startup interrupted; current invocation services were stopped."
        ) from None
    finally:
        signal.signal(signal.SIGTERM, old_sigterm)
    return started, failed


def _plan_start_modes(
    native: bool,
    project_name: str,
    resolved_services: list[ServiceDefinition],
) -> tuple[bool, list[str], list[ServiceDefinition]]:
    """Partition the complete ordered selection without rediscovery or re-expansion."""
    native_service_names: set[str] = set()
    if native:
        from phlo.plugins.compose.native import NativeProcessManager

        project_root = Path.cwd()
        dev_manager = NativeProcessManager(
            project_root, log_dir=project_root / ".phlo" / "native-logs"
        )

        for svc in resolved_services:
            if dev_manager.can_run_dev(svc):
                native_service_names.add(svc.name)
        logger.info(
            "services_start_native_capabilities_resolved",
            project_name=project_name,
            native_capable_count=len(native_service_names),
        )

        if not native_service_names:
            logger.warning(
                "services_start_native_unavailable",
                project_name=project_name,
            )
            click.echo("Warning: No services support native mode; starting Docker only.", err=True)
            native = False

    native_to_start = [
        service for service in resolved_services if service.name in native_service_names
    ]
    docker_services_list = [
        service.name for service in resolved_services if service.name not in native_service_names
    ]
    # Empty Compose targets mean "start the whole stack", not "start nothing".
    skip_docker_compose = bool(native_to_start and not docker_services_list)
    logger.info(
        "services_start_execution_mode_resolved",
        project_name=project_name,
        skip_docker_compose=skip_docker_compose,
        docker_service_count=len(docker_services_list),
        docker_service_names=docker_services_list,
        native=native,
    )
    return skip_docker_compose, docker_services_list, native_to_start


def _resolve_start_targets(
    profile: tuple[str, ...], services_list: list[str], project_name: str
) -> list[str]:
    # When --profile is specified without --service, target only profile services
    # This prevents restarting already-running core services
    if profile and not services_list:
        disabled_names = _load_disabled_service_names(Path.cwd())
        services_list = [
            name for name in get_profile_service_names(profile) if name not in disabled_names
        ]
        if not services_list:
            profile_list = ", ".join(profile)
            logger.warning(
                "services_start_profile_resolved_empty",
                project_name=project_name,
                profiles=profile_list,
            )
            raise click.UsageError(f"profile(s) resolve to no services: {profile_list}")
    logger.info(
        "services_start_targets_resolved",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
    )
    return services_list


def _start_native_processes(
    native_to_start: list[ServiceDefinition],
    project_name: str,
    lifecycle_request_id: str,
    skip_docker_compose: bool,
    detach: bool,
    _stop_docker_services: Callable[[set[str]], None],
) -> bool:
    """Start native processes; return whether native-only mode completes the command."""
    from phlo.plugins.compose.native import NativeProcessManager

    project_root = Path.cwd()
    dev_manager = NativeProcessManager(project_root, log_dir=project_root / ".phlo" / "native-logs")

    # Avoid port collisions by ensuring any previously-started Docker containers for the
    # target native services are stopped before launching subprocesses.
    if not skip_docker_compose and native_to_start:
        _stop_docker_services({svc.name for svc in native_to_start})

    # Avoid port collisions by stopping previously-started native processes for the
    # target services (do not stop unrelated native services).
    _stop_native_processes(project_root, [svc.name for svc in native_to_start])

    click.echo("")
    if native_to_start:
        click.echo(f"Starting native services: {', '.join(s.name for s in native_to_start)}...")
    else:
        click.echo("No native services to start.")

    async def start_native_services():
        return await _launch_native_services(
            native_to_start,
            project_root,
            project_name,
            lifecycle_request_id,
            dev_manager,
            invocation_started_names,
        )

    started: dict[str, dict] = {}
    invocation_started_names: set[str] = set()

    def _current_invocation_state() -> dict[str, dict]:
        return _snapshot_native_processes(native_to_start, project_root, dev_manager)

    def _interrupt_native_startup(_signum, _frame) -> None:
        """Turn SIGTERM during native startup into recoverable cleanup."""
        raise KeyboardInterrupt

    started, failed = _run_native_startup(
        _interrupt_native_startup,
        start_native_services,
        _current_invocation_state,
        invocation_started_names,
        project_root,
        project_name,
        dev_manager,
    )
    _report_native_start(project_name, native_to_start, started, failed)
    _run_service_hooks(
        "post_start", list(started), project_name=project_name, project_root=project_root
    )

    if skip_docker_compose:
        if detach or not native_to_start:
            return True

        _watch_native_services(native_to_start, project_root)
        return True
    return False


async def _launch_native_services(
    native_to_start: list[ServiceDefinition],
    project_root: Path,
    project_name: str,
    lifecycle_request_id: str,
    dev_manager: NativeProcessManager,
    invocation_started_names: set[str],
) -> tuple[dict[str, dict], list[str]]:
    """Start selected native services, returning their successful and failed names."""
    started: dict[str, dict] = {}
    failed: list[str] = []
    state = _load_native_state(project_root)
    env_overrides = {
        **_load_native_env_overrides(project_root),
        "PHLO_PROJECT_PATH": str(project_root),
        "ENV_FILE_PATH": str(env_defaults_path(project_root / ".phlo")),
    }
    service_environment = _native_service_environment(project_root)
    for svc in native_to_start:
        _emit_service_lifecycle_events(
            "pre_start",
            [svc.name],
            project_name=project_name,
            project_root=project_root,
            request_id=lifecycle_request_id,
            metadata={"native": True},
        )
        click.echo(f"  Starting {svc.name}...")
        process = await dev_manager.start_service(
            svc, env_overrides={**env_overrides, **service_environment.get(svc.name, {})}
        )
        if process and process.is_running:
            click.echo(f"    ✓ {svc.name} started (pid {process.pid})")
            started[svc.name] = {
                "pid": process.pid,
                "started_at": time.time(),
                "log": str(project_root / ".phlo" / "native-logs" / f"{svc.name}.log"),
            }
            invocation_started_names.add(svc.name)
            state.update({svc.name: started[svc.name]})
            _save_native_state(project_root, state)
            _emit_service_lifecycle_events(
                "post_start",
                [svc.name],
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="success",
                metadata={"native": True, "pid": process.pid},
            )
        else:
            failed.append(svc.name)
            click.echo(f"    ✗ {svc.name} failed to start", err=True)
            _emit_service_lifecycle_events(
                "post_start",
                [svc.name],
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="failure",
                metadata={"native": True},
            )
    return started, failed


def _snapshot_native_processes(
    native_to_start: list[ServiceDefinition],
    project_root: Path,
    dev_manager: NativeProcessManager,
) -> dict[str, dict]:
    """Snapshot only live processes owned by this native start invocation."""
    current: dict[str, dict] = {}
    for service_definition in native_to_start:
        native_process = dev_manager.get_process(service_definition.name)
        if native_process is None or not native_process.is_running:
            continue
        current[service_definition.name] = {
            "pid": native_process.pid,
            "started_at": time.time(),
            "log": str(project_root / ".phlo" / "native-logs" / f"{service_definition.name}.log"),
        }
    return current
