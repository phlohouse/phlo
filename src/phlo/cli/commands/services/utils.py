"""Shared utilities for services commands.

Holds the phlo.yaml project template, native-process state tracking, and
compose/config plumbing shared across the services command group.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import click
import yaml

from phlo.application.access_policies import check_access_policies
from phlo.cli import show
from phlo.cli.infrastructure.command import run_command
from phlo.cli.infrastructure.container_backend import (
    ContainerRuntimeUnavailable,
    select_project_container_backend,
)
from phlo.cli.infrastructure.secure_files import write_sensitive_file
from phlo.cli.output import (
    missing_compose_file_error,
    missing_phlo_project_error,
    no_containers_error,
    user_error,
)
from phlo.config.env import resolve_project_root
from phlo.config.layout import (
    POLICIES_FILE,
    ROLES_FILE,
    env_defaults_path,
    env_secrets_path,
)
from phlo.config.process import get_process_settings
from phlo.config.project import (
    get_enabled_disabled_service_names as get_enabled_disabled_service_names,
)
from phlo.config.project import load_project_model, runs_without_containers
from phlo.config.project_file import read_project_document
from phlo.config.project_secrets import project_env_layers
from phlo.config.query_auth import QUERY_AUTH_ENV, project_query_auth_enabled
from phlo.config.tls import TLS_ENABLED_ENV, project_tls_enabled
from phlo.config_schema import KERNEL_NETWORK_MODES
from phlo.hooks.emitters import ServiceLifecycleEventContext
from phlo.hooks.events import HookCorrelation
from phlo.infrastructure.containers import resolve_container_name as _resolve_container_name
from phlo.infrastructure.sign_in import (
    LOCAL_IDP_INTERNAL_URL,
    LOCAL_SIGN_IN_CLIENT_ID,
    authentication_env,
    local_sign_in_issuer,
)
from phlo.logging import get_logger
from phlo.plugins.compose.backup import apply_backup_overlays
from phlo.plugins.compose.generator import UV_LOCK_METADATA_FILES
from phlo.plugins.compose.git_source import git_source_env
from phlo.plugins.compose.limits import ContainerLimits
from phlo.plugins.compose.native import native_state_path, read_native_state
from phlo.plugins.compose.runtime_dirs import GIT_DIR, NOTEBOOK_GIT_ENV, prepare_runtime_directories
from phlo.plugins.compose.service_files import ServiceFilePlan, prepare_service_files
from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.services import ServiceDiscovery, disabled_with_dependents
from phlo.rbac.starting_rules import starting_rules
from phlo.security.access_policy import AccessPolicies, unlisted_query_readers
from phlo.utils import dedupe_preserve_order
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

PHLO_CONFIG_FILE = "phlo.yaml"

UV_LOCKED_ENV_VAR = "PHLO_UV_LOCKED"


def project_settings(root: Path) -> dict:
    """The project's settings, or an error for its user that names the file to mend."""
    try:
        return read_project_document(root)
    except yaml.YAMLError as exc:
        raise user_error("invalid phlo.yaml", details={"Project": root, "Error": exc}) from exc


def get_phlo_dir() -> Path:
    """Get the .phlo directory path in current project."""
    return Path.cwd() / ".phlo"


def ensure_phlo_dir() -> Path:
    """Ensure .phlo directory exists with required files."""
    phlo_dir = get_phlo_dir()

    if not phlo_dir.exists():
        raise missing_phlo_project_error()

    return phlo_dir


def ensure_compose_project() -> Path:
    """Ensure generated service configuration exists before compose-backed commands run."""
    compose_file = get_phlo_dir() / "docker-compose.yml"
    if not compose_file.exists() and runs_without_containers(Path.cwd()):
        raise no_containers_error()
    if not compose_file.exists():
        # A phlo.yaml that cannot be read also looks like a project with containers.
        load_project_model(Path.cwd())
    phlo_dir = ensure_phlo_dir()
    env_file = env_defaults_path(phlo_dir)

    if not compose_file.exists():
        raise missing_compose_file_error(".phlo/docker-compose.yml")
    if not env_file.exists():
        raise user_error(
            "phlo services have not been initialized",
            missing=str(env_file),
            run="phlo services init",
        )
    return phlo_dir


def prepare_api_runtime_directories(phlo_dir: Path, service_names: Iterable[str]) -> None:
    """Create default writable binds before Docker can create them as root."""
    try:
        prepare_runtime_directories(phlo_dir, service_names)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


def is_uv_managed(project_root: Path) -> bool:
    """Whether the project's packages come from its own uv lockfile."""
    return all((project_root / name).is_file() for name in UV_LOCK_METADATA_FILES)


def stage_uv_lock_metadata(project_root: Path, phlo_dir: Path) -> bool:
    """Stage the project's uv lock metadata into the generated build context.

    Generated service images build with ``.phlo`` as the Docker build context,
    so the root ``pyproject.toml``/``uv.lock`` consumed by lock-aware image
    builds are copied into it. Returns True when the project is uv-managed
    (both files present). Staging refreshes the copies on every
    ``phlo services init``/``start`` so an image rebuild consumes the project's
    current lockfile; a lockfile out of sync with its ``pyproject.toml`` fails
    the image build instead of silently resolving a fresh dependency graph.
    """
    if not is_uv_managed(project_root):
        return False
    phlo_dir.mkdir(parents=True, exist_ok=True)
    for name in UV_LOCK_METADATA_FILES:
        shutil.copy2(project_root / name, phlo_dir / name)
    return True


def apply_uv_lock_env_override(
    phlo_dir: Path, env_overrides: dict[str, object]
) -> dict[str, object]:
    """Flag generated service image builds as lock-aware for uv-managed projects.

    Stages lock metadata from the project root and sets ``PHLO_UV_LOCKED=true``
    unless the project already overrides that variable in phlo.yaml. With the
    flag set but no staged lockfile, the image build fails clearly rather than
    silently resolving an alternative dependency graph.
    """
    staged = stage_uv_lock_metadata(phlo_dir.parent, phlo_dir)
    if staged:
        env_overrides.setdefault(UV_LOCKED_ENV_VAR, "true")
    return {**git_source_env(), **env_overrides}


def stale_generated_build_inputs(
    discovery: ServiceDiscovery,
    phlo_dir: Path,
    service_names: list[str],
    *,
    user_overrides: dict | None = None,
    project_config: Mapping[str, object] | None = None,
) -> list[str]:
    """Return generated service files that differ from the installed templates.

    Generated images build from the copies under ``.phlo`` rather than from the
    templates the installed phlo ships, and a shared layout deliberately
    preserves those copies across ``phlo services init``. A project initialised
    by an earlier phlo therefore keeps building a stale Dockerfile, so the build
    failure names the difference and the command that refreshes it. Explicit
    project file overrides intentionally differ from templates and are excluded.
    The templates are the ones the project's settings select (``project_config``):
    with TLS on, the TLS variants that ``services init`` writes, so a hardened
    project that is up to date is not told to refresh.
    """
    discovered = discovery.discover()
    selected = [
        discovered[name]
        for name in service_names
        if name in discovered and discovered[name].source_path
    ]
    config = project_config or {}
    # The files `services init` writes for these settings: overlays, rendered
    # Dockerfiles and generated content included.
    try:
        selected = apply_backup_overlays(
            apply_project_tls(selected, config, phlo_dir, issue=False), config
        )
        plan = prepare_service_files(selected, phlo_dir, user_overrides=user_overrides)
    except (OSError, ValueError, click.ClickException):
        # This only explains a failed build; a project phlo cannot plan for
        # has a louder error on its next `services init`.
        return []
    stale: set[str] = set()
    for relative, (source, content) in plan.files.items():
        if relative in plan.overridden:
            continue
        dest_file = phlo_dir / relative
        expected = content if content is not None else source.read_bytes()
        if dest_file.is_file() and expected != dest_file.read_bytes():
            stale.add(relative)
    return sorted(stale)


