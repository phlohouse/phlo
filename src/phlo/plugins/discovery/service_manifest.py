"""Service package manifest resolution primitives.

Resolves a service's primary manifest and picks up sibling *-setup.yaml /
*-daemon.yaml manifests beside the plugin source, skipping already-registered
names; dependency resolution layers on top of the resolved manifests.
Imported by phlo.plugins.discovery.services and the phlo CLI services commands
(phlo.cli.commands.services.utils) to resolve service manifests.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import yaml

from phlo.plugins.discovery._plugin_loading import discover_plugins
from phlo.plugins.discovery._service_definition import ServiceDefinition, service_manifest_paths
from phlo.plugins.discovery._service_dependency_resolution import resolve_service_dependencies
from phlo.plugins.discovery._service_loading import resolve_plugin_source_path
from phlo.plugins.discovery.registry import get_global_registry
from phlo.plugins.discovery.service_roles import RoleBinder, ServiceRoleError

if TYPE_CHECKING:
    from pathlib import Path


def _is_service_yaml(filename: str) -> bool:
    return filename == "service.yaml" or filename.endswith(
        ("-setup.yaml", "-daemon.yaml", "-code.yaml")
    )


def get_registered_service_plugins() -> dict[str, Any]:
    """Return every service plugin registered in the global registry, keyed by name."""
    registry = get_global_registry()
    return {
        name: plugin
        for name in registry.list("service")
        if (plugin := registry.get("service", name)) is not None
    }


def plugin_service_definition(name: str, plugin: Any) -> ServiceDefinition:
    """The definition a service plugin gives; its name is the plugin's unless it says another."""
    source_path = resolve_plugin_source_path(plugin)
    try:
        data = plugin.service_definition
        if isinstance(data, dict):
            data = {"name": name, **data}
        return ServiceDefinition.from_dict(data, source_path)
    except (KeyError, ValueError) as exc:
        reason = f"it has no {exc}" if isinstance(exc, KeyError) else str(exc)
        raise ServiceManifestError(
            f"invalid plugin service definition ({reason})",
            service_name=name,
            source_path=source_path,
        ) from exc


def _companion_manifests(
    source_path: Path | None,
    existing_names: set[str],
) -> list[ServiceManifest]:
    if not source_path or not source_path.exists():
        return []

    manifests: list[ServiceManifest] = []
    for yaml_path in service_manifest_paths(source_path):
        if yaml_path.name == "service.yaml":
            continue
        if not _is_service_yaml(yaml_path.name):
            continue
        definition = ServiceDefinition.from_yaml(yaml_path)
        if definition.name in existing_names:
            continue
        existing_names.add(definition.name)
        manifests.append(ServiceManifest(definition=definition, source_path=yaml_path))
    return manifests


class ServiceManifestError(ValueError):
    """Raised when a service package manifest cannot be resolved."""

    def __init__(
        self,
        message: str,
        *,
        service_name: str | None = None,
        source_path: Path | None = None,
    ) -> None:
        self.message = message
        self.service_name = service_name
        self.source_path = source_path
        super().__init__(self.__str__())

    def __str__(self) -> str:
        details: list[str] = []
        if self.service_name:
            details.append(f"service={self.service_name}")
        if self.source_path:
            details.append(f"source={self.source_path}")
        if not details:
            return self.message
        return f"{self.message}: {' '.join(details)}"


@dataclass(frozen=True, slots=True)
class ServiceManifest:
    """Resolved service package manifest with source context."""

    definition: ServiceDefinition
    source_path: Path | None = None

    @property
    def name(self) -> str:
        """Service name from the underlying definition."""
        return self.definition.name


