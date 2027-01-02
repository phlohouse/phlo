"""Which tables someone's SQL may read and change, on the Query page and in notebooks.

The project's rules decide, one table at a time. A rule can name an environment
(``env=prod|*``), which covers every table in it, or tables (``gold.*``), as
``phlo authz sync`` gives them to an engine. Both count here, so somebody with
rules for one schema can query that schema and no other.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable
from dataclasses import dataclass, replace

from fastapi import Request
from phlo.capabilities import (
    AuthorizationPolicyBackend,
    AuthPrincipal,
    DecisionContext,
    Principal,
)
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.identity.bridge import RoleNotHeldError, checked_email
from phlo.rbac.models import CanonicalAction
from phlo.security import is_regulated
from phlo.security.access_policy import AccessPolicies, policies_for_table
from phlo.security.enforcement import EnforcementContext
from phlo.security.policies_now import project_policies
from phlo.security.reader import Reader
from phlo.security.table_rules import RulesUnavailable, allows, allows_on_table

from phlo_api.api.authentication import get_request_principal
from phlo_api.api.authorization import (
    create_decision_context,
    every_role,
    get_authorization_backend,
    held_roles,
    resolve_request_principal,
    role_bridge,
)
from phlo_api.api.operation_controls import token_withholds
from phlo_api.errors import BackendUnavailableError, ForbiddenError

QUERY = CanonicalAction.TABLE_QUERY.value
WRITE = CanonicalAction.TABLE_WRITE.value
# Someone who may read or query a table may also know that it is there.
KNOWS_TABLES = (CanonicalAction.TABLE_READ.value, QUERY)


class QueryDeniedError(ForbiddenError):
    """The SQL reads or changes tables that the caller may not."""


# The others are about settings or people's access, not about a table.
TABLE_REFUSALS = frozenset(
    {"table_query_denied", "table_change_denied", "table_partly_hidden", "table_needs_approval"}
)


@dataclass(frozen=True)
class DataAccess:
    """What one caller, in the role they work in, may do with an environment's tables."""

    principal: Principal
    env: str
    backend: AuthorizationPolicyBackend
    context: DecisionContext
    # The roles to choose from with USE ROLE, which stay the same after a choice.
    held: tuple[str, ...]
    # A token that names only scopes for reading, whatever its owner's roles allow.
    only_reads: bool = False
    # What the caller is called in the project's files.
    names: frozenset[str] = frozenset()

    @property
    def reader(self) -> Reader:
        """The caller, for the columns and rows that ``access_policies`` hide."""
        return Reader(
            names=self.names,
            roles=frozenset(self.held),
            working_as=frozenset(self.principal.roles),
        )

    def _allows(self, action: str, *resource_ids: str, resource_type: str = "table") -> bool:
        """Whether a rule allows ``action`` on one of the names, and no rule denies any."""
        try:
            return allows(
                self.backend,
                self.principal,
                action,
                self.context,
                *resource_ids,
                resource_type=resource_type,
            )
        except RulesUnavailable as exc:
            raise BackendUnavailableError(str(exc)) from exc

    def may_in_project(self, action: str) -> bool:
        """Whether the caller may take ``action`` in this environment as a whole."""
        return self._allows(action, f"env={self.env}", resource_type="project")

    def may_give_access(self) -> bool:
        """Whether the caller may decide who may do what."""
        return self._allows(CanonicalAction.ADMIN_MANAGE.value, "project", resource_type="admin")

    def may_see_access(self) -> bool:
        """Whether the caller may see what others may do."""
        return self._allows(CanonicalAction.ADMIN_READ.value, "project", resource_type="admin")

    def may(self, action: str, table: str) -> bool:
        """Whether the caller may take ``action`` on ``table`` (``schema.name``)."""
        if action in (QUERY, WRITE) and self._kept_from(action, table):
            return False
        try:
            return allows_on_table(
                self.backend, self.principal, action, self.context, env=self.env, table=table
            )
        except RulesUnavailable as exc:
            raise BackendUnavailableError(str(exc)) from exc

    def _kept_from(self, action: str, table: str) -> bool:
        """Whether an allow-list of ``access_policies`` keeps ``table`` from the caller.

        Such a list names tables to read, so whoever is on one may change none.
        """
        policies = _policies_now()
        if policies is None or not policies.allow_lists:
            return False
        if action == WRITE and self._allow_listed(policies):
            return True
        schema, _, name = table.rpartition(".")
        return policies.closed_to(self.reader, schema.rpartition(".")[2] or None, name)

    def _allow_listed(self, policies: AccessPolicies | None) -> bool:
        return policies is not None and not self.names.isdisjoint(policies.allow_listed_users)

    def may_write(self, table: str) -> bool:
        """Whether the caller may change ``table``, with the token that they use too."""
        return not self.only_reads and self.may(WRITE, table)

    def may_everywhere(self, action: str) -> bool:
        """Whether ``action`` is allowed on every table of the environment, with no exception."""
        return (
            not (action in (QUERY, WRITE) and self._allow_listed(_policies_now()))
            and self._allows(action, f"env={self.env}")
            and self._allows(action, f"env={self.env}|table_name=*")
            and not _some_rule(self.backend, self.principal.roles, action, "deny")
        )

    def may_know_everything(self) -> bool:
        """Whether every table is one that the caller may read, or at least know of."""
        return any(self.may_everywhere(action) for action in KNOWS_TABLES)

    def may_know(self, table: str) -> bool:
        """Whether the caller may know that ``table`` is there."""
        return any(self.may(action, table) for action in KNOWS_TABLES)

    def require_read(self, tables: Iterable[str]) -> None:
        """Refuse when the caller may not query one of ``tables``."""
        refused = sorted(table for table in set(tables) if not self.may(QUERY, table))
        if refused:
            raise QueryDeniedError(
                f"You may not query {_listed(refused)}{self._as_role()}.",
                code="table_query_denied",
            )

    def require_write(self, tables: Iterable[str]) -> None:
        """Refuse when the caller may not change one of ``tables``."""
        if self.only_reads:
            raise QueryDeniedError(
                "This token may only read. Changing data takes the scope lakehouse:operate.",
                code="token_only_reads",
            )
        refused = sorted(table for table in set(tables) if not self.may(WRITE, table))
        if refused:
            names = [
                f"the schema {name.removesuffix('.*')}" if name.endswith(".*") else name
                for name in refused
            ]
            raise QueryDeniedError(
                f"You may not change {_listed(names)}{self._as_role()}.",
                code="table_change_denied",
            )

    def _as_role(self) -> str:
        roles = self.principal.roles
        return f" as {_listed(roles)}" if roles else ""

    def said_role(self) -> str:
        """The end of a refusal, for someone who works in only some of their roles."""
        if set(self.principal.roles) == set(self.held):
            return ""
        return f" You work as {', '.join(self.principal.roles)} now. USE ROLE ALL ends that."

    def may_query_something(self) -> bool:
        """Whether a query can get as far as the check of the tables that it reads."""
        return any(self.may_in_project(action) for action in (QUERY, WRITE)) or some_table_allows(
            self.backend, self.principal.roles, (QUERY, WRITE), self.env
        )

    def may_know_something(self) -> bool:
        """Whether there is any table here that the caller may know of."""
        return any(self._allows(action, f"env={self.env}") for action in KNOWS_TABLES) or (
            some_table_allows(self.backend, self.principal.roles, KNOWS_TABLES, self.env)
        )

    def working_as(self, role: str | None) -> DataAccess:
        """The same caller in one of their roles, or with all of them again."""
        bridge = role_bridge()
        roles = self.held if role is None else bridge.only(role, self.held)
        return replace(self, principal=replace(self.principal, roles=roles))


