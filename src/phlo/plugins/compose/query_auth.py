"""Give a query engine the identities of the stack's services when sign-in is on.

Off unless ``phlo.yaml`` sets ``query_auth: {enabled: true}``; then the render is
unchanged for every service that declares nothing. Two declarations take part:

* a client lists the identity it connects as, with the access it needs and the
  generated secret that holds its password::

      query_identity:
        user: phlo-dagster          # may be ${VARIABLE:-default}
        access: write               # read: SELECT only; write: everything
        password: DAGSTER_TRINO_PASSWORD

  The client delivers that password to its own process (usually a
  ``secret_env`` block conditional on ``PHLO_QUERY_AUTH``). A service may list
  several identities. One marked ``when: <block>.<key>`` takes part only when
  that phlo.yaml setting is ``true``; the engine declares the read-only
  ``phlo-reader`` identity for tools outside the stack this way
  (``when: connect.reader``, see ``phlo connect``).

* a project lists query users that are not services (people, BI tools,
  downstream consumers) in ``phlo.yaml``::

      query_auth:
        enabled: true
        users:
          - user: consumer_a
            access: read          # password: QUERY_USER_CONSUMER_A_PASSWORD

  Each gets a generated password secret (named by ``password``, or
  ``QUERY_USER_<USER>_PASSWORD``) that the engines declare, so ``phlo services
  init`` generates it and ``phlo secrets get`` shows it.

* an engine that checks passwords names where it reads the identities::

      query_auth:
        identities: /run/secrets/phlo-query-identities

  The engine receives one tab-separated ``user access password`` line per
  identity of an enabled service, as a Compose config readable only by its
  start-up user, and makes its own password and group files from it.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, cast

from phlo.config.query_auth import QUERY_AUTH_ENV
from phlo.plugins.discovery._service_definition import ServiceDefinition

IDENTITIES_CONFIG = "phlo-query-identities"
ACCESS_LEVELS = ("read", "write")

_VARIABLE = re.compile(r"[A-Z][A-Z0-9_]*")
# A literal user name, or one Compose variable with a literal default.
_USER = re.compile(r"[a-z0-9][a-z0-9_.-]*|\$\{[A-Z][A-Z0-9_]*:-[a-z0-9][a-z0-9_.-]*\}")


@dataclass(frozen=True, slots=True)
class QueryIdentity:
    """One service's identity on the stack's query engines."""

    service: str
    user: str
    access: str
    password: str

    def line(self) -> str:
        """The identity as the engine reads it; Compose fills in the password."""
        missing = f"Run phlo services init to generate {self.password}"
        return f"{self.user}\t{self.access}\t${{{self.password}:?{missing}}}\n"


_KEYS = {"user", "access", "password"}


def _setting_on(config: Mapping[str, Any], path: str) -> bool:
    node: object = config
    for part in path.split("."):
        if not isinstance(node, Mapping):
            return False
        node = node.get(part)
    return node is True


def parse_query_identities(
    service: ServiceDefinition, config: Mapping[str, Any] | None = None
) -> list[QueryIdentity]:
    """The identities ``service`` declares that ``config`` turns on; reject malformed ones."""
    declared = service.query_identity
    if not declared:
        return []
    entries = declared if isinstance(declared, list) else [declared]
    identities: list[QueryIdentity] = []
    for entry in entries:
        if not isinstance(entry, Mapping) or not (_KEYS <= set(entry) <= {*_KEYS, "when"}):
            raise ValueError(
                f"{service.name}: query_identity takes user, access, password and optional when"
            )
        when = entry.get("when")
        if when is not None and not (
            isinstance(when, str) and re.fullmatch(r"[a-z_]+(\.[a-z_]+)+", when)
        ):
            raise ValueError(f"{service.name}: query_identity.when must name a phlo.yaml setting")
        user, access, password = (str(entry[key]) for key in ("user", "access", "password"))
        if not _USER.fullmatch(user):
            raise ValueError(f"{service.name}: query_identity.user is not a valid user name")
        if access not in ACCESS_LEVELS:
            raise ValueError(f"{service.name}: query_identity.access must be read or write")
        metadata = service.env_vars.get(password)
        if not _VARIABLE.fullmatch(password) or not (
            isinstance(metadata, Mapping) and metadata.get("secret")
        ):
            raise ValueError(
                f"{service.name}: query_identity.password must name a secret this service declares"
            )
        if when is not None and not _setting_on(config or {}, when):
            continue
        identities.append(QueryIdentity(service.name, user, access, password))
    return identities


def parse_query_identity(service: ServiceDefinition) -> QueryIdentity | None:
    """Return the first identity ``service`` always declares, or None."""
    identities = parse_query_identities(service)
    return identities[0] if identities else None


def query_identities(
    services: Iterable[ServiceDefinition], config: Mapping[str, Any] | None = None
) -> list[QueryIdentity]:
    """Every identity the given services declare, refusing two that share a user."""
    identities: list[QueryIdentity] = []
    owners: dict[str, str] = {}
    for service in services:
        for identity in parse_query_identities(service, config):
            if identity.user in owners:
                raise ValueError(
                    f"query identity {identity.user} is declared by both "
                    f"{owners[identity.user]} and {service.name}"
                )
            owners[identity.user] = service.name
            identities.append(identity)
    return identities


PROJECT_USERS = "phlo.yaml"


def project_user_password(user: str) -> str:
    """The default secret name holding a project query user's password."""
    return "QUERY_USER_" + re.sub(r"[^A-Z0-9]+", "_", user.upper()).strip("_") + "_PASSWORD"


