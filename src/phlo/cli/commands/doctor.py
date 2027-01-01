"""phlo doctor: diagnose the local environment and running services.

Runs grouped probes (container backend, project config, plugin
discovery, ports, live services) that each yield a DiagnosticResult with
ok/warn/fail/skip status and an optional fix hint; individual probe
failures are captured, never fatal. Output renders as a table or JSON,
and diagnostics run with stdout silenced to keep CLI output clean.
Imported by the phlo CLI main entry point and exposed to phlo-api's authoring endpoints.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Generator
from contextlib import contextmanager, redirect_stdout, suppress
from dataclasses import dataclass, field
from enum import StrEnum
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click
import yaml

from phlo.cli import show
from phlo.cli.python_support import NEWEST_SUPPORTED, OLDEST_SUPPORTED, supported_range
from phlo.config.layout import env_defaults_path, env_secrets_path
from phlo.config.process import get_process_settings
from phlo.config.project_file import (
    ProjectFileError,
    read_project_document,
    read_project_files,
    settings_or_empty,
)
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from phlo.cli.commands.services.ports import PortMapping

ServiceDiscovery: Any | None = None


def _get_service_discovery_class() -> Any:
    global ServiceDiscovery
    if ServiceDiscovery is None:
        from phlo.plugins.discovery.services import ServiceDiscovery as discovered_service_discovery

        ServiceDiscovery = discovered_service_discovery
    return ServiceDiscovery


class DiagnosticStatus(StrEnum):
    """Severity level of a diagnostic outcome."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


@dataclass(frozen=True)
class DiagnosticResult:
    """A single diagnostic outcome, optionally with a fix hint and detail payload."""

    id: str
    group: str
    status: DiagnosticStatus
    message: str
    fix: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        """Return a JSON-serializable dict describing this result."""
        payload: dict[str, Any] = {
            "id": self.id,
            "group": self.group,
            "status": self.status.value,
            "message": self.message,
        }
        if self.fix:
            payload["fix"] = self.fix
        if self.details:
            payload["details"] = self.details
        return payload


def summarize(results: list[DiagnosticResult]) -> dict[str, int]:
    """Count diagnostic results per status."""
    return {
        status.value: sum(1 for result in results if result.status == status)
        for status in DiagnosticStatus
    }


def render_json(results: list[DiagnosticResult]) -> str:
    """Render diagnostics as an indented JSON document with a summary."""
    return json.dumps(
        {
            "summary": summarize(results),
            "checks": [result.to_payload() for result in results],
        },
        indent=2,
        sort_keys=True,
    )


def print_results(results: list[DiagnosticResult], *, verbose: bool = False) -> None:
    """Print what was found, group by group, and then what it comes to."""
    marks = {"ok": "✓", "warn": "!", "fail": "✗", "skip": "·"}
    for group in dict.fromkeys(result.group for result in results):
        shown = [
            result
            for result in results
            if result.group == group
            # What was left out for want of a project says where to run this.
            and (verbose or result.status != DiagnosticStatus.SKIP or result.id == "project.config")
        ]
        if not shown:
            continue
        show.heading(group)
        for result in shown:
            show.line(result.message, symbol=marks[result.status.value])
            if result.fix:
                show.line(f"    Fix: {result.fix}")
        show.line()
    counts = summarize(results)
    said = [
        show.count(counts["fail"], "problem") if counts["fail"] else "",
        show.count(counts["warn"], "warning") if counts["warn"] else "",
    ]
    aside = f"{counts['ok']} fine" + (f", {counts['skip']} left out" if counts["skip"] else "")
    if counts["fail"]:
        show.failed(show.names(filter(None, said)), note=aside)
    elif counts["warn"]:
        show.attention(show.names(filter(None, said)), note=aside)
    else:
        show.done("Everything is in order", note=aside)


def _run_probe(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=10)


def _probe_failure_details(exc: BaseException, *, verbose: bool) -> dict[str, Any]:
    if not verbose:
        return {}
    return {"error": str(exc), "type": type(exc).__name__}


def _configured_container_backend() -> str:
    configured = get_process_settings().phlo_container_backend
    if configured and configured.strip():
        return configured.strip().lower()

    infrastructure = settings_or_empty(Path.cwd()).get("infrastructure")
    if not isinstance(infrastructure, dict):
        return "docker"
    configured = infrastructure.get("container_backend")
    if isinstance(configured, str) and configured.strip():
        return configured.strip().lower()
    return "docker"


