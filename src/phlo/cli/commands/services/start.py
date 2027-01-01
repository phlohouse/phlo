"""Start command for the project's services.

Builds a preflight plan (requested services, profiles, host ports, required
env) and fails before touching the container backend if anything is missing.
Supports compose-backed and native subprocess modes; starting is a mutation
and requires authorization via services.start.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from time import monotonic as _readiness_monotonic
from time import sleep as _readiness_sleep
from typing import Any, cast
from uuid import uuid4

import click
import yaml

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services import processes
from phlo.cli.commands.services.common import (
    compose_failure,
    default_compose_profiles,
    default_compose_service_names,
    load_compose_service_names,
    load_compose_services,
    load_enabled_service_names,
    load_service_state_names,
    parse_service_args,
    service_names,
    validate_requested_profiles,
)
from phlo.cli.commands.services.planner import StartPreflightPlan, build_start_preflight_plan
from phlo.cli.commands.services.ports import (
    _is_host_port_available,
    _load_environment,
    _requested_host_ports,
)
from phlo.cli.commands.services.processes import _load_project_config, _start_native_processes
from phlo.cli.commands.services.required_env import _preflight_required_env_vars, _project_relative
from phlo.cli.commands.services.running import running_services
from phlo.cli.commands.services.tool_use import titles_of
from phlo.cli.commands.services.utils import (
    _emit_service_lifecycle_events,
    _get_env_overrides,
    _get_service_overrides,
    _run_service_hooks,
    ensure_phlo_dir,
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
from phlo.config.project import runs_without_containers
from phlo.config.project_secrets import (
    is_managed,
    project_env_layers,
    recording_changes,
    secrets_form,
    update_project_secrets,
)
from phlo.hostjobs import steps
from phlo.logging import get_logger
from phlo.plugins.compose.beside_processes import never_in_container
from phlo.plugins.compose.env import missing_generated_secrets, update_env_settings
from phlo.plugins.compose.git_source import git_source_env
from phlo.plugins.compose.native import forget_stopped, stopped_processes
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.project_layout import refuse_old_layout
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

READINESS_TIMEOUT_SECONDS = 60
READINESS_POLL_SECONDS = 1


def _declared_healthcheck_services(compose_file: Path, service_names: list[str]) -> set[str]:
    """Return selected services that declare a Compose healthcheck.

    Readiness is deliberately driven by the generated Compose contract rather
    than a backend-specific convention.  ``healthcheck: {disable: true}`` is
    an explicit opt-out and uses the stable-running-state condition instead.
    """
    services = load_compose_services(compose_file)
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
    services = load_compose_services(compose_file)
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


def _is_ready(entries: list[ServiceStatus], *, is_job: bool, has_healthcheck: bool) -> bool:
    """Whether every container of a service meets its declared readiness."""
    if is_job:
        ready = [entry.state == "exited" and entry.exit_code == 0 for entry in entries]
    else:
        ready = [
            entry.state == "running"
            # An image can have a check of its own, which Compose does not declare.
            and (entry.health == "healthy" or not (has_healthcheck or entry.health))
            for entry in entries
        ]
    return bool(ready) and all(ready)


def _not_ready_in_time(
    project_name: str,
    timeout_seconds: float,
    waiting: list[str],
    statuses: list[ServiceStatus],
) -> click.ClickException:
    """Name the services that are not ready, and only those."""
    rendered = _format_service_statuses(waiting, statuses)
    longer = max(600, 2 * timeout_seconds)
    logger.error(
        "services_start_readiness_timeout",
        project_name=project_name,
        timeout_seconds=timeout_seconds,
        services=rendered,
    )
    return user_error(
        f"services did not become ready within {timeout_seconds:g}s: {rendered}. "
        "Containers were left running for inspection; "
        "`phlo services logs <service>` shows why a service is not ready. "
        f"On a slow machine, allow longer with `phlo services start --ready-timeout {longer:g}`.",
        run="phlo services list",
        reason_code="services_not_ready",
    )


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
    waiting = service_names
    ready: set[str] = set()
    has_observation = False
    steps.step("Wait until they answer")
    while True:
        # Do not replace the last observed state with a no-budget inspection
        # after polling has already reached the readiness deadline.
        if has_observation and _readiness_monotonic() >= deadline:
            raise _not_ready_in_time(project_name, timeout_seconds, waiting, latest)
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
        waiting = [
            service
            for service in service_names
            if not _is_ready(
                by_service.get(service, []),
                is_job=service in completed_successfully_services,
                has_healthcheck=service in healthcheck_services,
            )
        ]
        for name in sorted(set(service_names) - set(waiting) - ready):
            job = name in completed_successfully_services
            steps.service(name, "finished" if job else "ready")
        ready = set(service_names) - set(waiting)
        if waiting:
            steps.part(f"Waiting for {', '.join(sorted(waiting))}")
        if not waiting:
            return sorted(service_names)
        if _readiness_monotonic() >= deadline:
            raise _not_ready_in_time(project_name, timeout_seconds, waiting, latest)
        _readiness_sleep(poll_seconds)


def _load_disabled_service_names(project_root: Path) -> set[str]:
    """Load disabled service names from project config, tolerating missing/bad files."""
    return load_service_state_names(project_root)[1]


def _preflight_requested_host_ports(
    *,
    plan: StartPreflightPlan,
) -> None:
    """Fail early when requested stopped services would collide with local host ports."""
    try:
        compose_config = load_yaml(plan.compose_file.read_text()) or {}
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
    by_port: dict[int, list[tuple[str, str | None]]] = {}
    for service_name, port, env_var in requested_ports:
        if port:
            by_port.setdefault(port, []).append((service_name, env_var))
    duplicate_ports = {port: entries for port, entries in by_port.items() if len(entries) > 1}
    conflicts = [
        entry for entry in requested_ports if entry[1] and not _is_host_port_available(entry[1])
    ]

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
            f"{rendered}. Set a numeric TCP port under env: in phlo.yaml."
        )

    if duplicate_ports:
        rendered = ", ".join(
            f"{port} ("
            + ", ".join(
                f"{service}" + (f" [{env_var}]" if env_var else "") for service, env_var in entries
            )
            + ")"
            for port, entries in sorted(duplicate_ports.items())
        )
        logger.warning(
            "services_start_duplicate_host_ports",
            project_name=plan.project_name,
            duplicates=rendered,
        )
        raise click.ClickException(
            "multiple services configured for the same host port before starting: "
            f"{rendered}. Give each service its own port under env: in phlo.yaml."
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


def _expand_requested_services(
    discovery: ServiceDiscovery,
    service_names: list[str],
    compose_file: Path,
) -> list[ServiceDefinition]:
    """Resolve explicit or rendered default targets before partitioning execution modes."""
    discovered_services = dict(discovery.discover())
    inline_services = inline_service_definitions(_load_project_config(Path.cwd()))
    discovered_services.update({service.name: service for service in inline_services})
    compose_services = load_compose_services(compose_file)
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
        service_names = default_compose_service_names(
            compose_file, load_enabled_service_names(Path.cwd())
        )
        # Compose owns the implicit selection. Installed optional services that
        # are absent from this project must not become native startup targets.
        all_services = {
            name: definition for name, definition in all_services.items() if name in service_names
        }
    unknown_services = [name for name in service_names if name not in all_services]
    uninstalled = sorted(
        set(unknown_services) & load_enabled_service_names(Path.cwd()) - set(discovered_services)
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
        show.fact(
            "Credentials",
            f"made {', '.join(sorted(generated))} in {_project_relative(phlo_dir, written)}",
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
            flags=re.MULTILINE,
        )
        if not count:
            appended.append(f"{name}={value}")
    if appended:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n# Generated by phlo services start for credentials added in a newer release\n"
        text += "\n".join(appended) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with recording_changes(phlo_dir):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
    show.fact(
        "Credentials",
        f"made {', '.join(sorted(generated))} in {_project_relative(phlo_dir, path)}",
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
            document = load_yaml(compose_file.read_text(encoding="utf-8")) or {}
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
        show.detail(
            f"Added the host user to {', '.join(added)} in "
            f"{_project_relative(phlo_dir, phlo_dir / HOST_OVERRIDES)}"
        )


def _update_generated_settings(
    phlo_dir: Path, project_root: Path, compose_file: Path, discovery: ServiceDiscovery
) -> None:
    """Pass changed ``env:`` settings of phlo.yaml, and a newer phlo, on to Compose.

    Compose reads the generated defaults, which only ``phlo services init`` writes in full.
    Without this a changed port would pass the checks here and not reach the containers.
    """
    defaults = env_defaults_path(phlo_dir)
    if not defaults.exists():
        return
    secret = {
        name
        for service in discovery.discover().values()
        for name, setting in service.env_vars.items()
        if isinstance(setting, dict) and setting.get("secret", False)
    }
    settings = {**git_source_env(), **_get_env_overrides(_load_project_config(project_root))}
    text, changed = update_env_settings(
        defaults.read_text(encoding="utf-8"),
        {name: value for name, value in settings.items() if name not in secret},
        compose_file.read_text(encoding="utf-8"),
    )
    if changed:
        defaults.write_text(text, encoding="utf-8")
        show.detail(f"Updated {', '.join(changed)} in {_project_relative(phlo_dir, defaults)}")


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

    if show.verbose() or show.current() is None:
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
            + ". Pass --allow-unready-production to start anyway.\n"
            + "\n".join(f"{check.id.value}: {check.message}" for check in failing)
        )
    logger.warning(
        "production_start_unready_allowed",
        project_name=plan.project_name,
        failed_checks=failed_ids,
    )
    show.warning(
        "Starting production although the readiness checks failed "
        "(--allow-unready-production). Missing or unverified:\n"
        + "\n".join(f"{check.id.value}: {check.message}" for check in failing)
    )


@click.command("start", help="Start the project's services.")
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
@service_names(
    "Start only specific service(s), e.g. --service postgres,minio "
    "or --service postgres --service minio."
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
        "with Observatory; 180 for each one that runs without a container). Raise it on slow hosts, such as a small container VM."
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
@show.while_working(lambda **given: _what_starts(**given))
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
    """Start the project's services.

    Examples:
        phlo services start
        phlo services start --build
        phlo services start --profile observability
        phlo services start postgres
        phlo services start --native
    """
    from phlo.cli.commands.services.preflight import prepare_observatory_start

    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        names = parse_service_args(service)
        containerless.refuse_options(
            names, {"--build": build, "--profile": profile, "--backend": backend_name}
        )
        containerless.start(names, detach=detach, timeout=ready_timeout, build=build)
        _say_started(names, containerless.running(Path.cwd()))
        return
    refuse_old_layout(Path.cwd())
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
    enabled_names = load_enabled_service_names(Path.cwd())
    compose_profiles = profile or (
        () if services_list else default_compose_profiles(compose_file, enabled_names)
    )

    discovery = ServiceDiscovery()
    resolved_services = _resolve_start_dependencies(
        services_list, discovery, project_name, compose_file
    )
    if not resolved_services:
        show.line("No services selected to start.")
        return

    _update_generated_settings(phlo_dir, Path.cwd(), compose_file, discovery)
    _generate_missing_secrets(phlo_dir, compose_file, discovery)
    _preflight_required_env_vars(
        phlo_dir=phlo_dir,
        project_root=Path.cwd(),
        services=resolved_services,
    )

    environment = _resolve_start_environment(phlo_dir, Path.cwd())
    resolved_services, as_processes = _beside_processes(services_list, resolved_services)

    # If native dev services are enabled, start Docker services excluding native ones,
    # then start native processes for the excluded services.
    skip_docker_compose, docker_services_list, native_to_start = _plan_start_modes(
        native, project_name, resolved_services, as_processes
    )
    native = bool(native_to_start)
    _forget_stopped(services_list, native_to_start)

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
            # Nor may a container start for what runs as a process already.
            no_deps=native or bool(services_list and processes.running(Path.cwd())),
        )

    from phlo.runs.recorder import Asked

    try:
        if not skip_docker_compose:
            # A start replaces the containers whose configuration changed.
            steps.step("Start the services")
            with Asked("start", docker_service_names):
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
            if native:
                from phlo.cli.commands.helper import start_with_services

                # Before the processes: the helper is there also when one of them fails.
                start_with_services(Path.cwd(), {service.name for service in native_to_start})
            if native and _start_native_processes(
                native_to_start,
                project_name,
                lifecycle_request_id,
                skip_docker_compose,
                detach,
                _stop_docker_services,
                ready_timeout=ready_timeout,
            ):
                _say_started(
                    services_list if service or profile else [], processes.running(Path.cwd())
                )
                return

            started = _wait_and_report_start(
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
            # An engine that does not list what runs still said that these are ready.
            _say_started(
                services_list if service or profile else [],
                running_services(phlo_dir, project_name) or started,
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
        show.warning("--build ignored when starting native-only services.")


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
    message = compose_failure("start the services", cmd, result.returncode)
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
) -> list[str]:
    """Wait until the containers are ready, run the post-start hooks, and name what started."""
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
            selected_services = default_compose_service_names(
                compose_file, load_enabled_service_names(Path.cwd())
            )
        backend = select_project_container_backend(cli_backend=backend_name)
        try:
            started_services = _wait_for_services_ready(
                backend=backend,
                project_name=project_name,
                compose_file=compose_file,
                service_names=selected_services,
                timeout_seconds=readiness_timeout,
            )
        except click.ClickException:
            # The others keep running, and what looks after them helps to find what is wrong.
            _start_beside(selected_services)
            raise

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

    _start_beside(started_services)

    logger.info(
        "services_start_completed",
        project_name=project_name,
        started_count=len(started_services),
        started_services=sorted(started_services),
        native=native,
    )
    return started_services


def _start_beside(services: list[str]) -> None:
    """Start what phlo itself runs on this machine beside the services."""
    from phlo.cli.commands.helper import start_with_services
    from phlo.runs import recorder

    # From here on, what the containers do is kept for `phlo logs --run`.
    recorder.ensure_running()
    # Observatory asks it for what only this machine can do.
    start_with_services(Path.cwd(), services)


def _beside_processes(
    names: list[str], services: list[ServiceDefinition]
) -> tuple[list[ServiceDefinition], set[str]]:
    """What starts for ``names`` in a project that runs some of its services as processes.

    A service that is a process here stays one, and one that is only needed and runs is left
    alone. Returns what to start, and which of that are processes. Without names it is all as
    asked for.
    """
    always = {service.name for service in services if never_in_container(service)}
    if not names:
        return services, always
    root = Path.cwd()
    up, own = set(processes.running(root)), set(processes.own(root)) | always
    known = {service.name: service for service in services}
    needed, waiting = set[str](), [name for name in names if name in known]
    while waiting:
        name = waiting.pop()
        if name not in needed:
            needed.add(name)
            waiting.extend(need for need in known[name].depends_on if need in known.keys() - up)

    def prepares_a_process(service: ServiceDefinition) -> bool:
        """It cannot reach one from a container, and what a process needs is there already."""
        return not own.isdisjoint(service.depends_on) or any(
            service.name in known[name].depends_on for name in own & known.keys()
        )

    chosen = [
        service
        for service in services
        if service.name in needed or (service.name not in up and not prepares_a_process(service))
    ]
    return chosen, {service.name for service in chosen} & own


def _forget_stopped(names: list[str], native: list[ServiceDefinition]) -> None:
    """What starts in a container is no process that someone stopped any more.

    The processes among them forget it themselves, once they run.
    """
    root = Path.cwd()
    waiting = {service.name for service in native}
    gone = {name for name in stopped_processes(root) if name not in waiting}
    if gone := gone.intersection(names) if names else gone:
        forget_stopped(root, gone)


def _needed_in_containers(services: list[ServiceDefinition], native: set[str]) -> set[str]:
    """Those of ``native`` that a container needs, which looks for them on the containers' network."""
    needed: set[str] = set()
    waiting = [service for service in services if service.name not in native]
    known = {service.name: service for service in services}
    while waiting:
        for name in native.intersection(waiting.pop().depends_on) - needed:
            needed.add(name)
            waiting.append(known[name])
    return needed