def project_query_users(config: Mapping[str, Any] | None) -> list[QueryIdentity]:
    """The query users ``phlo.yaml`` declares under ``query_auth.users``; reject malformed ones."""
    block = (config or {}).get("query_auth")
    users = block.get("users") if isinstance(block, Mapping) else None
    if users is None:
        return []
    if not isinstance(users, list):
        raise ValueError("query_auth.users must be a list of users")
    identities: list[QueryIdentity] = []
    for index, raw in enumerate(users):
        where = f"query_auth.users[{index}]"
        if not isinstance(raw, Mapping) or not ({"user", "access"} <= set(raw) <= _KEYS):
            raise ValueError(f"{where} takes user, access and optional password")
        entry = cast("Mapping[str, Any]", raw)
        user, access = str(entry["user"]), str(entry["access"])
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", user):
            raise ValueError(
                f"{where}.user {user!r} is not a valid user name "
                "(lower-case letters, digits, '.', '_' and '-')"
            )
        if access not in ACCESS_LEVELS:
            raise ValueError(f"{where}.access must be read or write")
        password = str(entry.get("password") or project_user_password(user))
        if not _VARIABLE.fullmatch(password):
            raise ValueError(f"{where}.password must be a secret name such as {password.upper()}")
        identities.append(QueryIdentity(PROJECT_USERS, user, access, password))
    return identities


def _declare_user_passwords(
    service: ServiceDefinition, users: list[QueryIdentity]
) -> ServiceDefinition:
    """``service`` with the project users' password secrets among its own.

    The engine declares them, so they are generated, listed and rotated like
    its own secrets.
    """
    env_vars = dict(service.env_vars)
    for user in users:
        env_vars.setdefault(
            user.password,
            {
                "description": f"Password of the {user.user} query user (query_auth.users in "
                "phlo.yaml); give it to that user",
                "secret": True,
                "rotate": "restart",
            },
        )
    return replace(service, env_vars=env_vars)


def declare_project_user_secrets(
    services: list[ServiceDefinition], config: Mapping[str, Any] | None
) -> list[ServiceDefinition]:
    """``services`` with the engines declaring the project users' password secrets.

    For commands that work from the discovered definitions rather than the
    rendered stack (generating missing secrets on start, rotation).
    """
    block = (config or {}).get("query_auth")
    if not (isinstance(block, Mapping) and block.get("enabled") is True):
        return services
    users = project_query_users(config)
    if not users:
        return services
    return [
        _declare_user_passwords(service, users) if service.query_auth else service
        for service in services
    ]


def _engine_overlay(
    service: ServiceDefinition, content: str, users: list[QueryIdentity]
) -> ServiceDefinition:
    target = service.query_auth.get("identities")
    if not isinstance(target, str) or not target.startswith("/"):
        raise ValueError(f"{service.name}: query_auth.identities must be an absolute path")
    compose = copy.deepcopy(service.compose)
    environment = compose.setdefault("environment", {})
    if not isinstance(environment, dict):
        raise ValueError(f"{service.name}: query_auth needs a mapping compose.environment")
    environment[QUERY_AUTH_ENV] = "true"
    # The engine's start-up user (root, before it drops privileges) reads the file.
    compose.setdefault("configs", []).append(
        {"source": IDENTITIES_CONFIG, "target": target, "uid": "0", "gid": "0", "mode": 0o400}
    )
    configs: dict[str, dict[str, Any]] = {
        **service.configs,
        IDENTITIES_CONFIG: {"content": content},
    }
    overlaid = replace(service, compose=compose, configs=configs)
    return _declare_user_passwords(overlaid, users)


def apply_query_auth(
    services: list[ServiceDefinition],
    enabled: bool,
    config: Mapping[str, Any] | None = None,
) -> list[ServiceDefinition]:
    """Return ``services`` with every engine given the identities, or unchanged when off.

    Refuses sign-in that no enabled engine can enforce, so turning it on never
    looks like it protected something it did not.
    """
    if not enabled:
        return services
    engines = [service for service in services if service.query_auth]
    if not engines:
        raise ValueError(
            "query_auth is enabled, but no enabled service checks query passwords "
            "(add a query engine that supports sign-in, such as Trino)"
        )
    identities = query_identities(services, config)
    users = project_query_users(config)
    taken = {identity.user: identity.service for identity in identities}
    for user in users:
        if user.user in taken:
            raise ValueError(
                f"query_auth.users names {user.user}, which {taken[user.user]} already uses"
            )
        taken[user.user] = PROJECT_USERS
    content = "".join(identity.line() for identity in [*identities, *users])
    return [
        _engine_overlay(service, content, users) if service.query_auth else service
        for service in services
    ]
