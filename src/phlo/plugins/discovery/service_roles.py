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

A role listed under ``uses`` instead of ``requires`` is optional: it binds the
same way when a provider is enabled or installed, and when none is, every
setting whose value reads one of its placeholders is dropped. Dagster uses an
object store this way, so a stack whose tables live on local disk (DuckLake)
runs without MinIO.

A provider can run outside the stack (``external: true``), such as a cloud
bucket: it renders no container and never joins a consumer's ``depends_on``.
Its role values are usually project settings, so its plugin computes them from
phlo.yaml (``provides_generator``) when the selection is expanded.

Client settings are the many-provider counterpart: a service lists settings
under ``client_settings.<kind>`` and every service with ``<kind>`` in
``client_of`` receives them from each enabled provider. The API is a
``query_engine`` client, so each enabled query engine service hands it the
credentials its read-only path needs without the API naming the engine:

.. code-block:: yaml

    # clickhouse/service.yaml
    client_settings:
      query_engine:
        secret_env:
          CLICKHOUSE_PASSWORD: ${CLICKHOUSE_PASSWORD:?...}

    # phlo-api/service.yaml
    client_of: [query_engine]

A key a consumer reads as ``{{role.key?}}`` is optional: when the bound
provider does not declare it, the setting that reads it is left out (a
mapping entry, a list item, or a whole config or secret definition). Keys
that only some kinds of provider have use it, so one consumer serves them
all; for example Nessie reads ``{{object_store.region?}}`` for an S3 bucket
and ``{{object_store.gcs_project_id?}}`` for a Google Cloud Storage one. A
plain ``{{role.key}}`` the provider does not declare still fails, so a
consumer that only works with one kind of provider refuses the others.

Every role also has a ``selected`` key that phlo fills in: ``true`` when the
project switched on that provider by name and no other, ``false`` when the
stack merely includes it. A lakehouse that may stay on local disk uses it to tell a
store the project chose from a bundled one.

Selecting two providers of one role is ambiguous and fails; so does a required
role with no provider, or a placeholder for a role the service neither requires
nor uses.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.plugins.discovery.engine_roles import ENGINE

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

    from phlo.plugins.discovery._service_definition import ServiceDefinition

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\.([A-Za-z0-9_]+)(\?)?\s*\}\}")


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
        enabled: Collection[str] | None = None,
    ) -> None:
        self._requested = list(requested)
        # Names the project switched on; None when the caller has no project
        # to ask, in which case every requested service counts as running.
        self._enabled = None if enabled is None else frozenset(enabled)
        self._available = [service for service in available if service.name not in excluded]
        self._bound: dict[str, ServiceDefinition] = {}

    def provider(self, role: str, consumer: str) -> ServiceDefinition:
        """Return the provider bound to ``role``, choosing it on first use."""
        if role in self._bound:
            return self._bound[role]
        providers = [one for one in (*self._requested, *self._available) if role in one.provides]
        if any(ENGINE in service.provides[role] for service in providers):
            # Discovery binds these, unless nothing answers for the project's engine.
            raise ServiceRoleError(
                f"{consumer} asks the project's query engine, and no installed service "
                "answers for the one that capabilities.defaults.query_engine picks. "
                "The API answers for every engine: uv add phlo-api"
            )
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

    def _selected(self, role: str, provider: ServiceDefinition) -> str:
        """Whether phlo.yaml switches on ``provider``, and no other, for ``role``."""
        enabled = {
            service.name
            for service in (*self._requested, *self._available)
            if role in service.provides and service.name in (self._enabled or ())
        }
        return "true" if enabled == {provider.name} else "false"

    def has_provider(self, role: str) -> bool:
        """True when ``role`` would bind: a provider is enabled, or a default one installed."""
        return (
            role in self._bound
            or any(role in service.provides for service in self._requested)
            or any(role in service.provides and service.default for service in self._available)
        )

    def bind(self, service: ServiceDefinition) -> ServiceDefinition:
        """Return ``service`` with its roles' providers and placeholder values filled in."""
        service = self._with_client_settings(service)
        unbound = [role for role in service.uses if not self.has_provider(role)]
        if unbound:
            service = _drop_role_settings(service, set(unbound))
        roles = [*service.requires, *(role for role in service.uses if role not in unbound)]
        if not roles:
            _reject_placeholders(service, set())
            return service
        values: dict[str, dict[str, str]] = {}
        providers: dict[str, str] = {}
        depends_on = list(service.depends_on)
        for role in roles:
            # A definition bound at selection already names its provider.
            provider = next(
                (
                    candidate
                    for candidate in self._requested
                    if role in candidate.provides and candidate.name in service.depends_on
                ),
                None,
            ) or self.provider(role, service.name)
            values[role] = {**provider.provides[role], "selected": self._selected(role, provider)}
            providers[role] = provider.name
            # An external provider (a cloud bucket) runs outside the stack:
            # nothing in Compose can wait for it.
            if (
                provider.name != service.name
                and not provider.external
                and provider.name not in depends_on
            ):
                depends_on.append(provider.name)
        _reject_placeholders(service, set(values))
        service = _drop_undeclared_optional(service, values)

        def fill(match: re.Match[str]) -> str:
            role, key, _ = match.groups()
            if key not in values[role]:
                raise ServiceRoleError(
                    f"{service.name} reads {{{{{role}.{key}}}}} but the {role!r} provider "
                    f"{providers[role]} does not declare {key!r}."
                )
            return values[role][key]

        def substitute(value: Any) -> Any:
            return _transform_strings(value, lambda text: _PLACEHOLDER.sub(fill, text))

        def fill_if_declared(match: re.Match[str]) -> str:
            role, key, _ = match.groups()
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
            backup=_transform_strings(
                service.backup, lambda text: _PLACEHOLDER.sub(fill_if_declared, text)
            ),
        )

    def _with_client_settings(self, service: ServiceDefinition) -> ServiceDefinition:
        """Return ``service`` with the settings each running service hands its kind of client.

        A service that is rendered but does not start with the project (see
        ``starts_with_project``) hands out nothing: its clients would be
        pointed at an address nobody answers. The result no longer lists
        ``client_of``, so binding it again changes nothing.
        """
        if not service.client_of:
            return service
        environment: dict[str, str] = {}
        secret_env: dict[str, str] = {}
        for provider in sorted(_unique(self._requested), key=lambda item: item.name):
            if provider.name == service.name:
                continue
            if not starts_with_project(provider, self._enabled):
                continue
            for kind in service.client_of:
                settings = provider.client_settings.get(kind, {})
                environment.update(settings.get("environment", {}))
                secret_env.update(settings.get("secret_env", {}))
        if not environment and not secret_env:
            return replace(service, client_of=[])
        compose = dict(service.compose)
        if environment:
            current = compose.get("environment") or {}
            if not isinstance(current, dict):
                raise ServiceRoleError(
                    f"{service.name} takes client settings, so its compose.environment "
                    "must be a mapping."
                )
            compose["environment"] = {**environment, **current}
        merged_secret_env = dict(service.secret_env)
        if secret_env:
            variables = dict(merged_secret_env.get("variables") or {})
            merged_secret_env["variables"] = {**secret_env, **variables}
        return replace(service, compose=compose, secret_env=merged_secret_env, client_of=[])