def _selected_container_backend(configured: str) -> str | None:
    if configured != "auto":
        return configured
    if shutil.which("docker"):
        return "docker"
    if shutil.which("podman"):
        return "podman"
    return None


def _check_docker_backend(*, verbose: bool) -> list[DiagnosticResult]:
    results: list[DiagnosticResult] = []
    docker_path = shutil.which("docker")
    results.append(
        DiagnosticResult(
            "env.docker.cli",
            "Environment",
            DiagnosticStatus.OK if docker_path else DiagnosticStatus.FAIL,
            "Docker CLI found" if docker_path else "Docker CLI not found",
            None if docker_path else "Install Docker Desktop or ensure docker is on PATH.",
        )
    )

    if not docker_path:
        return results

    try:
        compose_cmd = ["docker", "compose", "version"]
        compose = _run_probe(compose_cmd)
        if compose.returncode != 0 and shutil.which("docker-compose"):
            fallback_cmd = ["docker-compose", "version"]
            fallback = _run_probe(fallback_cmd)
            if fallback.returncode == 0:
                compose_cmd = fallback_cmd
                compose = fallback
    except (OSError, subprocess.SubprocessError) as exc:
        results.append(
            DiagnosticResult(
                "env.docker.compose",
                "Environment",
                DiagnosticStatus.FAIL,
                "Docker Compose probe failed",
                "Ensure Docker Desktop is running and docker compose version responds.",
                _probe_failure_details(exc, verbose=verbose),
            )
        )
    else:
        details = {"command": " ".join(compose_cmd)}
        if verbose and compose.stderr:
            details["stderr"] = compose.stderr.strip()
        results.append(
            DiagnosticResult(
                "env.docker.compose",
                "Environment",
                DiagnosticStatus.OK if compose.returncode == 0 else DiagnosticStatus.FAIL,
                "Docker Compose available"
                if compose.returncode == 0
                else "Docker Compose is not available",
                None
                if compose.returncode == 0
                else "Install Docker Compose v2 or update Docker Desktop.",
                details,
            )
        )
    return results


def _check_podman_backend(*, verbose: bool) -> list[DiagnosticResult]:
    results: list[DiagnosticResult] = []
    podman_path = shutil.which("podman")
    results.append(
        DiagnosticResult(
            "env.podman.cli",
            "Environment",
            DiagnosticStatus.OK if podman_path else DiagnosticStatus.FAIL,
            "Podman CLI found" if podman_path else "Podman CLI not found",
            None if podman_path else "Install Podman Desktop or ensure podman is on PATH.",
        )
    )

    if not podman_path:
        return results

    try:
        info = _run_probe(["podman", "info"])
    except (OSError, subprocess.SubprocessError) as exc:
        results.append(
            DiagnosticResult(
                "env.podman.info",
                "Environment",
                DiagnosticStatus.FAIL,
                "Podman info probe failed",
                "Start Podman with `podman machine start`, then retry.",
                _probe_failure_details(exc, verbose=verbose),
            )
        )
    else:
        details = {"stderr": info.stderr.strip()} if verbose and info.stderr else {}
        results.append(
            DiagnosticResult(
                "env.podman.info",
                "Environment",
                DiagnosticStatus.OK if info.returncode == 0 else DiagnosticStatus.FAIL,
                "Podman engine available"
                if info.returncode == 0
                else "Podman engine is not available",
                None
                if info.returncode == 0
                else "Start Podman with `podman machine start`, then retry.",
                details,
            )
        )

    try:
        compose = _run_probe(["podman", "compose", "version"])
    except (OSError, subprocess.SubprocessError) as exc:
        results.append(
            DiagnosticResult(
                "env.podman.compose",
                "Environment",
                DiagnosticStatus.FAIL,
                "Podman compose probe failed",
                "Install or configure a Podman compose provider.",
                _probe_failure_details(exc, verbose=verbose),
            )
        )
    else:
        details = {"stderr": compose.stderr.strip()} if verbose and compose.stderr else {}
        results.append(
            DiagnosticResult(
                "env.podman.compose",
                "Environment",
                DiagnosticStatus.OK if compose.returncode == 0 else DiagnosticStatus.FAIL,
                "Podman compose available"
                if compose.returncode == 0
                else "Podman compose is not available",
                None
                if compose.returncode == 0
                else "Install or configure a Podman compose provider.",
                details,
            )
        )
    return results


