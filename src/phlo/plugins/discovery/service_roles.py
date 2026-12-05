"""Bind the roles services require to the services that provide them.

A service manifest can say which roles it fills and which it needs:

.. code-block:: yaml

    # minio/service.yaml
    provides:
      object_store:
        endpoint: http://minio:9000
        access_key: ${MINIO_ROOT_USER:-minio}

    # trino/service.yaml
    requires: [object_store]
    compose:
      environment:
        S3_ENDPOINT: "{{object_store.endpoint}}"

Selection binds each required role to one provider: a provider the project
selected (enabled or a default), otherwise the one installed provider marked
``default: true``. Binding adds the provider to the consumer's ``depends_on``
and replaces every ``{{role.key}}`` placeholder in the consumer's compose
block, configs, secrets, secret_env and env_vars defaults. Consumers never name the provider, so
swapping MinIO for RustFS is enabling one service and disabling the other.

The ``tls`` overlay is filled the same way, but a key the provider does not
declare (for example ``tls_endpoint`` on a provider without TLS support) stays
a placeholder. It only fails when the project turns internal TLS on: the overlay
then moves it into the compose block, where rendering requires every value.

Selecting two providers of one role is ambiguous and fails; so does a role
with no provider, or a placeholder for a role the service does not require.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from typing import Any

from phlo.plugins.discovery._service_definition import ServiceDefinition

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\.([A-Za-z0-9_]+)\s*\}\}")


class ServiceRoleError(ValueError):
    """Raised when a required role has no provider, or more than one."""


class RoleBinder:
    """Choose providers for roles and rewrite consumers to use them."""

    def __init__(
        self,
        requested: Iterable[ServiceDefinition],
        available: Iterable[ServiceDefinition],
        *,
        excluded: Collection[str] = (),
    ) -> None:
        self._requested = list(requested)
        self._available = [service for service in available if service.name not in excluded]
        self._bound: dict[str, ServiceDefinition] = {}

    def provider(self, role: str, consumer: str) -> ServiceDefinition:
        """Return the provider bound to ``role``, choosing it on first use."""
        if role in self._bound:
            return self._bound[role]
        selected = _unique(service for service in self._requested if role in service.provides)
        if len(selected) > 1:
            # Two enabled providers can run side by side; consumers bind to the
            # default one, and only an ambiguous choice without one fails.
            defaults = [service for service in selected if service.default]
            if len(defaults) != 1:
                names = ", ".join(sorted(service.name for service in selected))
                raise ServiceRoleError(
                    f"More than one enabled service provides {role!r} ({names}) and "
                    "none is the default; remove all but one with "
                    "`phlo services remove <name>`."
                )
            selected = defaults
        if not selected:
            candidates = _unique(service for service in self._available if role in service.provides)
            # Only a default provider is chosen implicitly; any other needs enabling.
            selected = [service for service in candidates if service.default]
            if len(selected) != 1:
                names = ", ".join(sorted(service.name for service in candidates)) or "none"
                raise ServiceRoleError(
                    f"{consumer} requires a {role!r} service but none is enabled "
                    f"(installed providers: {names}); add one with "
                    "`phlo services add <name>`."
                )
        self._bound[role] = selected[0]
        return selected[0]

    def bind(self, service: ServiceDefinition) -> ServiceDefinition:
        """Return ``service`` with its roles' providers and placeholder values filled in."""
        if not service.requires:
            _reject_placeholders(service, set())
            return service
        values: dict[str, dict[str, str]] = {}
        providers: dict[str, str] = {}
        depends_on = list(service.depends_on)
        for role in service.requires:
            # A definition bound at selection already names its provider.
            provider = next(
                (
                    candidate
                    for candidate in self._requested
                    if role in candidate.provides and candidate.name in service.depends_on
                ),
                None,
            ) or self.provider(role, service.name)
            values[role] = provider.provides[role]
            providers[role] = provider.name
            if provider.name != service.name and provider.name not in depends_on:
                depends_on.append(provider.name)
        _reject_placeholders(service, set(values))

        def fill(match: re.Match[str]) -> str:
            role, key = match.groups()
            if key not in values[role]:
                raise ServiceRoleError(
                    f"{service.name} reads {{{{{role}.{key}}}}} but the {role!r} provider "
                    f"{providers[role]} does not declare {key!r}."
                )
            return values[role][key]

        def substitute(value: Any) -> Any:
            return _transform_strings(value, lambda text: _PLACEHOLDER.sub(fill, text))

        def fill_if_declared(match: re.Match[str]) -> str:
            role, key = match.groups()
            return values[role].get(key, match.group(0))

        return replace(
            service,
            depends_on=depends_on,
            compose=substitute(service.compose),
            configs=substitute(service.configs),
            secrets=substitute(service.secrets),
            secret_env=substitute(service.secret_env),
            env_vars=substitute(service.env_vars),
            tls=_transform_strings(
                service.tls, lambda text: _PLACEHOLDER.sub(fill_if_declared, text)
            ),
        )


def _unique(services: Iterable[ServiceDefinition]) -> list[ServiceDefinition]:
    seen: dict[str, ServiceDefinition] = {}
    for service in services:
        seen.setdefault(service.name, service)
    return list(seen.values())


def _transform_strings(value: Any, transform: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, dict):
        return {key: _transform_strings(item, transform) for key, item in value.items()}
    if isinstance(value, list):
        return [_transform_strings(item, transform) for item in value]
    return value


def _reject_placeholders(service: ServiceDefinition, allowed: set[str]) -> None:
    found: set[str] = set()

    def collect(text: str) -> str:
        found.update(match.group(1) for match in _PLACEHOLDER.finditer(text))
        return text

    for block in (
        service.compose,
        service.configs,
        service.secrets,
        service.secret_env,
        service.env_vars,
        service.tls,
    ):
        _transform_strings(block, collect)
    undeclared = sorted(found - allowed)
    if undeclared:
        raise ServiceRoleError(
            f"{service.name} uses placeholders for {', '.join(undeclared)} without "
            "listing them under requires."
        )


__all__ = ["RoleBinder", "ServiceRoleError"]