def _plan_start_modes(
    native: bool,
    project_name: str,
    resolved_services: list[ServiceDefinition],
    as_processes: Collection[str] = (),
) -> tuple[bool, list[str], list[ServiceDefinition]]:
    """Partition the complete ordered selection without rediscovery or re-expansion.

    ``as_processes`` are processes also without ``--native``, because they were before.
    """
    native_service_names: set[str] = set(as_processes)
    if native:
        from phlo.plugins.compose.native import NativeProcessManager

        project_root = Path.cwd()
        dev_manager = NativeProcessManager(
            project_root, log_dir=project_root / ".phlo" / "native-logs"
        )

        for svc in resolved_services:
            if dev_manager.can_run_dev(svc):
                native_service_names.add(svc.name)
        native_service_names -= _needed_in_containers(resolved_services, native_service_names)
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
            show.warning("No service of this project can run as a process, so all start in Docker.")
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


def _what_starts(
    *, detach: bool, service: tuple[str, ...], profile: tuple[str, ...], **_: object
) -> str | None:
    """What the command says above its steps, or None where its services write to the terminal."""
    if not detach and not runs_without_containers(Path.cwd()):
        return None
    names = [*titles_of(parse_service_args(service)), *profile]
    return f"Starting {show.names(names)}" if names else "Starting the project's services"


def _say_started(names: list[str], running: list[str]) -> None:
    """The result of a start: what runs now, and what someone does next."""
    if not running and not names:
        show.attention(
            "This project has no services to start",
            next=[("phlo services add observatory", "add the web app")],
        )
        return
    asked = show.names(titles_of(names))
    title = (
        f"{asked} {'are' if len(names) > 1 else 'is'} running"
        if names
        else "The project's services are running"
    )
    show.done(
        title,
        {"Services": ", ".join(sorted(running)) if not names else None},
        next=[
            ("phlo services status", "see how each one is"),
            ("phlo services stop", "stop them again"),
        ],
    )