def check_environment(*, verbose: bool = False) -> list[DiagnosticResult]:
    """Check the Python version and container backend availability."""
    results: list[DiagnosticResult] = [
        DiagnosticResult(
            "doctor.bootstrap", "Environment", DiagnosticStatus.OK, "Doctor command loaded"
        )
    ]
    python_version = ".".join(map(str, sys.version_info[:3]))
    running = sys.version_info[:2]
    if running < OLDEST_SUPPORTED:
        python_status, python_fix = DiagnosticStatus.FAIL, f"Install Python {supported_range()}."
    elif running > NEWEST_SUPPORTED:
        python_status = DiagnosticStatus.WARN
        python_fix = (
            f"phlo supports Python {supported_range()}; some dependencies have no "
            f"{running[0]}.{running[1]} wheels yet. Projects from `phlo init` pick a "
            "supported Python through uv; reinstall phlo with one, e.g. "
            f"`uv tool install --python {NEWEST_SUPPORTED[0]}.{NEWEST_SUPPORTED[1]} phlo`."
        )
    else:
        python_status, python_fix = DiagnosticStatus.OK, None
    results.append(
        DiagnosticResult(
            "env.python",
            "Environment",
            python_status,
            f"Python {python_version}",
            python_fix,
        )
    )

    uv_path = shutil.which("uv")
    results.append(
        DiagnosticResult(
            "env.uv",
            "Environment",
            DiagnosticStatus.OK if uv_path else DiagnosticStatus.FAIL,
            "uv found" if uv_path else "uv command not found",
            None if uv_path else "Install uv from https://docs.astral.sh/uv/.",
        )
    )

    configured_backend = _configured_container_backend()
    selected_backend = _selected_container_backend(configured_backend)
    if not _needs_services():
        results.append(
            DiagnosticResult(
                "env.container_backend",
                "Environment",
                DiagnosticStatus.OK,
                "This project needs no containers",
            )
        )
    elif configured_backend not in {"docker", "podman", "auto"}:
        results.append(
            DiagnosticResult(
                "env.container_backend",
                "Environment",
                DiagnosticStatus.FAIL,
                f"Unsupported container backend: {configured_backend}",
                "Set infrastructure.container_backend or PHLO_CONTAINER_BACKEND to docker, podman, or auto.",
            )
        )
    elif selected_backend is None:
        results.append(
            DiagnosticResult(
                "env.container_backend",
                "Environment",
                DiagnosticStatus.FAIL,
                "No container backend CLI found",
                "Install Docker Desktop or Podman Desktop, then rerun phlo doctor.",
            )
        )
    else:
        results.append(
            DiagnosticResult(
                "env.container_backend",
                "Environment",
                DiagnosticStatus.OK,
                f"Container backend: {selected_backend}",
                details={"configured": configured_backend}
                if verbose and configured_backend != selected_backend
                else {},
            )
        )
        if selected_backend == "docker":
            results.extend(_check_docker_backend(verbose=verbose))
        elif selected_backend == "podman":
            results.extend(_check_podman_backend(verbose=verbose))

    _, _, free = shutil.disk_usage(Path.cwd())
    free_gb = free // (1024**3)
    results.append(
        DiagnosticResult(
            "env.disk",
            "Environment",
            DiagnosticStatus.OK if free_gb >= 10 else DiagnosticStatus.WARN,
            f"{free_gb} GB free in current filesystem",
            None if free_gb >= 10 else "Free at least 10 GB before starting the full local stack.",
        )
    )
    return results


