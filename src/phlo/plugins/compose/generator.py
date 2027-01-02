"""
Compose Generator Module

Generates docker-compose.yml and .env/.env.local files from service definitions.
"""

import os
import platform
import re
import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from phlo.config.layout import env_defaults_path, env_secrets_path
from phlo.config_schema import parse_service_override
from phlo.logging import get_logger
from phlo.plugins.base.image_build import ImageBuildContribution
from phlo.plugins.compose.artifacts import HOST_IDENTITY_LABEL, files_in, render_shared_gitignore
from phlo.plugins.compose.env import (
    generate_env as _generate_env,
)
from phlo.plugins.compose.env import (
    generate_env_local as _generate_env_local,
)
from phlo.plugins.compose.gateway import apply_sign_in_gateway
from phlo.plugins.compose.git_source import built_here
from phlo.plugins.compose.image_build import (
    contributed_build_args,
    contributions_for,
    extension_point,
    image_build_contributions,
)
from phlo.plugins.compose.limits import ContainerLimits, apply_container_limits
from phlo.plugins.compose.ports import strip_proxied_host_ports
from phlo.plugins.compose.project_state import apply_state_label, project_state_paths
from phlo.plugins.compose.secret_env import (
    PROJECT_SECRETS_NAME,
    PROJECT_SECRETS_PATH,
    PROJECT_SECRETS_VARIABLE,
    apply_secret_env,
    label_secrets_revision,
    secret_file_owner,
)
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.compose.tls import TLS_SETUP_SERVICE
from phlo.plugins.discovery.internal_services import INTERNAL_LABEL
from phlo.plugins.discovery.regulated_support import REGULATED_LABEL
from phlo.plugins.discovery.service_roles import RoleBinder
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.yaml_writer import dump_yaml

logger = get_logger(__name__)


_PRODUCTION_CREDENTIAL_DEFAULTS = {
    "POSTGRES_USER": "phlo",
    "POSTGRES_PASSWORD": "phlo",
    "MINIO_ROOT_USER": "minio",
    "MINIO_ROOT_PASSWORD": "minio123",
}
# The variable a service container reads its own service name from.
SERVICE_NAME_VARIABLE = "PHLO_SERVICE_NAME"
# Project lock metadata staged into the generated build context for uv-managed
# projects; kept out of version control because the project root owns the
# source of truth (see `phlo services init`).
UV_LOCK_METADATA_FILES = ("pyproject.toml", "uv.lock")
_EMPTY_DEFAULT_ENVIRONMENT_EXPRESSION = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*):-\}$")


def _label_what_the_checks_read(config: dict[str, Any], service: ServiceDefinition) -> None:
    """Say on the container what its definition says about who may reach it and regulated mode.

    A service that says nothing about regulated mode gets no label of it, also when its
    own labels hold one: that would be a service vouching for itself from phlo.yaml.
    """
    stamped = {
        INTERNAL_LABEL: "true" if service.internal else None,
        REGULATED_LABEL: service.regulated.label if service.regulated else None,
    }
    labels = config.get("labels")
    if isinstance(labels, list):
        labels = dict(str(label).partition("=")[::2] for label in labels)
    labels = dict(labels or {})
    labels.pop(REGULATED_LABEL, None)
    labels.update({name: value for name, value in stamped.items() if value is not None})
    if labels:
        config["labels"] = labels
    else:
        config.pop("labels", None)


def _loopback_port(port: str) -> str:
    """Bind an implicit host port to loopback without changing explicit host IPs."""
    separators = re.sub(r"\$\{[^}]+\}", "PORT", port).count(":")
    if separators == 0:
        return f"127.0.0.1::{port}"
    if separators == 1:
        return f"127.0.0.1:{port}"
    return port


def _collect_top_level(compose: dict[str, Any], service: ServiceDefinition) -> None:
    """Merge a service's top-level networks, secrets and configs into the stack."""
    for key, declared in (
        ("networks", service.networks),
        ("secrets", service.secrets),
        ("configs", service.configs),
    ):
        for name, definition in declared.items():
            collected = compose.setdefault(key, {})
            if name in collected and collected[name] != definition:
                raise ValueError(f"conflicting {key[:-1]} definition: {name}")
            collected[name] = definition


def _run_what_others_need(services: dict[str, Any]) -> None:
    """Put each service in the profiles of the services that need it, or in none.

    Compose refuses a stack where a service that runs needs one of a profile that is off.
    """
    pending = list(services)
    while pending:
        needy = services[pending.pop()]
        needs = needy.get("depends_on") or {}
        for name in needs:
            needed = services.get(name, {})
            how = needs[name] if isinstance(needs, dict) else {}
            if "profiles" not in needed or not how.get("required", True):
                continue
            own = needed["profiles"]
            if "profiles" not in needy:
                del needed["profiles"]
            elif added := [profile for profile in needy["profiles"] if profile not in own]:
                needed["profiles"] = [*own, *added]
            else:
                continue
            pending.append(name)


