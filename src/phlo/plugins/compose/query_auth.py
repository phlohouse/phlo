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
  (``when: connect.reader``, see ``phlo connect``). One marked
  ``for_people: true`` may also run a statement in the name of a person whose
  rights it has checked; the API does so for SQL that changes a table.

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

* with ``query_auth.identity_provider.enabled``, people sign in through the
  identity provider oauth2-proxy uses instead of with passwords::

      query_auth:
        enabled: true
        identity_provider:
          enabled: true
          principal: email          # the token claim naming the user
          people:
            - user: ana@example.com
              access: write

  Each person becomes a ``user access !`` line: read or write access, and no
  password. An engine that supports it declares how it takes the provider's
  settings under ``query_auth.identity_provider``: the ``environment`` it
  needs, where it reads the client secret (``client_secret: {variable,
  target}``) and the ``callback`` URL the provider must allow (``{host}`` is
  filled in with each loopback name).
"""

from __future__ import annotations

import copy
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

from phlo.config.query_auth import QUERY_AUTH_ENV

if TYPE_CHECKING:
    from phlo.plugins.discovery._service_definition import ServiceDefinition

IDENTITIES_CONFIG = "phlo-query-identities"
CLIENT_SECRET_CONFIG = "phlo-query-sign-in-secret"
CALLBACKS_LABEL = "phlo.sign-in.callbacks"
NO_PASSWORD = "!"
PEOPLE = "phlo.yaml identity_provider"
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
    password: str | None
    for_people: bool = False

    def line(self) -> str:
        """The identity as the engine reads it; Compose fills in the password.

        A person who signs in through the identity provider has no password: ``!``.
        """
        if self.password is None:
            return f"{self.user}\t{self.access}\t{NO_PASSWORD}\n"
        missing = f"Run phlo services init to generate {self.password}"
        return f"{self.user}\t{self.access}\t${{{self.password}:?{missing}}}\n"


_KEYS = {"user", "access", "password"}
_OPTIONAL = {"when", "for_people"}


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
        if not isinstance(entry, Mapping) or not (_KEYS <= set(entry) <= _KEYS | _OPTIONAL):
            raise ValueError(
                f"{service.name}: query_identity takes user, access, password and optional "
                "when and for_people"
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
        identities.append(
            QueryIdentity(service.name, user, access, password, entry.get("for_people") is True)
        )
    return identities


def identities_for_people(config: Mapping[str, Any] | None = None) -> list[str]:
    """The users that may act in the name of a person, of every installed service."""
    from phlo.connect.context import expand
    from phlo.plugins.discovery.services import ServiceDiscovery

    environment = {**_text_settings(config), **os.environ}
    return [
        expand(identity.user, environment)
        for service in ServiceDiscovery().discover().values()
        for identity in parse_query_identities(service, config)
        if identity.for_people
    ]


def _text_settings(config: Mapping[str, Any] | None) -> dict[str, str]:
    env = (config or {}).get("env")
    return {str(key): str(value) for key, value in env.items()} if isinstance(env, Mapping) else {}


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


def project_identity_provider(config: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """The ``query_auth.identity_provider`` block when it is on, else None."""
    block = (config or {}).get("query_auth")
    provider = block.get("identity_provider") if isinstance(block, Mapping) else None
    if isinstance(provider, Mapping) and provider.get("enabled") is True:
        return provider
    return None


def project_query_people(config: Mapping[str, Any] | None) -> list[QueryIdentity]:
    """The people ``query_auth.identity_provider.people`` lets sign in; reject malformed ones."""
    provider = project_identity_provider(config)
    if provider is None:
        return []
    people = provider.get("people") or []
    if not isinstance(people, list):
        raise ValueError("query_auth.identity_provider.people must be a list")
    identities: list[QueryIdentity] = []
    for index, raw in enumerate(people):
        where = f"query_auth.identity_provider.people[{index}]"
        if not isinstance(raw, Mapping) or set(raw) != {"user", "access"}:
            raise ValueError(f"{where} takes user and access")
        user, access = str(raw["user"]), str(raw["access"])
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.@+-]*", user):
            raise ValueError(f"{where}.user {user!r} is not a valid user name")
        if access not in ACCESS_LEVELS:
            raise ValueError(f"{where}.access must be read or write")
        identities.append(QueryIdentity(PEOPLE, user, access, None))
    return identities


def _identity_provider_overlay(service: ServiceDefinition) -> ServiceDefinition:
    """``service`` taking the identity provider's settings as it declares."""
    declared = service.query_auth.get("identity_provider")
    if not isinstance(declared, Mapping):
        raise ValueError(
            f"{service.name} cannot sign people in through the identity provider; "
            "turn query_auth.identity_provider off or use an engine that supports it"
        )
    compose = copy.deepcopy(service.compose)
    environment = compose.setdefault("environment", {})
    for name, value in dict(declared.get("environment") or {}).items():
        environment[str(name)] = str(value)
    configs = dict(service.configs)
    secret = declared.get("client_secret")
    if secret is not None:
        if not (
            isinstance(secret, Mapping)
            and _VARIABLE.fullmatch(str(secret.get("variable", "")))
            and str(secret.get("target", "")).startswith("/")
        ):
            raise ValueError(
                f"{service.name}: query_auth.identity_provider.client_secret takes "
                "variable and an absolute target"
            )
        variable = str(secret["variable"])
        missing = f"Turn on sign-in (phlo services init --auth) or set {variable}"
        configs[CLIENT_SECRET_CONFIG] = {"content": f"${{{variable}:?{missing}}}"}
        compose.setdefault("configs", []).append(
            {
                "source": CLIENT_SECRET_CONFIG,
                "target": str(secret["target"]),
                "uid": "0",
                "gid": "0",
                "mode": 0o400,
            }
        )
    callback = declared.get("callback")
    if isinstance(callback, str) and "{host}" in callback:
        labels = compose.setdefault("labels", {})
        if not isinstance(labels, dict):
            raise ValueError(f"{service.name}: query_auth needs mapping compose.labels")
        labels[CALLBACKS_LABEL] = ",".join(
            callback.replace("{host}", host) for host in ("localhost", "127.0.0.1")
        )
    return replace(service, compose=compose, configs=configs)


def _declare_user_passwords(
    service: ServiceDefinition, users: list[QueryIdentity]
) -> ServiceDefinition:
    """``service`` with the project users' password secrets among its own.

    The engine declares them, so they are generated, listed and rotated like
    its own secrets.
    """
    env_vars = dict(service.env_vars)
    for user in users:
        if user.password is None:
            continue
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
    people = project_query_people(config)
    taken = {identity.user: identity.service for identity in identities}
    for user in [*users, *people]:
        if user.user in taken:
            where = (
                "query_auth.users"
                if user.service == PROJECT_USERS
                else "query_auth.identity_provider.people"
            )
            raise ValueError(f"{where} names {user.user}, which {taken[user.user]} already uses")
        taken[user.user] = user.service
    content = "".join(identity.line() for identity in [*identities, *users, *people])
    sign_in = project_identity_provider(config) is not None
    overlaid: list[ServiceDefinition] = []
    for service in services:
        if service.query_auth:
            service = _engine_overlay(service, content, users)
            if sign_in:
                service = _identity_provider_overlay(service)
        overlaid.append(service)
    return overlaid