def check_project(*, verbose: bool = False) -> list[DiagnosticResult]:
    """Check project configuration, compose file, and env files."""
    results: list[DiagnosticResult] = []
    project_file = Path.cwd() / "phlo.yaml"
    if not project_file.exists():
        return [
            DiagnosticResult(
                "project.config",
                "Project",
                DiagnosticStatus.SKIP,
                "phlo.yaml not found",
                "Run this command inside a phlo project, or create one with phlo init.",
            )
        ]

    try:
        files = read_project_files(Path.cwd())
        results.append(
            DiagnosticResult(
                "project.config",
                "Project",
                DiagnosticStatus.OK,
                f"{', '.join(files.texts)} parsed",
            )
        )
    except ProjectFileError as exc:
        results.append(
            DiagnosticResult(
                "project.config",
                "Project",
                DiagnosticStatus.FAIL,
                f"The project's settings cannot be read: {exc}",
                "Fix the file it names, then rerun phlo doctor.",
            )
        )
    except OSError as exc:
        results.append(
            DiagnosticResult(
                "project.config",
                "Project",
                DiagnosticStatus.FAIL,
                "phlo.yaml could not be read or parsed",
                "Fix YAML syntax and file permissions, then rerun phlo doctor.",
                {"error": str(exc)} if verbose else {},
            )
        )

    results.extend(_check_generated_stack(Path.cwd() / ".phlo", verbose))
    from phlo.config.project_secrets import ProjectSecretsError

    for look in (
        lambda: _backup_schedule_diagnostic(Path.cwd()),
        lambda: _object_store_diagnostic(verbose),
        lambda: _write_audit_publish_diagnostic(Path.cwd()),
    ):
        # Secrets that cannot be read are reported with the generated files.
        with suppress(ProjectSecretsError):
            found = look()
            if found is not None:
                results.append(found)
    return results


def _needs_services() -> bool:
    """Whether the project needs a local stack: it has one, or its assets run inside one."""
    from phlo.orchestrators.selection import runs_in_container

    root = Path.cwd()
    if not (root / "phlo.yaml").exists() or (root / ".phlo" / "docker-compose.yml").exists():
        return True
    return runs_in_container()


def _check_generated_stack(phlo_dir: Path, verbose: bool) -> list[DiagnosticResult]:
    """Check the files ``phlo services init`` writes, and the project's secrets."""
    if not _needs_services():
        from phlo.config.project_secrets import ProjectSecretsError, secrets_form

        nothing_to_generate = DiagnosticResult(
            "project.compose",
            "Project",
            DiagnosticStatus.OK,
            "Assets run on this machine; no services to generate",
        )
        try:
            without = secrets_form(phlo_dir) == "absent"
        except ProjectSecretsError:
            without = False
        if without:
            return [nothing_to_generate]
        return [nothing_to_generate, _secrets_diagnostic(phlo_dir, verbose)]
    results: list[DiagnosticResult] = []
    compose_file = phlo_dir / "docker-compose.yml"
    if not compose_file.exists():
        results.append(
            DiagnosticResult(
                "project.compose",
                "Project",
                DiagnosticStatus.WARN,
                ".phlo/docker-compose.yml is missing",
                "Run phlo services init.",
            )
        )
    else:
        try:
            compose_config = load_yaml(compose_file.read_text()) or {}
            compose_ok = isinstance(compose_config, dict)
            results.append(
                DiagnosticResult(
                    "project.compose",
                    "Project",
                    DiagnosticStatus.OK if compose_ok else DiagnosticStatus.FAIL,
                    ".phlo/docker-compose.yml parsed"
                    if compose_ok
                    else ".phlo/docker-compose.yml must contain a mapping",
                    None if compose_ok else "Run phlo services init --force.",
                )
            )
        except (OSError, yaml.YAMLError) as exc:
            results.append(
                DiagnosticResult(
                    "project.compose",
                    "Project",
                    DiagnosticStatus.FAIL,
                    ".phlo/docker-compose.yml could not be read or parsed",
                    "Run phlo services init --force.",
                    {"error": str(exc)} if verbose else {},
                )
            )
    path = env_defaults_path(phlo_dir)
    filename = path.relative_to(phlo_dir).as_posix()
    results.append(
        DiagnosticResult(
            f"project.{filename}",
            "Project",
            DiagnosticStatus.OK if path.exists() else DiagnosticStatus.WARN,
            f".phlo/{filename} found" if path.exists() else f".phlo/{filename} is missing",
            None if path.exists() else "Run phlo services init.",
        )
    )
    results.append(_secrets_diagnostic(phlo_dir, verbose))
    return results