def _join_project_code_networks(compose: dict[str, Any], services: list[ServiceDefinition]) -> None:
    """Attach services that run project code to the networks offered to them.

    A service such as a read-only Docker proxy keeps its network internal and
    lists it in ``project_code_networks``; only the ``phlo_dev`` services
    (Dagster and the API, which run the project's code) join it.
    """
    offered = [name for service in services for name in service.project_code_networks]
    if not offered:
        return
    for service in services:
        if not service.phlo_dev:
            continue
        config = compose["services"].get(service.name)
        if config is None:
            continue
        networks = config.get("networks")
        if networks is None:
            # A service without networks is on the default one; keep it there.
            networks = {"default": {}}
        elif isinstance(networks, list):
            networks = {name: {} for name in networks}
        for name in offered:
            networks.setdefault(name, {})
        config["networks"] = networks


def _secret_env_declaration(
    service: ServiceDefinition, env_values: Mapping[str, Any]
) -> dict[str, Any]:
    """The service's secret_env with each conditional block whose trigger is set."""
    declaration = dict(service.secret_env)
    conditional = declaration.pop("conditional_variables", None) or {}
    variables = dict(declaration.get("variables") or {})
    for trigger, entries in conditional.items():
        if ComposeGenerator._trigger_is_set(env_values.get(str(trigger), "")) and isinstance(
            entries, dict
        ):
            variables.update(entries)
    declaration["variables"] = variables
    return declaration


def _apply_credential_files(
    compose: dict[str, Any],
    service: ServiceDefinition,
    output_dir: Path,
    env_values: Mapping[str, Any],
) -> None:
    """Deliver the service's credentials as files rather than Compose environment."""
    if service.phlo_dev and not service.secret_env:
        raise ValueError(
            f"{service.name}: phlo_dev services must declare secret_env "
            "so project secrets reach the process without Compose environment"
        )
    service_config = compose["services"][service.name]
    project_secrets = [
        item
        for item in service_config.get("secrets", [])
        if isinstance(item, dict) and item.get("source") == PROJECT_SECRETS_NAME
    ]
    if project_secrets:
        # The CLI exports the project's secrets (decrypted when encrypted) as
        # one variable when it runs Compose, so no plaintext file is needed.
        compose.setdefault("secrets", {})[PROJECT_SECRETS_NAME] = {
            "environment": PROJECT_SECRETS_VARIABLE
        }
        uid, gid = secret_file_owner(service.secret_env.get("user"), service_config)
        for item in project_secrets:
            item.update({"uid": uid, "gid": gid, "mode": 0o400})
    declaration = _secret_env_declaration(service, env_values)
    if declaration["variables"]:
        name, definition = apply_secret_env(service.name, declaration, service_config)
        compose.setdefault("configs", {})[name] = definition
    label_secrets_revision(service_config)


def _make_healthcheck_portable(config: dict[str, Any]) -> None:
    """Render an exec-form healthcheck with whitespace in an argument as CMD-SHELL.

    Podman's Docker-compatible API, which docker-compose uses as Podman's compose
    provider, splits exec-form healthcheck arguments on whitespace, so
    ``["CMD", "python", "-c", "import sys; ..."]`` runs ``python -c import`` and
    the service never turns healthy. The same command quoted for ``/bin/sh``
    runs identically on Docker and Podman.
    """
    healthcheck = config.get("healthcheck")
    if not isinstance(healthcheck, dict):
        return
    test = healthcheck.get("test")
    if (
        isinstance(test, list)
        and len(test) > 1
        and test[0] == "CMD"
        and any(re.search(r"\s", str(arg)) for arg in test[1:])
    ):
        healthcheck["test"] = ["CMD-SHELL", shlex.join(str(arg) for arg in test[1:])]


# Docker probes a starting container every ``start_interval`` until its first
# success, then every ``interval``. Without these, a service declaring a 30 s
# interval and no start period was first seen healthy up to 30 s after it was
# ready, and every service waiting on it waited too.
STARTING_HEALTH_INTERVAL = "1s"
DEFAULT_HEALTH_START_PERIOD = "30s"


def _poll_health_quickly_while_starting(config: dict[str, Any]) -> None:
    """Probe a starting service every second, so dependants start once it is ready.

    Only the start-up phase changes: once the service is healthy it is probed
    at its declared ``interval`` with its declared ``retries``. A service with
    no ``start_period`` gets a 30 s one, because Docker uses ``start_interval``
    only inside it. Failed probes inside a start period are not counted, so
    such a service that never comes up is reported unhealthy up to 30 s later
    than before (dependants wait for healthy either way). Values a service or
    the user declares are kept. The healthcheck is copied first: it can be the
    service definition's own dictionary, which later renders reuse.
    """
    healthcheck = config.get("healthcheck")
    if not isinstance(healthcheck, dict) or healthcheck.get("disable"):
        return
    test = healthcheck.get("test")
    if not test or test == ["NONE"]:
        return
    healthcheck = config["healthcheck"] = dict(healthcheck)
    healthcheck.setdefault("start_period", DEFAULT_HEALTH_START_PERIOD)
    healthcheck.setdefault("start_interval", STARTING_HEALTH_INTERVAL)