def _policies_now() -> AccessPolicies | None:
    try:
        return project_policies()
    except (OSError, ValueError) as exc:
        raise BackendUnavailableError("The project's access rules could not be read.") from exc


def something_hidden(access: DataAccess, table: str) -> bool:
    """Whether the project hides some columns or rows of ``table`` from the caller."""
    return hidden_from(access.reader, table)


def hidden_from(reader: Reader | None, table: str) -> bool:
    """Whether the project hides ``table``, or some of its columns or rows, from ``reader``.

    A name without a schema stands for the tables of that name in every schema.
    """
    policies = _policies_now()
    if policies is None:
        return False
    applying = policies.for_reader(reader)
    where, _, name = table.rpartition(".")
    catalog, _, schema = where.rpartition(".")
    if policies.closed_to(reader, schema or None, name, catalog or None):
        return True
    if schema:
        return bool(policies_for_table(applying, schema, name))
    entries = applying.tables if applying is not None else ()
    return any(entry.table_name.lower() == name.lower() for entry in entries)


def require_nothing_hidden(access: DataAccess, table: str) -> None:
    """Refuse when some columns or rows of ``table`` are hidden from the caller.

    A change could show what they are, also when the rules are about the name
    that the table has now, and not about the one that it gets.
    """
    if something_hidden(access, table):
        raise QueryDeniedError(
            f"Some columns or rows of {table} are hidden from you, so you cannot change it.",
            code="table_partly_hidden",
        )