def require_container_backend(backend_name: str | None = None) -> None:
    """Exit with helpful message if the selected container backend is unavailable."""
    try:
        backend = select_project_container_backend(cli_backend=backend_name)
    except (ValueError, ContainerRuntimeUnavailable) as exc:
        raise click.ClickException(str(exc)) from exc
    try:
        available, fix = backend.check_available()
    except subprocess.TimeoutExpired:
        raise user_error(
            f"{backend.name} availability check timed out",
            reason_code="container_backend_unavailable",
            run="phlo doctor",
        ) from None
    if available:
        return
    raise user_error(
        f"{backend.name} backend is not available",
        details=[fix] if fix else None,
        reason_code="container_backend_unavailable",
        run="phlo doctor",
    )


def resolve_phlo_package_dir(path: Path) -> Path | None:
    """Resolve a path to the `src/phlo` package directory (must contain `__init__.py`).

    Accepts either:
    - the package directory itself (`.../src/phlo`)
    - a repo root containing `src/phlo`
    - a `src/` directory containing `phlo/`
    """
    candidates = (path, path / "src" / "phlo", path / "phlo")
    return next(
        (c for c in candidates if c.is_dir() and (c / "__init__.py").is_file()),
        None,
    )


def relpath_from_phlo_dir(path: Path) -> str:
    """Return a `.phlo/`-relative path string for docker-compose volume mounts."""
    try:
        return str(os.path.relpath(path, Path.cwd() / ".phlo"))
    except ValueError:
        # On Windows, relpath can fail across drives
        return str(path)


def detect_phlo_source_path() -> str | None:
    """Detect phlo source path using multiple strategies.

    Tries in order:
    1. PHLO_DEV_SOURCE environment variable
    2. Common directory patterns relative to CWD
    3. Returns None if not found
    """
    # Strategy 1: Environment variable
    env_path = get_process_settings().phlo_dev_source
    if env_path and (resolved := resolve_phlo_package_dir(Path(env_path))):
        return relpath_from_phlo_dir(resolved)

    # Strategy 2: Common directory patterns
    candidates: list[Path] = []

    # Current working tree (handles running from the phlo repo itself)
    candidates.extend(
        [
            Path.cwd() / "src" / "phlo",
            Path.cwd(),
            Path.cwd() / "src",
        ]
    )

    # Sibling `phlo/` repo (common: `~/Developer/{phlo,project}`) - walk up a few levels.
    for parent in list(Path.cwd().parents)[:4]:
        candidates.append(parent / "phlo")

    for candidate in candidates:
        if resolved := resolve_phlo_package_dir(candidate):
            return relpath_from_phlo_dir(resolved)

    return None


def _get_env_overrides(config: dict) -> dict[str, object]:
    """Return the service environment override mapping from loaded configuration.

    ``tls: {enabled: true}`` contributes ``PHLO_TLS_ENABLED`` and
    ``query_auth: {enabled: true}`` contributes ``PHLO_QUERY_AUTH``, so generation
    and every client of the stack read one switch for each.
    """
    env_overrides = config.get("env", {})
    env_overrides = env_overrides if isinstance(env_overrides, dict) else {}
    if project_tls_enabled(config):
        env_overrides = {**env_overrides, TLS_ENABLED_ENV: "true"}
    if project_query_auth_enabled(config):
        env_overrides = {**env_overrides, QUERY_AUTH_ENV: "true"}
    return env_overrides


def _normalize_service_name_list(names: object) -> list[str]:
    """Normalize a service name list to unique lowercase names."""
    if not isinstance(names, list):
        return []

    normalized = [name.strip().lower() for name in names if isinstance(name, str) and name.strip()]
    return dedupe_preserve_order(normalized)


def normalize_services_enabled_disabled_config(
    config: dict[str, object],
) -> tuple[list[str], list[str]]:
    """Normalize services enabled/disabled lists and resolve contradictions.

    Rules:
        - Missing/non-list values become empty lists.
        - Service names are stripped, lowercased, deduplicated.
        - Deterministic ordering via sort.
        - If a name appears in both lists, disabled takes precedence.
    """
    services_config_value = config.get("services")
    if isinstance(services_config_value, dict):
        services_config = cast(dict[str, object], services_config_value)
    else:
        services_config = {}
        config["services"] = services_config

    enabled_names = _normalize_service_name_list(services_config.get("enabled"))
    disabled_names = _normalize_service_name_list(services_config.get("disabled"))
    conflicted_names = set(enabled_names).intersection(disabled_names)
    if conflicted_names:
        enabled_names = [name for name in enabled_names if name not in conflicted_names]

    enabled_names = sorted(enabled_names)
    disabled_names = sorted(disabled_names)
    services_config["enabled"] = enabled_names
    services_config["disabled"] = disabled_names
    return enabled_names, disabled_names


def _warn_secret_env_overrides(env_overrides: dict[str, object], services: list) -> None:
    """Warn when config env overrides include secret-backed service variables."""
    if not env_overrides:
        return
    secret_keys = {
        name for service in services for name, cfg in service.env_vars.items() if cfg.get("secret")
    }
    overlapping = sorted(set(env_overrides).intersection(secret_keys))
    if overlapping:
        show.warning(
            "The env: overrides in phlo.yaml include secret keys. Set these with "
            f"`phlo secrets set NAME` instead:\n{', '.join(overlapping)}"
        )


def warn_unlisted_query_readers(
    project_config: Mapping[str, Any], policies: AccessPolicies | None
) -> None:
    """Warn about read users an allow-list could have been meant to cover.

    Removing a user's last allow-list entry drops them back to the read group,
    which reads every table; ``tables: []`` is how to hold them at none.
    """
    unlisted = unlisted_query_readers(project_config, policies)
    if not unlisted:
        return
    show.warning(
        "These query_auth read users are in no access_policies allow-list, so they "
        f"can read every table no policy restricts: {', '.join(unlisted)}. To revoke a "
        "user's tables, keep their entry with `tables: []`."
    )


def _normalize_hook_entries(hooks: object) -> list[dict[str, object]]:
    """Normalize hook configuration to a list of mapping entries."""
    if hooks is None:
        return []
    if isinstance(hooks, dict):
        return [{str(k): v for k, v in hooks.items()}]
    if not isinstance(hooks, list):
        return []
    entries: list[dict[str, object]] = []
    for item in hooks:
        if isinstance(item, dict):
            entries.append({str(k): v for k, v in item.items()})
        elif isinstance(item, list):
            entries.append({"command": item})
        elif isinstance(item, str):
            entries.append({"command": [item]})
    return entries


def _format_hook_command(command: object, substitutions: dict[str, str]) -> list[str]:
    """Format hook command tokens with safe placeholder substitution."""
    if isinstance(command, str):
        command = [command]
    if not isinstance(command, list):
        return []

    # Values are brace-escaped before substitution so user-controlled data
    # cannot inject additional format placeholders into the command.
    safe_substitutions = {
        k: v.replace("{", "{{").replace("}", "}}") for k, v in substitutions.items()
    }

    class _SafeDict(dict):
        def __missing__(self, key: str) -> str:
            """Return an empty string for unknown placeholders."""
            return ""

    formatted: list[str] = []
    for item in command:
        if not isinstance(item, str):
            continue
        formatted.append(item.format_map(_SafeDict(safe_substitutions)))
    return formatted


def _hook_environment(declared: object) -> dict[str, str] | None:
    """Return the process environment plus a hook's declared ``environment``."""
    if not isinstance(declared, dict) or not declared:
        return None
    return {**os.environ, **{str(key): str(value) for key, value in declared.items()}}