def _name_service(config: dict[str, Any], name: str) -> None:
    """Have a service that runs phlo report itself by its own name.

    Logs, telemetry and OpenTelemetry resources otherwise all say "phlo",
    so the services of a stack cannot be told apart. A name the service's
    manifest or the user's override already sets is kept.
    """
    environment = config.setdefault("environment", {})
    if isinstance(environment, dict):
        environment.setdefault(SERVICE_NAME_VARIABLE, name)
    elif isinstance(environment, list) and not any(
        isinstance(entry, str) and entry.split("=", 1)[0] == SERVICE_NAME_VARIABLE
        for entry in environment
    ):
        environment.append(f"{SERVICE_NAME_VARIABLE}={name}")


class ComposeGenerator:
    """Generates docker-compose.yml from service definitions."""

    def __init__(self, discovery: ServiceDiscovery, host_identity: tuple[int, int] | None = None):
        """Initialize with a service discovery instance.

        ``host_identity`` is the in-container user and group that own host
        project files, as reported by the selected container backend; it
        defaults to the host UID and GID.
        """
        self.discovery = discovery
        # What installed packages add to extensible images; set per generation.
        self.image_contributions: tuple[ImageBuildContribution, ...] = ()
        self.project_state: list[str] = []
        self.host_identity = host_identity
        self.limits = ContainerLimits()

    def generate_compose(
        self,
        services: list[ServiceDefinition],
        output_dir: Path,
        dev_mode: bool = False,
        service_dev_mode: bool = False,
        phlo_src_path: str | None = None,
        user_overrides: dict[str, Any] | None = None,
        env_values: Mapping[str, Any] | None = None,
        deployment_profile: Literal["development", "production"] = "development",
        publish_all_interfaces: bool = False,
        proxy_only: bool = False,
        container_limits: ContainerLimits | None = None,
    ) -> str:
        """Generate docker-compose.yml content for the given services.
        dev_mode adds phlo source mounts for dev services and
        service_dev_mode applies per-service ``dev:`` overrides; neither is
        allowed with the "production" deployment profile. ``container_limits``
        are the project's stack-wide log and memory settings (defaults when
        omitted).
        """
        self.limits = container_limits or ContainerLimits()
        self.image_contributions = image_build_contributions(output_dir.parent)
        self.project_state = project_state_paths(output_dir.parent)
        if deployment_profile == "production" and (dev_mode or service_dev_mode):
            raise ValueError(
                "production deployment profile cannot use dev_mode or service_dev_mode"
            )

        # Selection normally binds roles already; binding again is a no-op for
        # those and keeps direct callers from emitting {{role.key}} placeholders.
        discover = getattr(self.discovery, "discover", None)
        available = list(discover().values()) if callable(discover) else services
        roles = RoleBinder(services, available)
        services = [roles.bind(service) for service in services]
        # Sort services by dependencies
        sorted_services = self.discovery.resolve_dependencies(services)
        user_overrides = user_overrides or {}
        env_values = env_values or {}
        api_env = user_overrides.get("phlo-api", {}).get("environment", {})
        development_identity = str(
            api_env.get("PHLO_AUTH_DEV_MODE", env_values.get("PHLO_AUTH_DEV_MODE", ""))
        ).lower() in {"1", "true"}
        if development_identity:
            exposures = [
                reason
                for active, reason in (
                    (deployment_profile == "production", "the production deployment profile"),
                    (publish_all_interfaces, "ports published on all interfaces"),
                    (
                        str(env_values.get("PHLO_ENVIRONMENT", "development")).lower()
                        not in {"dev", "development", "local", "test"},
                        "a non-development PHLO_ENVIRONMENT",
                    ),
                )
                if active
            ]
            if exposures:
                # An explicit development identity is the user's choice; honour it loudly.
                logger.warning(
                    "development_authentication_exposed",
                    exposures=exposures,
                    message=(
                        "PHLO_AUTH_DEV_MODE is enabled with "
                        + ", ".join(exposures)
                        + ": anyone who can reach this stack is signed in as the "
                        "local dev user with admin privileges."
                    ),
                )

        compose: dict[str, Any] = {"services": {}}

        # External providers (a cloud bucket) run outside the stack: they fill
        # roles for the services below but have no container of their own.
        sorted_services = [service for service in sorted_services if not service.external]
        for service in sorted_services:
            _collect_top_level(compose, service)
            # Get user override for this service (if any)
            service_override = user_overrides.get(service.name, {})

            compose["services"][service.name] = self._build_service_config(
                service,
                output_dir,
                dev_mode=dev_mode,
                service_dev_mode=service_dev_mode,
                phlo_src_path=phlo_src_path,
                user_override=service_override,
                env_values=env_values,
            )
            _label_what_the_checks_read(compose["services"][service.name], service)
            if service.phlo_dev:
                _name_service(compose["services"][service.name], service.name)
            _apply_credential_files(compose, service, output_dir, env_values or {})
            if not publish_all_interfaces and "ports" in compose["services"][service.name]:
                config = compose["services"][service.name]
                config["ports"] = [_loopback_port(port) for port in config["ports"]]
            if deployment_profile == "production":
                self._apply_production_profile(service, compose["services"][service.name])
            if development_identity and service.name in {"phlo-api", "observatory"}:
                ports = compose["services"][service.name].get("ports", [])
                if any(
                    not isinstance(port, str) or not port.startswith(("127.0.0.1:", "[::1]:"))
                    for port in ports
                ):
                    logger.warning(
                        "development_authentication_ports_not_loopback",
                        service=service.name,
                        message=(
                            f"{service.name} publishes ports beyond loopback while "
                            "PHLO_AUTH_DEV_MODE is enabled: anyone who can reach this host "
                            "is signed in as the local dev user."
                        ),
                    )

        _run_what_others_need(compose["services"])
        _join_project_code_networks(compose, sorted_services)
        apply_sign_in_gateway(
            compose, sorted_services, publish_all_interfaces=publish_all_interfaces
        )
        if proxy_only:
            strip_proxied_host_ports(compose, sorted_services)

        if deployment_profile == "production":
            self._validate_workload_identity_references(env_values or {})

        named_volumes = self._collect_named_volumes(compose["services"].values())
        if named_volumes:
            compose["volumes"] = {name: {} for name in sorted(named_volumes)}

        # Add header comment with dev mode flag for stale detection
        dev_mode_str = "true" if dev_mode else "false"
        header = f"""# The project's services
# Generated by: phlo services init
# Dev mode: {dev_mode_str}
# Modify phlo.yaml (env:) for defaults; change secrets with `phlo secrets set`

"""
        return header + dump_yaml(compose)

    def _apply_production_profile(self, service: ServiceDefinition, config: dict[str, Any]) -> None:
        """Apply the bounded production network and credential posture."""
        if service.name in {"phlo-api", "observatory"}:
            config.pop("ports", None)
        if service.internal:
            config.pop("ports", None)
            self._remove_traefik_labels(config)
        self._require_production_credentials(config)

    def _validate_workload_identity_references(self, env_values: Mapping[str, str]) -> None:
        """Reject shared or default/root workload credentials in production rendering.

        Uses the neutral workload-identity matrix so core never parses provider
        internals. Missing references are reported by the production preflight;
        this rendering check fails fast on refs that are present but insecure.
        """
        from phlo.security.workload_identities import evaluate_workload_identity_references

        failed = [
            evaluation
            for evaluation in evaluate_workload_identity_references(env_values)
            if not evaluation.passed and (evaluation.insecure_default or evaluation.shared_with)
        ]
        if failed:
            rendered = "; ".join(evaluation.message() for evaluation in failed)
            raise ValueError(
                f"production workload identities are not distinct or secure: {rendered}"
            )

    def _remove_traefik_labels(self, config: dict[str, Any]) -> None:
        """Remove public Traefik routes while retaining unrelated service labels."""
        labels = config.get("labels")
        if isinstance(labels, dict):
            config["labels"] = {
                key: value for key, value in labels.items() if not str(key).startswith("traefik.")
            }
        elif isinstance(labels, list):
            config["labels"] = [
                label
                for label in labels
                if not isinstance(label, str) or not label.startswith("traefik.")
            ]

    def _required_credential_expression(self, variable: str) -> str:
        return f"${{{variable}:?phlo production requires {variable}}}"

    def _require_production_environment_assignment(self, value: Any) -> Any:
        """Normalize a protected list-form environment assignment."""
        if isinstance(value, str):
            variable, separator, _assigned_value = value.partition("=")
            if variable in _PRODUCTION_CREDENTIAL_DEFAULTS and (separator or value == variable):
                return f"{variable}={self._required_credential_expression(variable)}"
        return self._require_production_credentials(value)

    def _require_production_credentials(self, value: Any) -> Any:
        """Replace bundled credential fallbacks with Compose required-variable syntax.

        Rewrites happen in place on the generated config. Two shapes carry
        credentials: dict/list entries keyed or assigned by variable name, and
        string interpolation with a bundled default (``${VAR:-default}``). Both
        are converted to ``${VAR:?...}`` so Compose fails the stack instead of
        silently starting with a known default password.
        """
        if isinstance(value, dict):
            for key, nested_value in value.items():
                if key in _PRODUCTION_CREDENTIAL_DEFAULTS:
                    value[key] = self._required_credential_expression(key)
                elif key == "environment" and isinstance(nested_value, list):
                    value[key] = [
                        self._require_production_environment_assignment(item)
                        for item in nested_value
                    ]
                else:
                    value[key] = self._require_production_credentials(nested_value)
            return value
        if isinstance(value, list):
            return [self._require_production_credentials(item) for item in value]
        if not isinstance(value, str):
            return value

        for variable, default in _PRODUCTION_CREDENTIAL_DEFAULTS.items():
            bundled = f"${{{variable}:-{default}}}"
            if bundled in value:
                required = self._required_credential_expression(variable)
                value = value.replace(bundled, required)
        return value

    def _collect_named_volumes(self, services: Any) -> set[str]:
        """Collect named service volumes that need top-level compose declarations."""
        named_volumes: set[str] = set()
        for service in services:
            for volume in service.get("volumes", []):
                name = self._named_volume_from_mount(volume)
                if name:
                    named_volumes.add(name)
        return named_volumes

    def _named_volume_from_mount(self, volume: Any) -> str | None:
        """Return the named volume source for a mount, if any."""
        if isinstance(volume, dict):
            source = volume.get("source")
            return source if volume.get("type") == "volume" and isinstance(source, str) else None
        if not isinstance(volume, str) or ":" not in volume:
            return None

        # Check for Windows drive-letter prefix (e.g., "C:\path")
        if len(volume) >= 2 and volume[0].isalpha() and volume[1] == ":":
            return None

        source = volume.split(":", 1)[0]
        if not source:
            return None
        if source.startswith((".", "/", "~", "$", "{")):
            return None
        if source.startswith("${"):
            return None

        return source

    def _build_service_config(
        self,
        service: ServiceDefinition,
        output_dir: Path,
        dev_mode: bool = False,
        service_dev_mode: bool = False,
        phlo_src_path: str | None = None,
        user_override: dict[str, Any] | None = None,
        env_values: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the docker-compose configuration for one service, applying
        optional user overrides from phlo.yaml and conditional settings from
        effective environment values.
        """
        config = self._service_image_config(service, output_dir, env_values)
        self._apply_compose_config(config, service)
        self._apply_source_mount(config, service, dev_mode, phlo_src_path)
        if service_dev_mode and service.dev:
            self._apply_dev_overrides(config, service, output_dir)
        if service.phlo_dev:
            self._apply_project_env_files(config, output_dir)
        self._apply_compose_extras(config, service)
        apply_state_label(config, self.project_state)
        self._apply_host_identity(config, service)
        self._apply_dependencies(config, service)
        self._apply_conditional_environment(config, service.compose, env_values or {})
        self._remove_windows_quoted_empty_environment_values(config, env_values or {})
        # User overrides remain last so they take precedence over every phase.
        self._apply_user_overrides(config, user_override or {})
        override = (
            parse_service_override(user_override).model_dump(exclude_none=True)
            if user_override
            else {}
        )
        apply_container_limits(config, override, self.limits)
        _make_healthcheck_portable(config)
        _poll_health_quickly_while_starting(config)
        return config

    def _service_image_config(
        self,
        service: ServiceDefinition,
        output_dir: Path,
        env_values: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        config: dict[str, Any] = {}

        # Image or build
        if service.image:
            config["image"] = service.image
        if service.build:
            # Determine build context
            context = service.build.get("context", ".")
            if context == "source" and service.source_path:
                # Use the service's source directory as build context
                context = str(service.source_path)
            if isinstance(context, str):
                context_path = Path(context)
                if context_path.is_absolute():
                    context = os.path.relpath(context_path, output_dir)
            build_config: dict[str, Any] = {"context": context}
            if service.build.get("dockerfile"):
                build_config["dockerfile"] = service.build["dockerfile"]
            if service.build.get("args"):
                build_config["args"] = service.build["args"]
            config["build"] = build_config
            # Packages that extend this image (a native engine compiled in, say)
            # make it differ from the published one, so it must be built here:
            # Compose would otherwise pull the published image and skip them.
            contributed = contributions_for(
                extension_point(service.build), self.image_contributions
            )
            if contributed:
                build_config["args"] = {
                    **(build_config.get("args") or {}),
                    **contributed_build_args(contributed),
                }
            config.update(
                built_here(
                    service.build, service.image or service.name, contributed, env_values or {}
                )
            )
        return config

    def _apply_compose_config(self, config: dict[str, Any], service: ServiceDefinition) -> None:
        # Profile (if not default)
        if service.profile:
            config["profiles"] = [service.profile]

        # Compose configuration
        compose = service.compose

        config["restart"] = compose.get("restart", "unless-stopped")

        for key in ("user", "container_name", "labels", "environment", "ports"):
            if compose.get(key):
                value = compose[key]
                if key == "environment" and isinstance(value, (dict, list)):
                    config[key] = value.copy()
                else:
                    config[key] = value

        if compose.get("volumes"):
            config["volumes"] = list(compose["volumes"])  # Copy to avoid mutation
        else:
            config["volumes"] = []

    def _apply_compose_extras(self, config: dict[str, Any], service: ServiceDefinition) -> None:
        compose = service.compose
        handled_compose_keys = {
            "restart",
            "volumes",
            "command",
            "entrypoint",
            "healthcheck",
            "profiles",
            "env_file",
            "build",
            "depends_on",
            "conditional_environment",
        }
        handled_compose_keys.update(
            key
            for key in ("user", "container_name", "labels", "environment", "ports")
            if compose.get(key)
        )
        for key in ("command", "entrypoint", "healthcheck"):
            if compose.get(key):
                config[key] = compose[key]

        # Keep valid Compose options that have no special generator handling.
        for key, value in compose.items():
            if key not in handled_compose_keys and value is not None:
                config[key] = value

    def _apply_source_mount(
        self,
        config: dict[str, Any],
        service: ServiceDefinition,
        dev_mode: bool,
        phlo_src_path: str | None,
    ) -> None:
        # Dev mode: inject phlo source mount and project directory for dependency sync
        if dev_mode and service.phlo_dev and phlo_src_path:
            # Mount the phlo monorepo root for editable installs inside the container.
            # `phlo_src_path` points at `.../src/phlo`, so `../..` is the repo root.
            project_mount = f"{phlo_src_path}/../..:/opt/phlo-dev:rw"
            config["volumes"].append(project_mount)
            # Do not silently reuse a published service image in a development
            # stack: it cannot include the checked-out adapter's runtime
            # dependencies. With no explicit image Compose builds the generated
            # Dockerfile before starting the mounted source tree.
            config.pop("image", None)
            config.pop("pull_policy", None)
            # Add environment variable to enable dev mode sync
            if "environment" not in config:
                config["environment"] = {}
            if isinstance(config["environment"], dict):
                config["environment"]["PHLO_DEV_MODE"] = "true"
            elif isinstance(config["environment"], list):
                config["environment"].append("PHLO_DEV_MODE=true")
            # An image that declares the build argument learns it is built for a
            # development stack (the workspace may publish extras a release lacks).
            build = config.get("build")
            if isinstance(build, dict):
                args = build.get("args")
                if isinstance(args, dict) and "PHLO_DEV_MODE" in args:
                    build["args"] = {**args, "PHLO_DEV_MODE": "true"}

        # Remove empty volumes list
        if not config["volumes"]:
            del config["volumes"]

    def _apply_project_env_files(self, config: dict[str, Any], output_dir: Path) -> None:
        # phlo_dev services run project code, so they get the project's defaults
        # and every project secret (e.g., GITHUB_TOKEN).
        # Path is relative to .phlo/ directory where docker-compose.yml lives
        # Legacy .phlo/.env and .phlo/.env.local attachments were removed in 0.19.0.
        env_paths = (env_defaults_path(output_dir), env_secrets_path(output_dir))
        legacy = [name for name in (".env", ".env.local") if (output_dir / name).is_file()]
        if legacy:
            raise ValueError(
                f"Legacy Dagster env files ({', '.join(legacy)}) were removed in 0.19.0; "
                "run phlo services migrate to move defaults to .phlo/overrides/.env "
                "and secrets to .phlo/secrets/.env."
            )
        defaults_path, secrets_path = env_paths
        if defaults_path.parent != output_dir:
            config["env_file"] = [defaults_path.relative_to(output_dir).as_posix()]
        if secrets_path.parent != output_dir:
            # Project secrets reach the container as a mounted file, not as
            # Compose environment, so `docker inspect` does not show them. The
            # service's secret_env wrapper exports them into its process.
            config.setdefault("secrets", []).append(
                {"source": PROJECT_SECRETS_NAME, "target": PROJECT_SECRETS_PATH}
            )

    def _apply_host_identity(self, config: dict[str, Any], service: ServiceDefinition) -> None:
        if service.host_identity:
            home = str(service.host_identity.get("home") or "")
            if not home.startswith("/"):
                raise ValueError(f"{service.name}: host_identity.home must be an absolute path")
            # Marks the rendered service for the host-override repair and for
            # execs, which only see the Compose file.
            labels = config.setdefault("labels", {})
            if isinstance(labels, dict):
                labels[HOST_IDENTITY_LABEL] = home
            else:
                labels.append(f"{HOST_IDENTITY_LABEL}={home}")
            if platform.system() == "Linux":
                uid, gid = self.host_identity or (os.getuid(), os.getgid())
                # Start as root so the entrypoint can install the mounted project's
                # dependencies, then drop to the host identity before the service starts.
                config.pop("user", None)
                environment = config.setdefault("environment", {})
                if isinstance(environment, dict):
                    environment.setdefault("HOME", home)
                    environment["PHLO_RUNTIME_UID"] = str(uid)
                    environment["PHLO_RUNTIME_GID"] = str(gid)
                elif isinstance(environment, list) and not any(
                    item.startswith("HOME=") for item in environment if isinstance(item, str)
                ):
                    environment.append(f"HOME={home}")
                    environment.append(f"PHLO_RUNTIME_UID={uid}")
                    environment.append(f"PHLO_RUNTIME_GID={gid}")
            else:
                config.pop("user", None)

        if service.name == "trino-audit" and platform.system() == "Linux":
            # The sink writes the audit files into a bind mount the operator reads
            # with `phlo audit queries`, so they must belong to the operator.
            uid, gid = self.host_identity or (os.getuid(), os.getgid())
            config["user"] = f"{uid}:{gid}"

        if service.name == "phlo-api" and platform.system() == "Linux":
            # The API reads project secrets (.phlo/.env, .phlo/.env.local) from
            # the read-only project mount through pydantic settings. Those files
            # are host-owned with restrictive permissions, so the
            # container must run as the generating host user to read them.
            uid, gid = self.host_identity or (os.getuid(), os.getgid())
            config["user"] = f"{uid}:{gid}"

    def _apply_dependencies(self, config: dict[str, Any], service: ServiceDefinition) -> None:
        # Dependencies
        if service.depends_on:
            depends_config: dict[str, dict[str, str]] = {}
            for dep in service.depends_on:
                dep_service = self.discovery.get_service(dep)
                if dep == TLS_SETUP_SERVICE:
                    depends_config[dep] = {"condition": "service_completed_successfully"}
                elif dep_service:
                    if dep.endswith("-setup") or dep_service.compose.get("restart") == "no":
                        depends_config[dep] = {"condition": "service_completed_successfully"}
                    elif dep_service.compose.get("healthcheck"):
                        depends_config[dep] = {"condition": "service_healthy"}
                    else:
                        depends_config[dep] = {"condition": "service_started"}
            if depends_config:
                config["depends_on"] = depends_config

    def _apply_conditional_environment(
        self,
        config: dict[str, Any],
        compose: dict[str, Any],
        env_values: Mapping[str, Any],
    ) -> None:
        """Add manifest-defined environment entries only when their trigger has a value."""
        conditional_environment = compose.get("conditional_environment", {})
        if not isinstance(conditional_environment, dict):
            return
        environment = config.get("environment")
        for trigger, entries in conditional_environment.items():
            trigger_name = str(trigger)
            if not self._trigger_is_set(env_values.get(trigger_name, "")) or not isinstance(
                entries, dict
            ):
                continue
            if environment is None:
                environment = {}
                config["environment"] = environment
            if isinstance(environment, dict):
                environment.update(entries)
            elif isinstance(environment, list):
                environment.extend(f"{key}={value}" for key, value in entries.items())

    @staticmethod
    def _normalise_optional_environment_value(value: Any) -> str:
        """Treat CMD's literal quoted-empty values as an unset optional value."""
        normalised = str(value).strip()
        return "" if normalised in {'""', "''"} else normalised

    @classmethod
    def _trigger_is_set(cls, value: Any) -> bool:
        """A conditional block's trigger is set unless empty or an off switch."""
        normalised = cls._normalise_optional_environment_value(value)
        return normalised.lower() not in {"", "off", "false", "0", "no"}

    @staticmethod
    def _is_windows_quoted_empty(value: Any) -> bool:
        """Return whether a value is CMD's literal quoted-empty representation."""
        return str(value).strip() in {'""', "''"}

    def _remove_windows_quoted_empty_environment_values(
        self, config: dict[str, Any], env_values: Mapping[str, Any]
    ) -> None:
        """Omit optional `${NAME:-}` entries set as `""` by Windows CMD.

        In CMD, `set NAME=""` stores the quote characters rather than an empty
        value. Docker Compose would otherwise pass those characters through to
        services, which makes optional integrations look partially configured.
        Only expressions with an explicitly empty fallback are removed; required
        values and non-empty defaults preserve their existing Compose behavior.
        """
        environment = config.get("environment")
        if isinstance(environment, dict):
            for key, value in list(environment.items()):
                variable = self._empty_default_variable(value)
                if (
                    variable
                    and variable in env_values
                    and self._is_windows_quoted_empty(env_values[variable])
                ):
                    del environment[key]
        elif isinstance(environment, list):
            config["environment"] = [
                entry
                for entry in environment
                if not (
                    isinstance(entry, str)
                    and "=" in entry
                    and (variable := self._empty_default_variable(entry.split("=", 1)[1]))
                    and variable in env_values
                    and self._is_windows_quoted_empty(env_values[variable])
                )
            ]

    @staticmethod
    def _empty_default_variable(value: Any) -> str | None:
        """Return the variable referenced by an exact `${NAME:-}` expression."""
        if not isinstance(value, str):
            return None
        match = _EMPTY_DEFAULT_ENVIRONMENT_EXPRESSION.fullmatch(value)
        return match.group(1) if match else None

    def _apply_user_overrides(
        self,
        config: dict[str, Any],
        user_override: dict[str, Any],
    ) -> None:
        """Apply user overrides from phlo.yaml services section.

        Override behavior:
        - ports: replaces package default
        - environment: merges (user values override package)
        - volumes: appends to package defaults
        - depends_on: replaces package default
        - command: replaces package default
        """
        if not user_override:
            return

        # `services init` reads raw project YAML, so validate it here as well as
        # in `phlo config validate` before it reaches Docker Compose.
        user_override = parse_service_override(user_override).model_dump(exclude_none=True)

        # Ports: replace
        if user_override.get("ports"):
            config["ports"] = user_override["ports"]

        # Environment: merge (user takes precedence)
        if user_override.get("environment"):
            config.setdefault("environment", {})
            if isinstance(config["environment"], list):
                # Convert list format to dict then merge
                config["environment"] = dict(
                    item.split("=", 1) for item in config["environment"] if "=" in item
                )
            config["environment"].update(user_override["environment"])

        # Volumes: append
        if user_override.get("volumes"):
            config.setdefault("volumes", [])
            config["volumes"].extend(user_override["volumes"])

        # Extra hosts: replace package defaults with explicit project routing.
        if "extra_hosts" in user_override:
            config["extra_hosts"] = list(user_override["extra_hosts"])

        # Depends on: replace
        if user_override.get("depends_on"):
            config["depends_on"] = {
                dep: {"condition": "service_started"} for dep in user_override["depends_on"]
            }

        # Command: replace
        if user_override.get("command"):
            config["command"] = user_override["command"]

        # Healthcheck: replace (for inline services)
        if user_override.get("healthcheck"):
            config["healthcheck"] = user_override["healthcheck"]

    def _apply_dev_overrides(
        self,
        config: dict[str, Any],
        service: ServiceDefinition,
        output_dir: Path,
    ) -> None:
        dev = service.dev

        # Dev build: replace image with build context
        if dev.get("build"):
            # Remove image if present (we're building from source now)
            if "image" in config:
                del config["image"]

            build_ctx = dev["build"].get("context", ".")
            # Resolve {source} placeholder
            if "{source}" in build_ctx and service.source_path:
                build_ctx = os.path.relpath(service.source_path, output_dir)

            config["build"] = {
                "context": build_ctx,
                "dockerfile": dev["build"].get("dockerfile", "Dockerfile"),
            }

        if dev.get("environment"):
            config.setdefault("environment", {})
            if isinstance(config["environment"], dict):
                config["environment"].update(dev["environment"])
        if dev.get("command"):
            config["command"] = dev["command"]
        if dev.get("entrypoint"):
            config["entrypoint"] = dev["entrypoint"]
        if dev.get("ports"):
            config["ports"] = dev["ports"]
        if dev.get("volumes"):
            config["volumes"] = [
                self._resolve_dev_volume(volume, service, output_dir) for volume in dev["volumes"]
            ]

    def _resolve_dev_volume(
        self,
        volume: str,
        service: ServiceDefinition,
        output_dir: Path,
    ) -> str:
        if not service.source_path:
            return volume
        source_path = str(os.path.relpath(service.source_path, output_dir))
        resolved = volume
        if "{source}" in resolved:
            resolved = resolved.replace("{source}", source_path)
        if "{source_path}" in resolved:
            resolved = resolved.replace("{source_path}", source_path)
        return resolved

    def generate_env(
        self,
        services: list[ServiceDefinition],
        env_overrides: dict[str, Any] | None = None,
    ) -> str:
        """Generate .env file content (non-secret defaults)."""
        return _generate_env(services, env_overrides=env_overrides)

    def generate_env_local(
        self,
        services: list[ServiceDefinition],
        env_overrides: dict[str, Any] | None = None,
        existing_values: dict[str, str] | None = None,
    ) -> str:
        """Generate .env.local file content (secrets and local overrides)."""
        return _generate_env_local(
            services, env_overrides=env_overrides, existing_values=existing_values
        )

    def copy_service_files(
        self,
        services: list[ServiceDefinition],
        output_dir: Path,
        *,
        overwrite: bool = True,
        user_overrides: dict[str, Any] | None = None,
    ) -> list[str]:
        """Validate and copy provider files with project overrides into .phlo.

        Return generated file paths relative to the output directory.
        """
        return prepare_service_files(services, output_dir, user_overrides=user_overrides).write(
            overwrite=overwrite
        )

    def generate_gitignore(self, services: list[ServiceDefinition]) -> str:
        """Generate .gitignore content for .phlo directory."""
        paths: list[str] = []
        for service in services:
            for spec in service.files or []:
                source = service.source_path / spec["source"] if service.source_path else None
                if source and source.is_dir():
                    paths.extend(
                        (Path(spec["dest"]) / path.relative_to(source)).as_posix()
                        for path in files_in(source)
                    )
                else:
                    paths.append(spec["dest"])
        return render_shared_gitignore(paths)