def _listed(names: Iterable[str]) -> str:
    items = list(names)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def access_of(request: Request, env: str) -> DataAccess:
    """What the caller of ``request`` may do with the tables of ``env``."""
    actor = get_request_principal(request)
    if actor is None:
        raise BackendUnavailableError("Authorization is unavailable.")
    if is_regulated():
        enforcement = EnforcementContext.get_instance()
        principal: Principal | None = enforcement.canonicalize(actor)
        backend: AuthorizationPolicyBackend | None = enforcement.authorization_backend
    else:
        principal = resolve_request_principal(request, require_auth=True)
        backend = get_authorization_backend()
    if principal is None or backend is None:
        raise BackendUnavailableError("Authorization is unavailable.")
    return DataAccess(
        principal=principal,
        env=env,
        backend=backend,
        context=create_decision_context(request, env),
        held=held_roles(request),
        only_reads=token_withholds(request, "lakehouse:operate"),
        names=names_of(actor),
    )


def names_of(actor: AuthPrincipal) -> frozenset[str]:
    """What ``actor`` can be called in the project's files."""
    return frozenset(filter(None, (actor.subject, checked_email(actor))))


def reader_of(request: Request) -> Reader | None:
    """Who reads tables with ``request``, or ``None`` when that cannot be told."""
    actor = get_request_principal(request)
    if actor is None:
        return None
    try:
        if is_regulated():
            principal = EnforcementContext.get_instance().canonicalize(actor)
        else:
            principal = resolve_request_principal(request)
        held = held_roles(request)
    except (RoleNotHeldError, ValueError):
        return None
    if principal is None:
        return None
    return Reader(names_of(actor), frozenset(held), frozenset(principal.roles))


def access_without_request(actor: AuthPrincipal, env: str) -> DataAccess:
    """What ``actor`` may do now with nobody there, as for a schedule that they set."""
    if is_regulated():
        enforcement = EnforcementContext.get_instance()
        backend: AuthorizationPolicyBackend | None = enforcement.authorization_backend
        principal = enforcement.canonicalize(actor)
    else:
        backend = get_authorization_backend()
        principal = role_bridge().canonicalize(actor)
    if backend is None:
        raise BackendUnavailableError("Authorization is unavailable.")
    return DataAccess(
        principal=principal,
        env=env,
        backend=backend,
        context=DecisionContext(environment=env),
        held=every_role(actor),
        names=names_of(actor),
    )


def some_table_allows(
    backend: AuthorizationPolicyBackend,
    roles: Iterable[str],
    actions: Iterable[str],
    env: str | None = None,
) -> bool:
    """Whether a rule about tables gives one of ``roles`` one of these actions on anything.

    Only then does a query get as far as the check of each table that it reads.
    """
    held = tuple(roles)
    return any(_some_rule(backend, held, action, "allow", env) for action in actions)


def _some_rule(
    backend: AuthorizationPolicyBackend,
    roles: Iterable[str],
    action: str,
    effect: str,
    env: str | None = None,
) -> bool:
    if not isinstance(backend, DefaultAuthorizationPolicyBackend):
        return False
    held = set(roles)
    return any(
        rule.effect == effect
        and (not rule.principal_roles or held.intersection(rule.principal_roles))
        and fnmatch.fnmatch(action, rule.action)
        and fnmatch.fnmatch("table", rule.resource_type)
        and _about_tables(rule.resource_id_pattern, env)
        for rule in backend.policy_rules()
    )


def _about_tables(pattern: str, env: str | None) -> bool:
    """Whether a rule names tables, of ``env`` where it names an environment too."""
    if not pattern.startswith("env="):
        return True
    named, _, tables = pattern.partition("|")
    return tables.startswith("table_name=") and (
        env is None or fnmatch.fnmatch(f"env={env}", named)
    )