@dataclass(slots=True)
class ServiceManifestResolver:
    """Resolve service package manifests from plugins and local service directories."""

    services_dir: Path | None = None

    def resolve_plugin_manifests(self) -> list[ServiceManifest]:
        """Discover registered service plugins and build manifests from their definitions,
        including sibling setup/daemon manifests beside each plugin source.
        """
        discover_plugins(plugin_type="service", auto_register=True)
        manifests: list[ServiceManifest] = []
        names: set[str] = set()
        for name, plugin in get_registered_service_plugins().items():
            source_path = resolve_plugin_source_path(plugin)
            definition = plugin_service_definition(name, plugin)
            definition.file_validator = plugin.validate_service_file
            definition.file_generator = plugin.generate_service_files
            generate_provides = getattr(plugin, "generate_provides", None)
            if callable(generate_provides):
                definition.provides_generator = generate_provides
            if definition.name in names:
                continue
            names.add(definition.name)
            manifests.append(ServiceManifest(definition=definition, source_path=source_path))
            manifests.extend(_companion_manifests(source_path, names))
        return manifests

    def resolve_directory_manifests(self) -> list[ServiceManifest]:
        """Parse service YAML files under services_dir into manifests, skipping schema files."""
        if not self.services_dir or not self.services_dir.exists():
            return []

        manifests: list[ServiceManifest] = []
        for yaml_path in service_manifest_paths(self.services_dir):
            if ".schema" in str(yaml_path):
                continue
            if not _is_service_yaml(yaml_path.name):
                continue
            try:
                definition = ServiceDefinition.from_yaml(yaml_path)
            except FileNotFoundError:
                # A cached scan may include a manifest removed since discovery.
                continue
            except (yaml.YAMLError, KeyError, ValueError) as exc:
                raise ServiceManifestError(
                    "invalid service definition file",
                    source_path=yaml_path,
                ) from exc
            manifests.append(ServiceManifest(definition=definition, source_path=yaml_path))
        return manifests

    @staticmethod
    def expand_dependencies(
        services: list[ServiceDefinition],
        *,
        available_services: list[ServiceDefinition] | None = None,
        excluded: Collection[str] = (),
        bind_roles: bool = True,
        project_config: Mapping[str, Any] | None = None,
    ) -> list[ServiceDefinition]:
        """Expand requested definitions, preferring them over available definitions.

        Include dependencies and eligible setup companions in dependency order.
        Companions named in ``excluded`` (services the project disabled) are
        left out. With ``bind_roles`` each required role is bound to its
        provider (see :mod:`phlo.plugins.discovery.service_roles`); pass False
        for definitions whose dependencies were already bound when rendered.
        A companion with ``enabled_by`` joins only when that
        ``phlo.yaml`` key is set in ``project_config``; without a config the
        gate is not applied. A service with ``enabled_by`` and no
        ``companion_of`` joins whenever that key is set (and never without a
        config).
        """
        service_by_name = {
            service.name: _with_generated_roles(service, project_config)
            for service in [*(available_services or []), *services]
        }
        services, excluded = _apply_configured_roles(
            [service_by_name[service.name] for service in services],
            service_by_name,
            excluded,
            project_config,
        )

        selected: dict[str, ServiceDefinition] = {}
        roles = RoleBinder(
            [service_by_name[service.name] for service in services],
            service_by_name.values(),
            excluded=excluded,
            enabled=_enabled_names(project_config),
        )

        def include(service: ServiceDefinition) -> None:
            """Recursively include a service, the providers of the roles it
            requires, and everything it depends on."""
            if service.name in selected:
                return
            if bind_roles:
                service = roles.bind(service)
            selected[service.name] = service
            for dependency_name in service.depends_on:
                dependency = service_by_name.get(dependency_name)
                if dependency is not None:
                    include(dependency)

        for service in services:
            include(service_by_name[service.name])
        # A "-setup" or companion service is pulled in automatically, but only
        # when every service it serves is already part of the selection; it
        # must never drag in services that were not requested.

        def serves(service: ServiceDefinition) -> list[str]:
            if service.companion_of:
                return service.companion_of
            return service.depends_on if service.name.endswith("-setup") else []

        bootstrap_companions = [
            service
            for service in service_by_name.values()
            if serves(service)
            and service.name not in excluded
            and (project_config is None or _is_enabled(service, project_config))
            and all(name in selected for name in serves(service))
        ]
        # A service gated only by ``enabled_by`` (no companion_of) is an opt-in
        # service: it joins whenever its phlo.yaml key is set.
        bootstrap_companions.extend(
            service
            for service in service_by_name.values()
            if service.enabled_by is not None
            and not service.companion_of
            and service.name not in excluded
            and project_config is not None
            and _is_enabled(service, project_config)
        )
        for companion in bootstrap_companions:
            if companion.name not in selected:
                selected[companion.name] = roles.bind(companion) if bind_roles else companion

        return resolve_service_dependencies(list(selected.values()))