def _run_service_hooks(
    hook_name: str,
    service_names: list[str],
    project_name: str,
    project_root: Path,
) -> None:
    """Execute configured service hooks for a lifecycle event."""
    if not service_names:
        return

    from phlo.plugins.discovery.services import ServiceDiscovery

    logger.debug(
        "service_hook_execution_started",
        hook_name=hook_name,
        service_count=len(service_names),
    )
    discovery = ServiceDiscovery()
    executed_count = 0
    failed_count = 0
    for name in service_names:
        service = discovery.get_service(name)
        if not service:
            continue
        hook_entries = _normalize_hook_entries(service.hooks.get(hook_name))
        if not hook_entries:
            continue
        substitutions = {
            "project_name": project_name,
            "service_name": service.name,
            "container_name": _resolve_container_name(service.name, project_name),
            "project_root": str(project_root),
        }
        for hook in hook_entries:
            required_module = hook.get("requires")
            if isinstance(required_module, str):
                import importlib.util

                if importlib.util.find_spec(required_module) is None:
                    logger.debug(
                        "service_hook_skipped_missing_dependency",
                        hook_name=hook_name,
                        service_name=service.name,
                        required_module=required_module,
                    )
                    continue

            # Respect delay setting
            delay = hook.get("delay")
            if isinstance(delay, (int, float)) and delay > 0:
                time.sleep(delay)

            command = _format_hook_command(hook.get("command"), substitutions)
            if not command:
                continue

            # Use the phlo interpreter for package hook modules. Generated project
            # venvs do not necessarily install every optional service package.
            if command and command[0] in ("python", "python3"):
                command = [sys.executable, *command[1:]]

            timeout = hook.get("timeout_seconds")
            if isinstance(timeout, str) and timeout.isdigit():
                timeout = int(timeout)
            elif not isinstance(timeout, int):
                timeout = None
            command_name = command[0] if command else ""
            command_started = time.perf_counter()
            logger.debug(
                "service_hook_command_started",
                hook_name=hook_name,
                service_name=service.name,
                command_name=command_name,
                arg_count=max(len(command) - 1, 0),
                timeout_seconds=timeout,
            )
            try:
                result = run_command(
                    command,
                    timeout_seconds=timeout,
                    env=_hook_environment(hook.get("environment")),
                    check=False,
                )
            except Exception as exc:
                failed_count += 1
                show.warning(f"Hook '{hook_name}' for {service.name} failed: {exc}")
                logger.warning(
                    "service_hook_command_failed",
                    hook_name=hook_name,
                    service_name=service.name,
                    command_name=command_name,
                    error=str(exc),
                    elapsed_ms=round((time.perf_counter() - command_started) * 1000, 2),
                )
                continue
            executed_count += 1
            logger.debug(
                "service_hook_command_completed",
                hook_name=hook_name,
                service_name=service.name,
                command_name=command_name,
                returncode=result.returncode,
                elapsed_ms=round((time.perf_counter() - command_started) * 1000, 2),
            )
            if result.returncode != 0:
                failed_count += 1
                show.warning(
                    f"Hook '{hook_name}' for {service.name} failed: "
                    f"{(result.stderr or result.stdout or '').strip() or 'it did not say why'}"
                )
                logger.warning(
                    "service_hook_command_nonzero_exit",
                    hook_name=hook_name,
                    service_name=service.name,
                    command_name=command_name,
                    returncode=result.returncode,
                )
    logger.debug(
        "service_hook_execution_completed",
        hook_name=hook_name,
        executed_count=executed_count,
        failed_count=failed_count,
    )


def _emit_service_lifecycle_events(
    phase: str,
    service_names: list[str],
    project_name: str,
    project_root: Path,
    *,
    request_id: str | None = None,
    status: str | None = None,
    metadata: dict[str, object] | None = None,
) -> None:
    """Emit lifecycle hook events for each service in scope.

    request_id correlates every event emitted for one lifecycle operation.
    """
    if not service_names:
        return
    from phlo.hooks.emitters import (
        ServiceLifecycleEventEmitter,
    )

    operation_request_id = request_id or uuid4().hex

    for name in service_names:
        emitter = ServiceLifecycleEventEmitter(
            ServiceLifecycleEventContext(
                service_name=name,
                project_name=project_name,
                project_root=str(project_root),
                container_name=_resolve_container_name(name, project_name),
                correlation=HookCorrelation(request_id=operation_request_id),
            )
        )
        emitter.emit(phase=phase, status=status, metadata=metadata)


def _load_native_state(project_root: Path) -> dict[str, dict]:
    """Load persisted native process state; empty mapping when missing or corrupt."""
    try:
        return read_native_state(project_root)
    except (json.JSONDecodeError, OSError) as e:
        path = native_state_path(project_root)
        show.warning(f"Failed to read native state file {path}: {e}")
        return {}


def _save_native_state(project_root: Path, state: dict[str, dict]) -> None:
    """Atomically save native process state for a project."""
    path = native_state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(path)


def _stop_native_processes(project_root: Path, service_names: list[str] | None = None) -> None:
    """Stop tracked native service processes and update persisted state."""
    state = _load_native_state(project_root)
    if not state:
        return

    target_names = service_names or list(state.keys())
    for name in target_names:
        _stop_native_process(state, name)

    if state:
        _save_native_state(project_root, state)
    else:
        native_state_path(project_root).unlink(missing_ok=True)