def _object_store_diagnostic(verbose: bool) -> DiagnosticResult | None:
    """Check a bucket phlo.yaml selects is there and usable, when its provider can.

    phlo never creates a bucket outside the stack, so a missing bucket or
    refused credentials would otherwise surface as the first failed write.
    """
    from phlo.config.object_store import CheckableObjectStore, ObjectStoreUnreachable
    from phlo.exceptions import PhloConfigError
    from phlo.plugins.object_store import selected_object_store

    try:
        provider = selected_object_store()
    except PhloConfigError as exc:
        return DiagnosticResult(
            "project.object_store",
            "Project",
            DiagnosticStatus.FAIL,
            str(exc).splitlines()[0].split("): ", 1)[-1],
            "Install the package that provides the selected object store.",
        )
    if not isinstance(provider, CheckableObjectStore):
        return None
    try:
        summary = provider.check_access()
    except ObjectStoreUnreachable as exc:
        return DiagnosticResult(
            "project.object_store",
            "Project",
            DiagnosticStatus.FAIL if exc.local else DiagnosticStatus.WARN,
            str(exc),
            exc.fix,
        )
    except Exception as exc:  # a provider bug must not hide the other checks
        return DiagnosticResult(
            "project.object_store",
            "Project",
            DiagnosticStatus.FAIL,
            f"Object store check failed: {type(exc).__name__}",
            "Rerun with --verbose for the error.",
            {"error": str(exc)} if verbose else {},
        )
    return DiagnosticResult("project.object_store", "Project", DiagnosticStatus.OK, summary)


def _write_audit_publish_diagnostic(project_dir: Path) -> DiagnosticResult | None:
    """Say that write-audit-publish is possible and off; it is a choice, so never a warning."""
    from phlo.wap_offer import offered_by

    try:
        catalog = offered_by(project_dir)
    except Exception:  # a broken phlo.yaml or package has a check of its own
        return None
    if catalog is None:
        return None
    return DiagnosticResult(
        "project.write_audit_publish",
        "Project",
        DiagnosticStatus.OK,
        f"write-audit-publish is off, and {catalog} can do it: "
        "`phlo settings set wap.enabled=true` checks new data before anyone sees it",
    )


def _backup_schedule_diagnostic(project_dir: Path) -> DiagnosticResult | None:
    """Report a scheduled backup that failed or missed its slot; None when unscheduled."""
    from phlo.backup.overview import schedule_report
    from phlo.config.project import load_backup_config

    try:
        report = schedule_report(project_dir, load_backup_config(project_dir))
    except ValueError:
        return None
    state, expression = report["state"], report.get("schedule")
    if state == "off":
        return None
    if problem := report.get("problem"):
        return DiagnosticResult(
            "backup.schedule",
            "Project",
            DiagnosticStatus.WARN,
            problem,
            "See `phlo upkeep`.",
        )
    last = report.get("last_run") or {}
    if state == "ok":
        return DiagnosticResult(
            "backup.schedule",
            "Project",
            DiagnosticStatus.OK,
            f"scheduled backups ({expression}) are on time",
        )
    if state == "never_run":
        return DiagnosticResult(
            "backup.schedule",
            "Project",
            DiagnosticStatus.WARN,
            f"backup.schedule is {expression} but no scheduled backup has succeeded yet",
            "Check `phlo backup schedule status`.",
        )
    message = (
        f"the last scheduled backup failed: {last.get('error')}"
        if state == "failed"
        else f"no scheduled backup has succeeded since {report.get('missed_since')}"
    )
    return DiagnosticResult(
        "backup.schedule",
        "Project",
        DiagnosticStatus.FAIL,
        message,
        "See `phlo upkeep` and `phlo backup schedule status`.",
    )


_SECRETS_CHECK = "project.secrets"


def _unreadable_secrets(exc: Exception, verbose: bool) -> DiagnosticResult:
    return DiagnosticResult(
        _SECRETS_CHECK,
        "Project",
        DiagnosticStatus.FAIL,
        "the project's secrets cannot be read",
        str(exc),
        {"error": str(exc)} if verbose else {},
    )


