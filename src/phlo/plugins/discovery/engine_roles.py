"""Bind the roles whose provider follows from the query engine that the project picked.

Some tools speak SQL to the lakehouse. Who answers depends on the query engine, and not on
which services there are: a lake with Trino asks Trino, also when the API is in the stack.
A provider of such a role names the engine it answers for, or ``*`` for every engine that
no other provider names:

.. code-block:: yaml

    # trino/service.yaml
    provides:
      sql_endpoint:
        query_engine: trino
        uri: trino://trino:8080/iceberg

    # phlo-api/service.yaml
    provides:
      sql_endpoint:
        query_engine: "*"
        uri: phlo://phlo-api:4000

    # superset/service.yaml
    requires: [sql_endpoint]

The project's engine is known as soon as its services are, so the role is bound there. Every
later step sees an ordinary dependency, in a stack of containers and beside processes. What
the tool hands to the clients of this role (``client_settings.sql_endpoint``) goes only to
the provider that it asks, and is dropped when that one takes nothing.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from phlo.plugins.discovery._service_definition import ServiceDefinition

# The key by which a provider says which engine it answers for.
ENGINE = "query_engine"
EVERY_OTHER = "*"


def _picked_engine() -> str:
    """The query engine of the project here."""
    from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES, configured_capability_name
    from phlo.config.project_secrets import ProjectSecretsError

    default = FAMILY_DEFAULT_CAPABILITIES[ENGINE]
    try:
        return configured_capability_name(ENGINE) or default
    except (ProjectSecretsError, OSError, ValueError):
        # An unreadable phlo.yaml is reported by whatever reads it next.
        return default


def bind_engine_roles(services: Mapping[str, ServiceDefinition]) -> dict[str, ServiceDefinition]:
    """``services``, each tool with the provider that answers for the project's query engine.

    A tool keeps the role under ``requires`` when nothing installed answers for the engine.
    """
    providers: dict[str, dict[str, ServiceDefinition]] = {}
    for service in services.values():
        for role, values in service.provides.items():
            if ENGINE in values:
                providers.setdefault(role, {})[values[ENGINE]] = service
    if not any(role in providers for service in services.values() for role in service.requires):
        return dict(services)
    engine = _picked_engine()
    bound = dict(services)
    for name, service in services.items():
        for role in service.requires:
            answering = providers.get(role, {})
            if provider := answering.get(engine) or answering.get(EVERY_OTHER):
                bound[name] = _bound(bound[name], role, provider)
    return bound


def _bound(service: ServiceDefinition, role: str, provider: ServiceDefinition) -> ServiceDefinition:
    asked = re.compile(rf"\{{\{{\s*{role}\.([A-Za-z0-9_]+)(\?)?\s*\}}\}}")
    values = provider.provides[role]

    def value(match: re.Match[str]) -> str:
        key, optional = match.groups()
        if key not in values and not optional:
            raise ValueError(
                f"{service.name} reads {{{{{role}.{key}}}}}, which {provider.name} does not declare."
            )
        return values.get(key, "")

    def fill(item: Any) -> Any:
        if isinstance(item, str):
            return asked.sub(value, item)
        if isinstance(item, dict):
            return {key: fill(one) for key, one in item.items()}
        return [fill(one) for one in item] if isinstance(item, list) else item

    settings = service.client_settings
    if role not in provider.client_of:
        settings = {kind: given for kind, given in settings.items() if kind != role}
    return replace(
        service,
        requires=[one for one in service.requires if one != role],
        depends_on=list(dict.fromkeys([*service.depends_on, provider.name])),
        compose=fill(service.compose),
        hooks=fill(service.hooks),
        client_settings=settings,
    )


__all__ = ["bind_engine_roles"]