def _stop_native_process(state: dict, name: str) -> None:
    entry = state.get(name)
    if not entry:
        return
    pid = entry.get("pid")
    if not isinstance(pid, int):
        state.pop(name, None)
        return

    process_group = True
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        state.pop(name, None)
        return
    except Exception:
        process_group = False
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            state.pop(name, None)
            return

    if _wait_for_native_scope_exit(pid, process_group, timeout=10):
        state.pop(name, None)
        return
    try:
        if process_group:
            os.killpg(pid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        state.pop(name, None)
        return
    except PermissionError:
        return
    except Exception:
        logger.warning("process_kill_failed", name=name, pid=pid)
        return
    if _wait_for_native_scope_exit(pid, process_group, timeout=5):
        state.pop(name, None)


def _wait_for_native_scope_exit(pid: int, process_group: bool, *, timeout: int) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _native_process_scope_exists(pid, process_group=process_group):
            return True
        time.sleep(0.25)
    return not _native_process_scope_exists(pid, process_group=process_group)


def _native_process_scope_exists(pid: int, *, process_group: bool) -> bool:
    """Return whether the native process group or bare process remains alive."""
    with suppress(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)
    try:
        if process_group:
            os.killpg(pid, 0)
        else:
            os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    return True


def get_profile_service_names(profile_names: tuple[str, ...]) -> list[str]:
    """Return service names belonging to the specified profiles."""
    if not profile_names:
        return []

    from phlo.plugins.discovery.services import ServiceDiscovery

    discovery = ServiceDiscovery()
    service_names: list[str] = []

    for profile in profile_names:
        services = discovery.get_services_by_profile(profile)
        service_names.extend(s.name for s in services)

    return service_names


def inline_service_definitions(config: dict | None) -> list[ServiceDefinition]:
    """Return the inline services the project declares and has not switched off.

    One that depends on a service that is switched off stays out too, as a
    default service does.
    """
    services_config = config.get("services", {}) if isinstance(config, dict) else {}
    if not isinstance(services_config, dict):
        return []

    declared = [
        ServiceDefinition.from_inline(name, service_config)
        for name, service_config in services_config.items()
        if isinstance(name, str)
        and isinstance(service_config, dict)
        and service_config.get("type") == "inline"
    ]
    _, disabled = get_enabled_disabled_service_names(config)
    blocked = disabled_with_dependents(declared, disabled)
    return [service for service in declared if service.name not in blocked]


def expand_service_dependencies(
    discovery: ServiceDiscovery,
    services: list[ServiceDefinition],
    *,
    additional_services: list[ServiceDefinition] | None = None,
    excluded: Iterable[str] = (),
    project_config: Mapping[str, Any] | None = None,
) -> list[ServiceDefinition]:
    """Expand a list of services with their transitive dependencies and setup companions.

    Returns services in topological (dependency) order via manifest resolution.
    Companions the project disabled (``excluded``) stay out, and so do companions
    gated by an ``enabled_by`` key that ``project_config`` does not set.
    """
    if not services:
        return []

    return ServiceManifestResolver.expand_dependencies(
        services,
        available_services=[*discovery.discover().values(), *(additional_services or [])],
        excluded=frozenset(excluded),
        project_config=project_config,
    )


def _get_service_overrides(project_config: dict) -> dict[str, dict]:
    """Read service overrides with infrastructure.services taking precedence.

    Legacy enabled/disabled lists are selection metadata, not service overrides.
    Each service's canonical fields replace its legacy fields.
    """
    legacy = project_config.get("services", {})
    infrastructure = project_config.get("infrastructure", {})
    canonical = infrastructure.get("services", {}) if isinstance(infrastructure, dict) else {}
    if not isinstance(legacy, dict) or not isinstance(canonical, dict):
        raise user_error("invalid phlo.yaml", details={"services": "must be a mapping"})

    overrides: dict[str, dict] = {}
    for service_name in set(legacy) | set(canonical):
        if service_name in {"enabled", "disabled"}:
            continue
        if not isinstance(service_name, str) or not service_name:
            raise user_error(
                "invalid phlo.yaml", details={"services": "service names must be non-empty strings"}
            )
        legacy_value = legacy.get(service_name, {})
        canonical_value = canonical.get(service_name, {})
        if not isinstance(legacy_value, dict) or not isinstance(canonical_value, dict):
            raise user_error(
                "invalid phlo.yaml", details={"services": f"{service_name} must be a mapping"}
            )
        overrides[service_name] = {**legacy_value, **canonical_value}
    return overrides


def apply_project_tls(
    services: list[ServiceDefinition],
    config: Mapping[str, object],
    phlo_dir: Path,
    *,
    issue: bool = True,
    force: bool = False,
    allow_insecure: bool = False,
) -> list[ServiceDefinition]:
    """Apply the TLS overlay when ``phlo.yaml`` turns TLS on, issuing missing certificates.

    Query sign-in (``query_auth``) rides on TLS, so its overlay is applied here too.

    With TLS off the services come back untouched, so the render is identical to a
    project that never heard of TLS. ``force`` reissues every leaf (rotation); the CA
    is kept unless missing.
    """
    from phlo.plugins.compose.query_auth import apply_query_auth
    from phlo.plugins.compose.tls import apply_tls

    query_auth = project_query_auth_enabled(config)
    if not project_tls_enabled(config):
        if query_auth:
            # Query passwords never cross the network in clear text.
            raise user_error(
                "query_auth needs TLS",
                details={
                    "Fix": "set tls: {enabled: true} in phlo.yaml, or run "
                    "phlo services init --query-auth, which records both"
                },
            )
        return services
    try:
        overlaid = apply_query_auth(apply_tls(services, True), query_auth, config)
    except ValueError as exc:
        raise user_error("query sign-in cannot be set up", details={"Error": str(exc)}) from exc
    if issue:
        issue_certificates(overlaid, phlo_dir, force=force, allow_insecure=allow_insecure)
    return overlaid


def issue_certificates(
    services: list[ServiceDefinition],
    phlo_dir: Path,
    *,
    force: bool = False,
    allow_insecure: bool = False,
) -> None:
    """Write the certificates these services need and do not have yet."""
    from phlo.cli.infrastructure.tls_certs import ensure_certificates
    from phlo.plugins.compose.tls import tls_services

    try:
        result = ensure_certificates(
            phlo_dir / "certs", tls_services(services), force=force, allow_insecure=allow_insecure
        )
    except (OSError, ValueError) as exc:
        raise user_error(
            "could not generate TLS certificates", details={"Error": str(exc)}
        ) from exc
    if result.issued:
        show.detail(f"Issued TLS certificates: {', '.join(result.issued)}")


def container_limits(project_config: dict, *, backend_name: str | None = None) -> ContainerLimits:
    """Read phlo.yaml log rotation and memory limits for the project's container backend."""
    from phlo.infrastructure.container_backend import project_compose_logging

    try:
        return ContainerLimits.from_project_config(
            project_config, render_logging=project_compose_logging(cli_backend=backend_name)
        )
    except ValueError as exc:
        raise user_error("invalid phlo.yaml", details={"infrastructure": str(exc)}) from exc


def generate_compose_or_fail(composer, *args: Any, **kwargs: Any) -> str:
    """Generate Compose, reporting invalid project state as a CLI error."""
    try:
        return composer.generate_compose(*args, **kwargs)
    except ValueError as exc:
        raise user_error("could not generate services", details={"Error": str(exc)}) from exc


# phlo-api publishes one extra per provider package it can use, named like the
# provider. Nothing here names a provider: the published extras are read from
# phlo-api's metadata and matched against what the project selects, installs
# and runs, so a new provider package only needs a phlo-api extra of its name.
# Installed ingestion and transformation providers get the phlo-api extra of the
# same name, so the source kinds they declare reach the Sources page and the
# notebook models they take can be written.
_API_AUTHORING_GROUPS = (
    "phlo.plugins.ingestion_providers",
    "phlo.plugins.transformation_providers",
)
# Capabilities whose selected provider the API reads tables through. An object
# store running as a service brings its extra as a service (see
# selected_service_extras); one outside the stack is named in phlo.yaml.
_API_DATA_CAPABILITIES = ("table_store", "catalog", "query_engine")


def published_api_extras() -> frozenset[str]:
    """Return the extras the installed phlo-api publishes, or none without phlo-api."""
    from importlib.metadata import PackageNotFoundError, metadata

    try:
        return frozenset(metadata("phlo-api").get_all("Provides-Extra") or [])
    except PackageNotFoundError:
        return frozenset()


def installed_query_engines() -> tuple[str, ...]:
    """Return the query engines installed plugins provide that phlo-api has extras for.

    Each resource plugin is asked for its query engines, so a second engine (for
    example DuckDB next to Trino) reaches the API image without being selected.
    A plugin that fails to load is left out; discovery reports it elsewhere.
    """
    from phlo.installed_packages import entry_points

    published = published_api_extras()
    names: set[str] = set()
    for entry_point in entry_points(group="phlo.plugins.resources"):
        if entry_point.name not in published:
            continue
        try:
            provider = entry_point.load()()
            specs = provider.get_query_engines() if hasattr(provider, "get_query_engines") else []
        except Exception:  # reason: a broken plugin must not block services init
            continue
        names.update(spec.name for spec in specs if spec.name in published)
    return tuple(sorted(names))


def installed_authoring_providers() -> tuple[str, ...]:
    """Return the installed ingestion and transformation providers phlo-api has an extra for."""
    from phlo.installed_packages import entry_points

    published = published_api_extras()
    return tuple(
        sorted(
            {
                entry_point.name
                for group in _API_AUTHORING_GROUPS
                for entry_point in entry_points(group=group)
                if entry_point.name in published
            }
        )
    )


def installed_api_plugins() -> tuple[str, ...]:
    """Return the installed plugins that the API itself calls and has an extra for."""
    from phlo.installed_packages import entry_points

    published = published_api_extras()
    names: set[str] = set()
    for entry_point in entry_points(group="phlo.plugins.resources"):
        if entry_point.name not in published:
            continue
        try:
            plugin = entry_point.load()()
            found = [
                *plugin.get_report_renderers(),
                *plugin.get_workbook_readers(),
                *plugin.get_issue_trackers(),
            ]
        except Exception:  # reason: a broken plugin must not block services init
            continue
        if found:
            names.add(entry_point.name)
    return tuple(sorted(names))


def installed_api_extras() -> tuple[str, ...]:
    """Return what is installed for the API's own use, where phlo-api has an extra for it."""
    return (
        *installed_query_engines(),
        *installed_authoring_providers(),
        *installed_api_plugins(),
    )


def selected_service_extras(
    services: Sequence[object], config: Mapping[str, object] | None = None
) -> tuple[str, ...]:
    """Return the phlo-api extras named after services the project runs.

    A service the API talks to through its own provider package (the
    orchestrator, an object store, an observability backend the API queries
    traces from) ships that provider as a phlo-api extra of the same name.
    Nothing here names such a service: the extras phlo-api publishes are read
    from its metadata. A service that is rendered but does not start with the
    project (an installed profile service nobody enabled) brings no extra.
    """
    names = {str(getattr(service, "name", "")) for service in starting(services, config)}
    return tuple(sorted(names & published_api_extras()))


def starting(services: Sequence[Any], config: Mapping[str, object] | None) -> list[Any]:
    """Those that start with the project.

    Installed services of a profile are rendered too, and start only once they are enabled.
    """
    if config is None:
        return list(services)
    enabled, disabled = get_enabled_disabled_service_names(dict(config))
    on = enabled - disabled
    return [
        service
        for service in services
        if not getattr(service, "profile", None) or getattr(service, "name", "") in on
    ]


def api_provider_extras(
    config: Mapping[str, object] | None, installed_engines: Sequence[str] = ()
) -> str:
    """Return the phlo-api extras for the project's selected data providers.

    Each selected table store, catalogue, query engine and object store that
    phlo-api has an extra for is added (with nothing selected, each
    capability's family default), so a project that picks DuckLake and DuckDB
    gets an API image without Iceberg, Nessie or Trino. ``installed_engines``
    adds every other query engine and authoring provider the project has
    installed, so notebooks and the Query page can run on each engine and the
    Sources page offers each provider. Only extras phlo-api publishes are kept.
    """
    published = published_api_extras()
    extras = [name for name in _selected_providers(config) if name in published]
    return _with_extras(",".join(extras), [name for name in installed_engines if name in published])


def _with_extras(extras: str, more: Sequence[str]) -> str:
    names = [name for name in extras.split(",") if name]
    return ",".join([*names, *(name for name in dict.fromkeys(more) if name not in names)])


def _selected_providers(config: Mapping[str, object] | None) -> list[str]:
    from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES

    capabilities: object = (config or {}).get("capabilities")
    defaults: object = (
        cast(Mapping[str, object], capabilities).get("defaults")
        if isinstance(capabilities, Mapping)
        else None
    )
    selected = cast(Mapping[str, object], defaults) if isinstance(defaults, Mapping) else {}
    # The API reads table files from the project's object store, so a bucket
    # outside the stack needs its provider in the image too.
    store: object = (config or {}).get("object_store")
    provider = (
        cast(Mapping[str, object], store).get("provider") if isinstance(store, Mapping) else None
    )
    names: list[str] = []
    for capability in _API_DATA_CAPABILITIES:
        name = selected.get(capability) or FAMILY_DEFAULT_CAPABILITIES.get(capability)
        if isinstance(name, str) and name not in names:
            names.append(name)
    for name in (selected.get("object_store"), provider):
        if isinstance(name, str) and name not in names:
            names.append(name)
    return names


def api_extras(services: Sequence[object], config: Mapping[str, object] | None) -> str:
    """Return every phlo-api extra the project needs, in a stable order."""
    from phlo.orchestrators.selection import active_orchestrator_name
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    name = active_orchestrator_name()
    discover_plugins(plugin_type="orchestrator", auto_register=True)
    adapter = get_global_registry().get("orchestrator", name)
    # The API reads runs with the package of an orchestrator that has a read model,
    # whose services need not be named after it, or be there at all.
    reads = getattr(adapter, "get_orchestrator_read_models", None)
    orchestrator = {name} & published_api_extras() if reads is not None and reads() else set()
    return _with_extras(
        api_provider_extras(config, installed_api_extras()),
        sorted({*selected_service_extras(services, config), *orchestrator}),
    )


# Adding the notebook kernel host is the whole opt-in for notebooks: the host
# isolates kernel code, so the API's notebook switches start on and its image
# gets the notebooks extra. The generated API runs one uvicorn process, which
# kernels require. Values set in phlo.yaml `env:` still win.
_NOTEBOOK_SWITCHES = (
    "PHLO_NOTEBOOK_KERNELS",
    "PHLO_NOTEBOOK_PACKAGES",
    "PHLO_NOTEBOOK_SCHEDULES",
    "PHLO_V1_QUERY_SINGLE_PROCESS",
)


KERNEL_NETWORK_ENV = "PHLO_NOTEBOOK_KERNEL_NETWORK"


def notebook_kernel_network(config: Mapping[str, object] | None, env_overrides: dict) -> str:
    """Return the validated kernel network mode: sealed, lakehouse or open.

    ``phlo.yaml`` ``notebooks.kernel_network`` sets it; an explicit
    ``env: PHLO_NOTEBOOK_KERNEL_NETWORK`` wins, as other env overrides do.
    """
    notebooks = (config or {}).get("notebooks")
    if notebooks is not None and not isinstance(notebooks, dict):
        raise user_error(
            "notebooks in phlo.yaml must be a mapping",
            details={"Example": "notebooks: {kernel_network: sealed}"},
        )
    source = "notebooks.kernel_network"
    section = cast(dict[str, object], notebooks or {})
    value: object = section.get("kernel_network", "sealed")
    if KERNEL_NETWORK_ENV in env_overrides:
        source = f"env.{KERNEL_NETWORK_ENV}"
        value = env_overrides[KERNEL_NETWORK_ENV]
    if not isinstance(value, str) or value not in KERNEL_NETWORK_MODES:
        raise user_error(
            f"invalid {source} in phlo.yaml: {value!r}",
            details={
                "Allowed": ", ".join(KERNEL_NETWORK_MODES),
                "sealed": "kernels have no network (default)",
                "lakehouse": "kernels reach the stack's own services, not the internet",
                "open": "kernels have normal network access",
            },
        )
    return value


def _apply_notebook_git_dir(result: dict) -> None:
    # Opted-in notebook commits need the project's git directory writable in
    # the API; the rest of the project stays read-only.
    if str(result.get("PHLO_NOTEBOOK_GIT_COMMIT", "")).strip() != "1":
        return
    if (resolve_project_root(None) / GIT_DIR).is_dir():
        result[NOTEBOOK_GIT_ENV] = GIT_DIR
        return
    show.warning(
        "PHLO_NOTEBOOK_GIT_COMMIT=1 but the project has no .git directory of its "
        "own, so Observatory cannot commit notebooks."
    )


def apply_notebook_defaults(
    services: list, env_overrides: dict, config: Mapping[str, object] | None = None
) -> dict:
    """Return env overrides with notebooks on when the kernel host is installed.

    The API image's provider extras follow the project's selected data providers
    unless phlo.yaml ``env:`` sets ``PHLO_API_EXTRAS``.
    """
    # Validated even when the host is not installed, so a typo fails early.
    kernel_network = notebook_kernel_network(config, env_overrides)
    result = dict(env_overrides)
    if "PHLO_API_EXTRAS" not in result and any(service.name == "phlo-api" for service in services):
        result["PHLO_API_EXTRAS"] = api_extras(services, config)
    if NOTEBOOK_GIT_ENV not in result and any(service.name == "phlo-api" for service in services):
        _apply_notebook_git_dir(result)
    if not any(service.name == "phlo-notebook-kernels" for service in starting(services, config)):
        return result
    for name in _NOTEBOOK_SWITCHES:
        result.setdefault(name, "1")
    result[KERNEL_NETWORK_ENV] = kernel_network
    if kernel_network == "open":
        show.warning(
            "The notebooks setting kernel_network is 'open'. Notebook kernel code can reach the "
            "internet and every service on the stack's network. Use 'lakehouse' or 'sealed' "
            "when notebooks are not fully trusted."
        )
    configured = result.get("PHLO_API_EXTRAS")
    if configured is None:
        configured = api_extras(services, config)
    extras = [e.strip() for e in str(configured).split(",") if e.strip()]
    if "notebooks" not in extras:
        result["PHLO_API_EXTRAS"] = ",".join([*extras, "notebooks"])
    return result


def apply_sign_in_defaults(services: list, env_overrides: dict, config: Mapping[str, Any]) -> dict:
    """Return env overrides that sign people in with the bundled identity provider.

    With ``dex`` in the stack, oauth2-proxy and the phlo API trust it: the
    browser reaches its sign-in page on loopback, while oauth2-proxy and the
    API fetch tokens and keys from it over the Compose network. What phlo.yaml
    sets under ``env:`` or ``authentication:`` still wins, which is how a
    project points both at its own identity provider instead.
    """
    names = {service.name for service in services}
    result = dict(env_overrides)
    if "gateway" in names:
        # Relative: the browser returns to the port it signed in from.
        result.setdefault("OAUTH2_PROXY_REDIRECT_URL", "/oauth2/callback")
        result.setdefault("OAUTH2_PROXY_WHITELIST_DOMAINS", "localhost:*,127.0.0.1:*")
    if "dex" not in names:
        return result
    issuer = local_sign_in_issuer(result)
    client_id = str(result.get("OAUTH2_PROXY_CLIENT_ID") or LOCAL_SIGN_IN_CLIENT_ID)
    defaults = {
        "PHLO_SIGN_IN_ISSUER": issuer,
        "OAUTH2_PROXY_CLIENT_ID": client_id,
        "OAUTH2_PROXY_OIDC_ISSUER_URL": issuer,
        "OAUTH2_PROXY_SKIP_OIDC_DISCOVERY": "true",
        "OAUTH2_PROXY_LOGIN_URL": f"{issuer}/auth",
        "OAUTH2_PROXY_REDEEM_URL": f"{LOCAL_IDP_INTERNAL_URL}/token",
        "OAUTH2_PROXY_OIDC_JWKS_URL": f"{LOCAL_IDP_INTERNAL_URL}/keys",
        "OAUTH2_PROXY_APPROVAL_PROMPT": "auto",
        "PHLO_AUTHENTICATION_PROVIDER": "jwt",
        "PHLO_AUTH_JWT_ISSUER": issuer,
        "PHLO_AUTH_JWT_AUDIENCE": client_id,
        "PHLO_AUTH_JWT_JWKS_URL": f"{LOCAL_IDP_INTERNAL_URL}/keys",
        "PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP": "true",
    }
    for name in authentication_env(config):
        # The API reads these from phlo.yaml itself.
        defaults.pop(name, None)
    for name, value in defaults.items():
        result.setdefault(name, value)
    return result


def apply_action_defaults(services: list, env_overrides: dict) -> dict:
    """Return env overrides that turn on Observatory's asset, job and branch actions.

    Those actions require operator assertions that hold for the generated stack:
    one API container running one worker (unless phlo.yaml raises
    WEB_CONCURRENCY or configures shared operation controls; the Query page
    needs only the single worker), and the active orchestrator's generated
    services that keep each run's ``phlo/ref`` tag (its ``run_ref_tag_services``). Values set
    in phlo.yaml ``env:`` still win.
    """
    names = {service.name for service in services}
    if "phlo-api" not in names:
        return env_overrides
    result = dict(env_overrides)
    single_worker = str(result.get("WEB_CONCURRENCY") or "1").strip() == "1"
    shared_controls = bool(result.get("PHLO_API_OPERATION_CONTROLS_DB_URL"))
    if single_worker and not shared_controls:
        result.setdefault("PHLO_V1_ACTIONS_SINGLE_REPLICA", "1")
        result.setdefault("PHLO_V1_ACTIONS_SINGLE_PROCESS", "1")
    if single_worker:
        # The Query page keeps its sessions in the one API process, on any engine.
        result.setdefault("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
        result.setdefault("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    ref_services = _run_ref_tag_services()
    if ref_services and ref_services <= names:
        result.setdefault("PHLO_V1_ACTIONS_REF_TAG_CONTRACT", "1")
    return result


def _run_ref_tag_services() -> frozenset[str]:
    """The services the active orchestrator needs to keep each run's ``phlo/ref`` tag."""
    from phlo.exceptions import PhloConfigError
    from phlo.orchestrators.selection import get_active_orchestrator

    try:
        return get_active_orchestrator().run_ref_tag_services()
    except PhloConfigError:
        return frozenset()


# Where phlo-api makes the generated preview Trino's certificate and passwords.
_PREVIEW_STATE_DIR = "/var/lib/phlo-preview"
# Any of these means an operator configured the preview themselves.
_PREVIEW_SETTINGS = (
    "PHLO_V1_PREVIEW_TRINO_URL",
    "PHLO_V1_PREVIEW_CATALOGS",
    "PHLO_V1_PREVIEW_TRINO_PASSWORD_FILES",
    "PHLO_V1_PREVIEW_STATE_DIR",
)


def apply_preview_defaults(services: list, env_overrides: dict, environments: Any) -> dict:
    """Return env overrides that point the API at the generated read-only preview Trino.

    The Query page and notebook SQL cells read through that server. It is added
    with phlo-api and trino, and needs one catalogue per phlo.yaml environment.
    Nothing changes when the project configures its own preview.
    """
    names = {service.name for service in services}
    if not {"trino-preview", "phlo-api"} <= names or not isinstance(environments, dict):
        return env_overrides
    if any(name in env_overrides for name in _PREVIEW_SETTINGS):
        return env_overrides
    catalogs: dict[str, dict[str, str]] = {}
    for env, target in environments.items():
        if not isinstance(env, str) or not isinstance(target, dict):
            return env_overrides
        ref = target.get("nessie_ref")
        if target.get("preview") is not None or not isinstance(ref, str) or not ref:
            return env_overrides
        catalogs[env] = {"catalog": f"preview_{env.replace('-', '_')}", "nessie_ref": ref}
    if not catalogs or len({item["catalog"] for item in catalogs.values()}) != len(catalogs):
        return env_overrides
    compact = (",", ":")
    result = dict(env_overrides)
    result.update(
        {
            "PHLO_V1_PREVIEW_TRINO_URL": "https://trino-preview:8443",
            "PHLO_V1_PREVIEW_TRINO_CA_FILE": f"{_PREVIEW_STATE_DIR}/api/ca.pem",
            "PHLO_V1_PREVIEW_CATALOGS": json.dumps(catalogs, separators=compact),
            "PHLO_V1_PREVIEW_TRINO_PASSWORD_FILES": json.dumps(
                {env: f"{_PREVIEW_STATE_DIR}/api/password-{env}" for env in catalogs},
                separators=compact,
            ),
            "PHLO_V1_PREVIEW_STATE_DIR": _PREVIEW_STATE_DIR,
            # trino-preview waits until phlo-api has published exactly these.
            "PHLO_V1_PREVIEW_TARGETS": ",".join(
                f"{item['catalog']} {item['nessie_ref']}" for item in catalogs.values()
            ),
        }
    )
    # True of the generated stack: one API container running one process, and
    # the preview server above carries the query budgets.
    for name in (
        "PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
        "PHLO_V1_QUERY_SINGLE_REPLICA",
        "PHLO_V1_QUERY_SINGLE_PROCESS",
    ):
        result.setdefault(name, "1")
    return result


# The loopback-only development identity written by `--observatory-dev`.
_DEV_IDENTITY_POLICY = "observatory-dev-discovery"
_NOTEBOOK_ACTIONS = ("table.query", "object.write", "run.execute", "run.manage", "asset.manage")
# What a developer does on their own local lakehouse from Observatory. Admin
# and settings management stay with explicit `phlo authz` grants.
_OPERATE_ACTIONS = (
    "asset.execute",
    "asset.manage",
    "catalog.manage",
    "table.query",
    "table.write",
    "object.write",
    "run.manage",
)


# Platform-wide reads (and local project file writes) behind the /api/v1 routes that replaced the unversioned
# families (ADR 0100). Those families never applied RBAC in local development,
# while every /api/v1 route does, so the development identity keeps them here.
# Each read names the resource ids it covers: the project itself (the API's
# resource id when a route names no resource) and the route's own selectors,
# never ``env=...``, so other environments stay closed.
DEV_PLATFORM_READS = (
    ("service.read", "service", ("project", "name=*")),
    ("observability.read", "observability", ("project", "run_id=*")),
    ("maintenance.read", "maintenance", ("project",)),
    ("audit.read", "audit", ("project", "run_id=*", "asset_key=*")),
    # Durable run reports (Observatory /reports), keyed by project, run and attempt.
    ("run.read", "run", ("project_id=*",)),
    # Writing reviewed source pipeline files into the local project (Sources page).
    ("object.write", "project", ("project",)),
    # The data catalogue (descriptions, owners, tags, terms) has no environments.
    ("data_catalog.read", "data_catalog", ("*",)),
    ("data_catalog.edit", "data_catalog", ("*",)),
    # Governed data products lists the platform's data products, whatever their environment.
    ("table.read", "project", ("project",)),
    # What installing a package would change, shown before anything is installed.
    ("admin.read", "package", ("package_name=*",)),
    # Restarting and changing the services of this lakehouse from its pages.
    ("admin.manage", "host", ("project",)),
    # Inviting people, giving them roles, making tokens for programs, and signing.
    ("admin.manage", "admin", ("*",)),
    ("admin.manage", "member", ("*",)),
    ("admin.manage", "service_account", ("*",)),
)


def dev_platform_read_policies() -> list[dict]:
    """Return the development identity's platform-wide policies (reads and project writes)."""
    return [
        {
            "policy_id": f"observatory-dev-platform-{action.replace('.', '-')}-{resource_type}-{index}",
            "effect": "allow",
            "principal": {"roles": ["admin"]},
            "action": action,
            "resource": {"type": resource_type, "id_pattern": pattern},
        }
        for action, resource_type, patterns in DEV_PLATFORM_READS
        for index, pattern in enumerate(patterns)
    ]


# What the development identity gains when each service is part of the stack.
_DEV_GRANTS = (
    # The Query page reads through whichever query engine the stack selects.
    (
        "phlo-api",
        "query",
        ("table.query", "object.write"),
        "Query page queries and saved queries",
    ),
    ("phlo-notebook-kernels", "notebooks", _NOTEBOOK_ACTIONS, "notebook editing and runs"),
    (
        "phlo-api",
        "operate",
        _OPERATE_ACTIONS,
        "runs, branches, uploads, data products and drafts",
    ),
)


def grant_dev_access(root: Path, services: Iterable, environments: Iterable[str]) -> bool:
    """Let the local development identity use the Query page and notebooks once added.

    Only a policy file generated by ``--observatory-dev`` is changed, and only by
    adding policies; any other authorization setup is left for its owner to grant.
    """
    content = dev_access_policies(root, services, environments)
    if content is None:
        return False
    (root / POLICIES_FILE).write_text(content, encoding="utf-8")
    return True


def dev_access_policies(
    root: Path,
    services: Iterable,
    environments: Iterable[str],
    *,
    announce: bool = True,
    current: str | None = None,
) -> str | None:
    """Return the dev policy file with the grants ``services`` bring, or None if unchanged.

    ``current`` stands in for the file's content when a caller is about to write it.
    """
    names = {service.name for service in services}
    grants = [grant for grant in _DEV_GRANTS if grant[0] in names]
    path = root / POLICIES_FILE
    if current is None:
        if not path.is_file() or path.is_symlink():
            return None
        current = path.read_text(encoding="utf-8")
    data = load_yaml(current) or {}
    policies = data.get("policies") if isinstance(data, dict) else None
    if not isinstance(policies, list):
        return None
    ids = {policy.get("policy_id") for policy in policies if isinstance(policy, dict)}
    if _DEV_IDENTITY_POLICY not in ids:
        return None
    environments = list(environments)
    added: list[dict] = (
        [policy for policy in dev_platform_read_policies() if policy["policy_id"] not in ids]
        if "phlo-api" in names
        else []
    )
    for _service, group, actions, label in grants:
        new = [
            {
                "policy_id": f"observatory-dev-{group}-{environment}-{action.replace('.', '-')}-{index}",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": action,
                "resource": {"type": "*", "id_pattern": pattern},
            }
            for environment in environments
            for action in actions
            for index, pattern in enumerate((f"env={environment}", f"env={environment}|*"))
        ]
        new = [policy for policy in new if policy["policy_id"] not in ids]
        if new:
            added.extend(new)
            if announce:
                show.detail(f"Granted dev_user {label} in the configured environments.")
    if "phlo-api" in names:
        others = starting_rules(environments, policies, _defined_roles(root))
        added.extend(others)
        if others and announce:
            show.detail(
                "Wrote what viewers, analysts, developers and operators may do. "
                "Nobody has one of these roles until you give it to them."
            )
    if not added:
        return None
    data["policies"] = [*policies, *added]
    return _append_policies(current, data, added)


def _defined_roles(root: Path) -> list[str]:
    """The roles that the project's roles.yaml lists, which are the user's own."""
    path = root / ROLES_FILE
    data = load_yaml(path.read_text(encoding="utf-8")) if path.is_file() else None
    roles = data.get("roles") if isinstance(data, dict) else None
    return [str(role) for role in roles] if isinstance(roles, dict) else []


def _append_policies(current: str, data: dict, added: list[dict]) -> str:
    """The current policies with ``added`` appended to its policy list, keeping everything else.

    The file is the user's to edit, so their comments and layout stay. When the
    list is not the file's last block (the appended text would land elsewhere),
    the whole file is written out instead.
    """
    import yaml

    from phlo.yaml_writer import dump_yaml

    entries = dump_yaml(added)
    match = re.search(
        r"^policies:[ \t]*\n(?:[ \t]*(?:#.*)?\n)*([ \t]*)- ", current, flags=re.MULTILINE
    )
    if match:
        indent = match.group(1)
        appended = "".join(f"{indent}{line}" if line else line for line in entries.splitlines(True))
        text = f"{current.rstrip()}\n{appended}"
        try:
            if load_yaml(text) == data:
                return text
        except yaml.YAMLError:
            pass
    return dump_yaml(data)


_DEV_MOUNT_SUFFIX = "/../..:/opt/phlo-dev:rw"


def _existing_dev_source(phlo_dir: Path) -> str | None:
    """Return the phlo source a dev-mode stack mounts, so regenerating keeps it."""
    host = phlo_dir / "overrides" / "compose.host.yaml"
    if not host.is_file():
        return None
    data = load_yaml(host.read_text(encoding="utf-8")) or {}
    for service in (data.get("services") or {}).values():
        for volume in (service or {}).get("volumes") or []:
            if isinstance(volume, str) and volume.endswith(_DEV_MOUNT_SUFFIX):
                return volume.removesuffix(_DEV_MOUNT_SUFFIX)
    return None


@dataclass(frozen=True, slots=True)
class PlannedStack:
    """The stack a project's configuration asks for, worked out but not written."""

    services: list[ServiceDefinition]
    compose: str
    env: str
    # The secrets the services need, with new values for those the project lacks.
    env_local: str
    env_overrides: dict[str, Any]
    files: ServiceFilePlan
    allocated_ports: dict[str, str] = field(default_factory=dict)

    def rendered(self) -> dict[str, Any]:
        """Each service as Compose runs it."""
        return (load_yaml(self.compose) or {}).get("services") or {}


def plan_stack(discovery, config: dict, phlo_dir: Path) -> PlannedStack:
    """Work out the stack for ``config``. Nothing in the project changes."""
    from phlo.cli.infrastructure.selection import select_services_to_install
    from phlo.config.project_secrets import read_project_secrets
    from phlo.infrastructure.container_backend import project_container_host_identity
    from phlo.plugins.compose.generator import ComposeGenerator

    all_services = discovery.discover()

    # Get default services
    default_services = discovery.get_default_services()

    # Get enabled/disabled services from normalized config. Services switched
    # on as `services.<name>.enabled: true` (as init does for the local
    # sign-in) stay in the stack too.
    enabled_names, disabled_names = normalize_services_enabled_disabled_config(config)
    mapped_enabled, mapped_disabled = get_enabled_disabled_service_names(config)
    disabled_names = sorted({*disabled_names, *mapped_disabled})
    enabled_names = sorted({*enabled_names, *mapped_enabled} - set(disabled_names))

    services_to_install = select_services_to_install(
        all_services=all_services,
        default_services=default_services,
        enabled_names=enabled_names,
        disabled_names=disabled_names,
    )
    # Containers the project defines itself in phlo.yaml stay in the stack, as
    # services init keeps them.
    inline_services = inline_service_definitions(config)
    inline_names = {service.name for service in inline_services}
    services_to_install = [
        *(service for service in services_to_install if service.name not in inline_names),
        *inline_services,
    ]
    services_to_install = expand_service_dependencies(
        discovery,
        services_to_install,
        additional_services=inline_services or None,
        excluded=disabled_names,
        project_config=config,
    )
    services_to_install = apply_project_tls(services_to_install, config, phlo_dir, issue=False)
    services_to_install = apply_backup_overlays(services_to_install, config)

    # Get user service overrides from config
    user_overrides = _get_service_overrides(config)
    env_overrides = apply_preview_defaults(
        services_to_install,
        apply_action_defaults(
            services_to_install,
            apply_notebook_defaults(
                services_to_install,
                apply_sign_in_defaults(services_to_install, _get_env_overrides(config), config),
                config,
            ),
        ),
        config.get("environments"),
    )
    from phlo.connect.ingress import public_url_settings
    from phlo.plugins.compose.ports import apply_port_defaults, ports_proxy_only

    allocated_ports: dict[str, str] = {}
    env_overrides = apply_port_defaults(
        services_to_install,
        env_overrides,
        config,
        project_name=str(config.get("name") or phlo_dir.parent.name),
        project_root=phlo_dir.parent,
        observer_enabled="phlo-observer" in enabled_names,
        enabled_services=enabled_names,
        allocated_ports_out=allocated_ports,
    )
    existing_env_local = read_project_secrets(phlo_dir, as_written=True)

    composer = ComposeGenerator(discovery, host_identity=project_container_host_identity())
    try:
        warn_unlisted_query_readers(config, check_access_policies(config))
        service_files = prepare_service_files(
            services_to_install, phlo_dir, user_overrides=user_overrides
        )
    except (ValueError, OSError) as exc:
        raise user_error("cannot prepare service files", details={"Error": str(exc)}) from exc
    if is_uv_managed(phlo_dir.parent):
        env_overrides.setdefault(UV_LOCKED_ENV_VAR, "true")
    env_overrides = {**git_source_env(), **env_overrides}
    # A dev-mode stack keeps mounting the same phlo source after regeneration.
    phlo_src_path = _existing_dev_source(phlo_dir)
    dev = {"dev_mode": True, "phlo_src_path": phlo_src_path} if phlo_src_path else {}
    proxy_only = ports_proxy_only(config, services_to_install)
    compose_content = generate_compose_or_fail(
        composer,
        services_to_install,
        phlo_dir,
        user_overrides=user_overrides,
        env_values={
            **authentication_env(config),
            **os.environ,
            **env_overrides,
            **existing_env_local,
        },
        proxy_only=proxy_only,
        container_limits=container_limits(config),
        **dev,
    )
    env_overrides |= public_url_settings(
        compose_content,
        services_to_install,
        {**os.environ, **env_overrides, **existing_env_local},
        phlo_dir,
        proxy_only=proxy_only,
    )

    return PlannedStack(
        services=services_to_install,
        compose=compose_content,
        env=composer.generate_env(services_to_install, env_overrides=env_overrides),
        env_local=composer.generate_env_local(
            services_to_install,
            env_overrides=env_overrides,
            existing_values=existing_env_local,
        ),
        env_overrides=env_overrides,
        files=service_files,
        allocated_ports=allocated_ports,
    )


def _regenerate_compose(discovery, config: dict, phlo_dir: Path) -> None:
    """Regenerate docker-compose.yml based on current config."""
    write_stack(plan_stack(discovery, config, phlo_dir), config, phlo_dir)


def _persist_stack_allocated_ports(project_root: Path, allocated_ports: Mapping[str, str]) -> None:
    if not allocated_ports or not (project_root / "phlo.yaml").is_file():
        return
    from phlo.config.project_file import read_project_document, write_project_document

    document = read_project_document(project_root)
    existing_env = document.get("env")
    env_block = dict(existing_env) if isinstance(existing_env, dict) else {}
    changed = False
    for key, value in allocated_ports.items():
        if key not in env_block:
            env_block[key] = int(value) if value.isdigit() else value
            changed = True
    if not changed:
        return
    document["env"] = env_block
    write_project_document(project_root, document)


def write_stack(stack: PlannedStack, config: dict, phlo_dir: Path) -> None:
    """Write the generated files of a stack that was worked out."""
    from phlo.config.project_secrets import (
        is_managed,
        parse_dotenv,
        recording_changes,
        secrets_form,
        write_project_secrets,
    )
    from phlo.plugins.compose.artifacts import write_compose_layers
    from phlo.plugins.compose.ports import collect_effective_host_ports, record_project_ports

    env_file = env_defaults_path(phlo_dir)
    compose_file = phlo_dir / "docker-compose.yml"
    generated = [compose_file, env_file, *(phlo_dir / name for name in stack.files.files)]
    before = {path: _content(path) for path in generated}

    # Image builds read both, so they are there before anything is built.
    stage_uv_lock_metadata(phlo_dir.parent, phlo_dir)
    if project_tls_enabled(config):
        issue_certificates(stack.services, phlo_dir)
    write_compose_layers(phlo_dir, stack.compose)

    _warn_secret_env_overrides(stack.env_overrides, stack.services)

    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(stack.env, encoding="utf-8")
    if is_managed(secrets_form(phlo_dir)):
        write_project_secrets(phlo_dir, parse_dotenv(stack.env_local))
    else:
        with recording_changes(phlo_dir):
            write_sensitive_file(env_secrets_path(phlo_dir), stack.env_local)

    grant_dev_access(phlo_dir.parent, stack.services, config.get("environments") or {})

    # Copy any new service files; hand edits they replace are kept and reported.
    replaced = replaced_local_edits(phlo_dir, stack.files, stack.services)
    copied_files = stack.files.write()
    for path, content in before.items():
        if _content(path) != content:
            show.detail(f"Updated: .phlo/{path.relative_to(phlo_dir).as_posix()}")
    report_replaced_local_edits(*replaced)
    _persist_stack_allocated_ports(phlo_dir.parent, stack.allocated_ports)
    enabled_names, _ = get_enabled_disabled_service_names(config)
    record_project_ports(
        phlo_dir.parent,
        collect_effective_host_ports(
            stack.services, stack.env_overrides, enabled_services=enabled_names
        ),
    )
    _record_regenerated_files(phlo_dir, [".phlo/docker-compose.yml", *copied_files])


def _content(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _record_regenerated_files(phlo_dir: Path, generated: list[str]) -> None:
    """Record regenerated files in the upgrade baseline, as services init does.

    Without this, a file that `services add` or `services remove` rewrote looks
    hand-edited to a later `phlo upgrade plan`, which then refuses to upgrade.
    """
    from phlo.operations.generated_stack import BASELINE, file_digest

    path = phlo_dir / BASELINE
    if not path.is_file():
        return
    root = phlo_dir.parent
    names = [name if name.startswith(".phlo/") else f".phlo/{name}" for name in generated]
    if (phlo_dir / "overrides" / "compose.host.yaml").is_file():
        names.append(".phlo/overrides/compose.host.yaml")
    recorded = json.loads(path.read_text(encoding="utf-8"))
    files = recorded.setdefault("files", {})
    files.update({name: file_digest(root, name) for name in names})
    recorded["files"] = dict(sorted(files.items()))
    write_sensitive_file(path, json.dumps(recorded, indent=2) + "\n")


def replaced_local_edits(
    phlo_dir: Path, plan: Any, services: list[ServiceDefinition]
) -> tuple[list[Any], Path | None]:
    """Find hand edits ``plan`` will replace and keep a copy of each before it does."""
    from phlo.plugins.compose.local_edits import find_local_edits, keep_copies

    edits = find_local_edits(phlo_dir, plan, services)
    return edits, keep_copies(phlo_dir, edits)


def report_replaced_local_edits(edits: list[Any], kept: Path | None) -> None:
    """Warn about hand edits a regeneration replaced (#1538)."""
    from phlo.plugins.compose.local_edits import describe

    if said := describe(edits, kept, Path.cwd()):
        show.warning("\n".join(said))


def _load_native_env_overrides(project_root: Path) -> dict[str, str]:
    """Load project env values for native service subprocesses.

    A variable exported in the shell wins over the project's files, as it does in Compose.
    """
    env_values: dict[str, str] = {}
    for _, values in project_env_layers(project_root / ".phlo"):
        for key, value in values.items():
            env_values[key.strip()] = os.environ.get(key.strip(), value)
    return env_values