def _secrets_diagnostic(phlo_dir: Path, verbose: bool) -> DiagnosticResult:
    """Report where the project's secrets live and whether this machine can read them."""
    from phlo.config.project_secrets import (
        ProjectSecretsError,
        encrypted_secrets_path,
        project_provider,
        read_project_secrets,
        secrets_form,
    )

    plaintext = env_secrets_path(phlo_dir).relative_to(phlo_dir).as_posix()
    try:
        form = secrets_form(phlo_dir)
        if form == "absent":
            return DiagnosticResult(
                f"project.{plaintext}",
                "Project",
                DiagnosticStatus.WARN,
                "the project has no generated secrets",
                "Run phlo services init.",
            )
        read_project_secrets(phlo_dir)
    except ProjectSecretsError as exc:
        return _unreadable_secrets(exc, verbose)
    if form == "provider":
        provider = project_provider(phlo_dir)
        return DiagnosticResult(
            _SECRETS_CHECK,
            "Project",
            DiagnosticStatus.OK,
            f"the project's secrets are in {provider.describe() if provider else 'a secret manager'}"
            " and this machine can read them",
            None,
        )
    if form == "encrypted":
        name = encrypted_secrets_path(phlo_dir).relative_to(phlo_dir).as_posix()
        return DiagnosticResult(
            f"project.{name}",
            "Project",
            DiagnosticStatus.OK,
            f".phlo/{name} found and an age key on this machine opens it",
            None,
        )
    return DiagnosticResult(
        f"project.{plaintext}",
        "Project",
        DiagnosticStatus.OK,
        f".phlo/{plaintext} holds the project's secrets (not encrypted, not committed)",
        None,
    )


def _collect_service_plugin_failures() -> list[dict[str, str]]:
    from phlo.plugins.discovery._plugin_loading import discover_plugins

    failures: list[dict[str, str]] = []
    discover_plugins(
        plugin_type="service",
        auto_register=False,
        failure_level="debug",
        failure_sink=failures,
    )
    return failures


def check_discovery(*, verbose: bool = False) -> list[DiagnosticResult]:
    """Check plugin entry-point loading and service discovery."""
    results: list[DiagnosticResult] = []
    try:
        failures = _collect_service_plugin_failures()
    except Exception as exc:
        failures = []
        results.append(
            DiagnosticResult(
                "discovery.entry_points",
                "Discovery",
                DiagnosticStatus.WARN,
                "Could not inspect service plugin entry points",
                "Run phlo doctor --verbose to inspect the discovery exception.",
                {"error": str(exc), "type": type(exc).__name__} if verbose else {},
            )
        )
    if failures:
        results.append(
            DiagnosticResult(
                "discovery.entry_points",
                "Discovery",
                DiagnosticStatus.FAIL,
                f"{show.count(len(failures), 'service plugin entry point')} failed to load",
                "Run phlo doctor --verbose to inspect failed plugin entry points.",
                {"failures": failures} if verbose else {},
            )
        )

    try:
        services = _get_service_discovery_class()().discover()
    except Exception as exc:
        results.append(
            DiagnosticResult(
                "discovery.services",
                "Discovery",
                DiagnosticStatus.FAIL,
                "Service discovery failed",
                "Run phlo doctor --verbose to inspect the discovery exception.",
                {"error": str(exc), "type": type(exc).__name__} if verbose else {},
            )
        )
        return results
    results.append(
        DiagnosticResult(
            "discovery.services",
            "Discovery",
            DiagnosticStatus.OK,
            f"Discovered {len(services)} services",
        )
    )
    return results


def _project_name() -> str:
    from phlo.cli.infrastructure.utils import get_project_name

    return get_project_name()


def _collect_port_mappings() -> list[PortMapping]:
    from phlo.cli.commands.services import ports as ports_module

    phlo_dir = Path.cwd() / ".phlo"
    if not phlo_dir.exists():
        return []
    config_file = Path.cwd() / "phlo.yaml"
    config = read_project_document(config_file.parent) if config_file.exists() else {}
    env = ports_module._load_environment(phlo_dir, config)
    services = _get_service_discovery_class()().discover()
    running = ports_module._get_running_container_ports(_project_name())
    _, disabled = ports_module.get_enabled_disabled_service_names(config)
    service_overrides = (
        config.get("services", {}) if isinstance(config.get("services"), dict) else {}
    )
    traefik = ports_module._get_active_traefik_context(
        services,
        env,
        running,
        disabled,
        service_overrides,
    )
    service_routes = ports_module._get_service_routes(services, traefik)
    mappings: list[PortMapping] = []
    for service in services.values():
        if service.name in disabled:
            continue
        service_override = service_overrides.get(service.name, {})
        mappings.extend(
            ports_module._get_service_ports(
                service,
                env,
                running,
                True,
                service_override=service_override if isinstance(service_override, dict) else None,
                service_routes=service_routes,
            )
        )
    return ports_module.behind_proxy(mappings, services)