def starts_with_project(service: ServiceDefinition, enabled: Collection[str] | None) -> bool:
    """True when a plain ``phlo services start`` runs ``service``.

    Every installed service with a Compose profile is rendered, so that
    ``--profile`` can start it, but only those the project enabled
    (``phlo services add``, ``phlo services init --profile``) start by
    default. ``enabled`` is the project's enabled names, or None when there is
    no project to ask and every service given counts as running.
    """
    return enabled is None or not service.profile or service.name in enabled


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


def _drop_role_settings(service: ServiceDefinition, roles: set[str]) -> ServiceDefinition:
    """Return ``service`` without the settings that read a placeholder of ``roles``."""

    def reads_role(value: Any) -> bool:
        if isinstance(value, str):
            return any(match.group(1) in roles for match in _PLACEHOLDER.finditer(value))
        if isinstance(value, dict):
            return any(reads_role(item) for item in value.values())
        if isinstance(value, list):
            return any(reads_role(item) for item in value)
        return False

    def prune(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: prune(item)
                for key, item in value.items()
                if isinstance(item, (dict, list)) or not reads_role(item)
            }
        if isinstance(value, list):
            return [prune(item) for item in value if not reads_role(item)]
        return value

    return replace(
        service,
        compose=prune(service.compose),
        configs=prune(service.configs),
        secrets=prune(service.secrets),
        secret_env=prune(service.secret_env),
        # An env var whose default reads the role goes entirely, not just its default.
        env_vars={key: item for key, item in service.env_vars.items() if not reads_role(item)},
        tls=prune(service.tls),
        backup=prune(service.backup),
    )


def _drop_undeclared_optional(
    service: ServiceDefinition, values: dict[str, dict[str, str]]
) -> ServiceDefinition:
    """Return ``service`` without the settings that read an optional key nobody declares.

    A mapping entry with a text value goes; a list item or a config or secret
    definition goes whole, so no mount is left without its content.
    """

    def missing(value: Any) -> bool:
        if isinstance(value, str):
            return any(
                optional and key not in values.get(role, {})
                for role, key, optional in _PLACEHOLDER.findall(value)
            )
        if isinstance(value, dict):
            return any(missing(item) for item in value.values())
        if isinstance(value, list):
            return any(missing(item) for item in value)
        return False

    def prune(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: prune(item)
                for key, item in value.items()
                if isinstance(item, (dict, list)) or not missing(item)
            }
        if isinstance(value, list):
            return [prune(item) for item in value if not missing(item)]
        return value

    def prune_definitions(definitions: dict[str, Any]) -> dict[str, Any]:
        return {name: item for name, item in definitions.items() if not missing(item)}

    configs = prune_definitions(service.configs)
    secrets = prune_definitions(service.secrets)
    compose = prune(service.compose)
    # A mount of a config or secret that went with its content goes too.
    for block, kept in (("configs", configs), ("secrets", secrets)):
        dropped = (set(service.configs) if block == "configs" else set(service.secrets)) - set(kept)
        mounts = compose.get(block)
        if dropped and isinstance(mounts, list):
            compose[block] = [
                mount
                for mount in mounts
                if (mount.get("source") if isinstance(mount, dict) else mount) not in dropped
            ]
            if not compose[block]:
                del compose[block]
    return replace(
        service,
        compose=compose,
        configs=configs,
        secrets=secrets,
        secret_env=prune(service.secret_env),
        env_vars={key: item for key, item in service.env_vars.items() if not missing(item)},
        tls=prune(service.tls),
        backup=prune(service.backup),
    )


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
        service.backup,
    ):
        _transform_strings(block, collect)
    undeclared = sorted(found - allowed)
    if undeclared:
        raise ServiceRoleError(
            f"{service.name} uses placeholders for {', '.join(undeclared)} without "
            "listing them under requires."
        )


__all__ = ["RoleBinder", "ServiceRoleError"]