def _apply_configured_roles(
    services: list[ServiceDefinition],
    service_by_name: Mapping[str, ServiceDefinition],
    excluded: Collection[str],
    project_config: Mapping[str, Any] | None,
) -> tuple[list[ServiceDefinition], Collection[str]]:
    """Put the provider phlo.yaml picks for a role in place of every other one.

    ``object_store: {provider: s3}`` swaps the bundled MinIO (and anything else
    providing ``object_store``) for the s3 provider, without the project having
    to switch services on and off.
    """
    from phlo.config.project import configured_role_providers

    choices = {
        **_enabled_role_providers(service_by_name, project_config),
        **configured_role_providers(project_config),
    }
    if not choices:
        return services, excluded
    dropped = set(excluded)
    for role, name in choices.items():
        chosen = service_by_name.get(name)
        if chosen is None or role not in chosen.provides:
            installed = sorted(
                service.name for service in service_by_name.values() if role in service.provides
            )
            raise ServiceRoleError(
                f"phlo.yaml {role}.provider is {name!r}, but no installed service provides "
                f"{role!r} under that name (installed: {', '.join(installed) or 'none'}); "
                f"install its package, for example `uv add phlo-{name}`."
            )
        dropped.update(
            service.name
            for service in service_by_name.values()
            if role in service.provides and service.name != name
        )
        dropped.discard(name)
        # Their setup companions go with them: a bucket-creating job for MinIO
        # has nothing to do once the project's bucket lives elsewhere.
        changed = True
        while changed:
            companions = {
                service.name
                for service in service_by_name.values()
                if service.name not in dropped
                and service.name != name
                and {*service.depends_on, *service.companion_of} & dropped
            }
            changed = bool(companions)
            dropped.update(companions)
        if all(service.name != name for service in services):
            services = [*services, chosen]
    return [service for service in services if service.name not in dropped], frozenset(dropped)


def _enabled_role_providers(
    service_by_name: Mapping[str, ServiceDefinition],
    project_config: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Return the provider of each role that phlo.yaml switches on by name, when just one is.

    ``services.enabled: [seaweedfs]`` swaps the bundled MinIO for SeaweedFS,
    as an ``object_store`` block swaps it for a bucket outside the stack.
    """
    from phlo.capabilities.resolver import PICKED_BY_ENABLING

    enabled = _enabled_names(project_config) or frozenset()
    picked: dict[str, str] = {}
    for role in sorted(PICKED_BY_ENABLING):
        names = sorted(
            name
            for name in enabled
            if name in service_by_name and role in service_by_name[name].provides
        )
        if len(names) == 1:
            picked[role] = names[0]
    return picked


def _with_generated_roles(
    service: ServiceDefinition, project_config: Mapping[str, Any] | None
) -> ServiceDefinition:
    """Return ``service`` with the role values its plugin computes from phlo.yaml."""
    if service.provides_generator is None or project_config is None:
        return service
    generated = service.provides_generator(project_config)
    provides = {role: dict(values) for role, values in service.provides.items()}
    for role, values in generated.items():
        provides[role] = {**provides.get(role, {}), **dict(values)}
    return replace(service, provides=provides)


def _enabled_names(project_config: Mapping[str, Any] | None) -> frozenset[str] | None:
    """Return the services the project switched on, or None when there is no project config."""
    if project_config is None:
        return None
    from phlo.config.project import get_enabled_disabled_service_names

    enabled, disabled = get_enabled_disabled_service_names(dict(project_config))
    return frozenset(enabled - disabled)


def _is_enabled(service: ServiceDefinition, project_config: Mapping[str, Any]) -> bool:
    """True unless the service names an ``enabled_by`` key the project does not set."""
    if service.enabled_by is None:
        return True
    value: Any = project_config
    for part in service.enabled_by.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return False
        value = value[part]
    return bool(value) or value == {}