def check_ports(*, verbose: bool = False) -> list[DiagnosticResult]:
    """Check configured service ports for running-service conflicts."""
    try:
        mappings = _collect_port_mappings()
    except Exception as exc:
        return [
            DiagnosticResult(
                "ports.resolve",
                "Ports",
                DiagnosticStatus.WARN,
                "Could not resolve configured service ports",
                "Run phlo services ports for focused port diagnostics.",
                {"error": str(exc)} if verbose else {},
            )
        ]
    by_port: dict[int, list[PortMapping]] = defaultdict(list)
    for mapping in mappings:
        # Every page behind the ingress has the ingress's port.
        if mapping.status != "Running" or mapping.source == "proxy":
            continue
        by_port[mapping.host_port].append(mapping)
    conflicts = {port: items for port, items in by_port.items() if len(items) > 1}
    if conflicts:
        rendered = "; ".join(
            f"{port}: {', '.join(item.service for item in items)}"
            for port, items in sorted(conflicts.items())
        )
        return [
            DiagnosticResult(
                "ports.conflicts",
                "Ports",
                DiagnosticStatus.FAIL,
                f"Port conflicts detected: {rendered}",
                "Set other ports for them under env: in phlo.yaml.",
            )
        ]
    return [
        DiagnosticResult(
            "ports.conflicts", "Ports", DiagnosticStatus.OK, "No configured port conflicts"
        )
    ]


def check_live_services() -> list[DiagnosticResult]:
    """Check that the generated stack's long-running services are up and healthy."""
    compose_file = Path.cwd() / ".phlo" / "docker-compose.yml"
    if not _needs_services():
        return []
    if not compose_file.exists():
        return [
            DiagnosticResult(
                "live.services",
                "Live Services",
                DiagnosticStatus.SKIP,
                "No generated compose file found",
                "Run phlo services init before checking live services.",
            )
        ]
    try:
        compose = load_yaml(compose_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return [
            DiagnosticResult(
                "live.services",
                "Live Services",
                DiagnosticStatus.FAIL,
                f"Generated compose file is unreadable: {exc}",
                "Run phlo services init --force to regenerate it.",
            )
        ]
    services = compose.get("services") if isinstance(compose, dict) else None
    # One-shot setup jobs exit by design.
    long_running = {
        name: config
        for name, config in (services or {}).items()
        if isinstance(config, dict) and str(config.get("restart", "")).lower() != "no"
    }
    try:
        from phlo.infrastructure.container_backend import select_project_container_backend

        backend = select_project_container_backend()
        statuses = backend.project_service_statuses(_project_name(), deadline=time.monotonic() + 15)
    except (OSError, RuntimeError, subprocess.SubprocessError, click.ClickException) as exc:
        return [
            DiagnosticResult(
                "live.services",
                "Live Services",
                DiagnosticStatus.SKIP,
                f"Container status is unavailable: {exc}",
                "Start Docker or Podman, then run phlo doctor again.",
            )
        ]
    if not any(status.state.lower() == "running" for status in statuses):
        return [
            DiagnosticResult(
                "live.services",
                "Live Services",
                DiagnosticStatus.WARN,
                "The stack is not running",
                "Run phlo services start.",
            )
        ]
    # A profile service starts only on request, so one without a container was not asked for.
    created = {status.service for status in statuses}
    expected = sorted(
        name
        for name, config in long_running.items()
        if not config.get("profiles") or name in created
    )
    running = {status.service for status in statuses if status.state.lower() == "running"}
    unhealthy = {
        status.service for status in statuses if (status.health or "").lower() == "unhealthy"
    }
    problems = sorted(
        {name for name in expected if name not in running} | (unhealthy & set(expected))
    )
    if problems:
        return [
            DiagnosticResult(
                "live.services",
                "Live Services",
                DiagnosticStatus.FAIL,
                f"Not running or unhealthy: {', '.join(problems)}",
                "Run phlo services start, then phlo services logs <service> for any that stay down.",
            )
        ]
    return [
        DiagnosticResult(
            "live.services",
            "Live Services",
            DiagnosticStatus.OK,
            f"{len(expected)} long-running services are up",
        )
    ]


def run_diagnostics(*, verbose: bool = False) -> list[DiagnosticResult]:
    """Run every diagnostic check and return the combined results.

    A check that needs a secret which this machine cannot read stops there; the
    other ones still run, and the secrets are reported once.
    """
    from phlo.config.project_secrets import ProjectSecretsError

    results: list[DiagnosticResult] = []
    for check in (
        lambda: check_environment(verbose=verbose),
        lambda: check_project(verbose=verbose),
        lambda: check_discovery(verbose=verbose),
        lambda: check_ports(verbose=verbose),
        check_live_services,
    ):
        try:
            results.extend(check())
        except ProjectSecretsError as exc:
            if not any(result.id == _SECRETS_CHECK for result in results):
                results.append(_unreadable_secrets(exc, verbose))
    return results


@contextmanager
def _silence_stdout() -> Generator[None, None, None]:
    """Silence every stdout channel while diagnostics run.

    Probes and plugin imports can emit output through three layers: the fd 1
    descriptor (subprocesses and C extensions), logging handler streams, and
    `sys.stdout`. Each is redirected separately and restored on exit.
    """
    saved_stdout_fd: int | None = None
    saved_handler_streams: list[tuple[Callable[[Any], Any], Any]] = []
    with Path(os.devnull).open("w") as devnull, StringIO() as stdout_buffer:
        try:
            saved_stdout_fd = os.dup(1)
            os.dup2(devnull.fileno(), 1)
        except OSError:
            if saved_stdout_fd is not None:
                os.close(saved_stdout_fd)
            saved_stdout_fd = None

        for handler in logging.getLogger().handlers:
            stream = getattr(handler, "stream", None)
            set_stream = getattr(handler, "setStream", None)
            if stream is None or not callable(set_stream):
                continue
            saved_handler_streams.append((set_stream, stream))
            set_stream(devnull)

        try:
            with redirect_stdout(stdout_buffer):
                yield
        finally:
            for set_stream, stream in saved_handler_streams:
                set_stream(stream)
            if saved_stdout_fd is not None:
                os.dup2(saved_stdout_fd, 1)
                os.close(saved_stdout_fd)


def _run_diagnostics_quietly(*, verbose: bool = False) -> list[DiagnosticResult]:
    previous_disable_level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with _silence_stdout():
            return run_diagnostics(verbose=verbose)
    finally:
        logging.disable(previous_disable_level)


@click.command("doctor")
@click.option("--json", "output_json", is_flag=True, help="Output diagnostics as JSON.")
@click.option("--verbose", is_flag=True, help="Include exception details where available.")
@click.option(
    "--security",
    is_flag=True,
    help="Report hardening options this project has left off (read-only; never blocks).",
)
@click.option(
    "--strict",
    is_flag=True,
    help="With --security, exit non-zero when any check warns (for CI gating).",
)
def doctor_cmd(output_json: bool, verbose: bool, security: bool, strict: bool) -> None:
    """Diagnose local phlo setup and service health.

    Exits with status 1 when any diagnostic reports a failure. With
    --security, only the security advisor runs and the exit status is 0
    unless --strict is given and a check warns.
    """
    if strict and not security:
        raise click.UsageError("--strict requires --security")
    if verbose and security:
        raise click.UsageError("--verbose has no effect with --security")
    if security:
        _run_security_advisor(output_json=output_json, strict=strict)
        return
    results = _run_diagnostics_quietly(verbose=verbose)
    if output_json:
        show.raw(render_json(results))
    else:
        print_results(results, verbose=verbose)
    if any(result.status == DiagnosticStatus.FAIL for result in results):
        raise click.exceptions.Exit(1)


def _run_security_advisor(*, output_json: bool, strict: bool) -> None:
    from phlo.cli.commands import security_advisor as advisor

    previous_disable_level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with _silence_stdout():
            checks = advisor.run_advisor()
    finally:
        logging.disable(previous_disable_level)
    if output_json:
        show.raw(advisor.render_json(checks))
    else:
        advisor.print_report(checks)
    if strict and advisor.has_warnings(checks):
        raise click.exceptions.Exit(1)
