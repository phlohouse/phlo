"""What each person may see, for an engine that they sign in to themselves.

phlo knows who has which role and what each role may do. An engine with users of its
own knows only the name that someone signed in with. This works out, for every name that
the project's files have, which tables it may use and what is hidden from it. An engine
then enforces that in its own way, and so gives people the same answer as Observatory.
Nothing here names an engine.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.models import CanonicalAction, CanonicalRBAC, PolicyEffect
from phlo.security.access_policy import AccessPolicies, TableAccessPolicy, is_restricted
from phlo.security.reader import Reader


@dataclass(frozen=True, slots=True, order=True)
class Tables:
    """Some tables, by patterns in which ``*`` is anything."""

    schema: str
    table: str

    def has(self, schema: str, table: str) -> bool:
        """Whether ``schema.table`` is one of them, in any case."""
        return fnmatch.fnmatchcase(schema.lower(), self.schema.lower()) and fnmatch.fnmatchcase(
            table.lower(), self.table.lower()
        )


EVERY_TABLE = Tables("*", "*")


@dataclass(frozen=True, slots=True)
class Account:
    """A name that somebody signs in with, and what they may see and change."""

    name: str
    reader: Reader
    reads: tuple[Tables, ...]
    writes: tuple[Tables, ...]
    # False for a name without a role, from which every rule about a role hides something.
    has_role: bool = True

    def may_read(self, schema: str, table: str) -> bool:
        """Whether a rule lets them read ``schema.table``; changing it includes that."""
        return any(one.has(schema, table) for one in (*self.reads, *self.writes))

    def hidden(self, policies: AccessPolicies | None) -> list[TableAccessPolicy]:
        """The entries that hide something from them."""
        return [
            entry
            for entry in (policies.tables if policies is not None else ())
            if (
                entry.restricts(self.reader)
                if self.has_role
                else is_restricted(entry, self.name, "listed_users")
            )
        ]


def people(
    settings: Mapping[str, Any],
    root: Path | None = None,
    *,
    also_called: Mapping[str, str] | None = None,
    environment: str | None = None,
) -> list[Account]:
    """Everyone whom ``access/roles.yaml`` gives a role.

    ``also_called`` has the address that somebody signs in with, by the subject that the
    file has for them. Those whose roles come from a group at the sign-in service are not
    here, since only the service knows them. ``environment`` is the one that they work in, if
    not the project's default. Raises ``ValueError`` when the files are wrong.
    """
    rbac = _rules(root)
    if rbac is None:
        return []
    environment = environment or default_environment(settings)
    found = {}
    for subject in rbac.roles.subjects.users:
        name = (also_called or {}).get(subject, subject)
        roles = rbac.effective_roles_for_subject(subject, "user")
        if roles:
            found[name] = _account(rbac, name, frozenset({subject, name}), roles, environment)
    return [found[name] for name in sorted(found)]


def account_of(
    settings: Mapping[str, Any], name: str, *, writes: bool, root: Path | None = None
) -> Account:
    """The account ``name`` that the project made for a program or a person.

    With a role in ``access/roles.yaml`` it may do what the role may. Without one it may use
    every table, and every rule about a role hides something from it. Only one that
    ``writes`` can change anything.
    """
    rbac = _rules(root)
    for kind in ("service", "user"):
        roles = rbac.assigned_roles(name, kind) if rbac is not None else None
        if rbac is not None and roles is not None:
            environment = default_environment(settings)
            account = _account(rbac, name, frozenset({name}), roles, environment)
            return account if writes else replace(account, writes=())
    return Account(
        name=name,
        reader=Reader(frozenset({name}), frozenset(), frozenset()),
        reads=(EVERY_TABLE,),
        writes=(EVERY_TABLE,) if writes else (),
        has_role=False,
    )


def _rules(root: Path | None) -> CanonicalRBAC | None:
    try:
        return RBACConfigLoader(resolve_project_root(root)).load()
    except FileNotFoundError:
        return None


def _account(
    rbac: CanonicalRBAC,
    name: str,
    names: frozenset[str],
    roles: frozenset[str],
    environment: str | None,
) -> Account:
    return Account(
        name=name,
        reader=Reader(names=names, roles=roles, working_as=roles),
        reads=tables_for(rbac, roles, CanonicalAction.TABLE_QUERY.value, environment),
        writes=tables_for(rbac, roles, CanonicalAction.TABLE_WRITE.value, environment),
    )


def default_environment(settings: Mapping[str, Any]) -> str | None:
    """The environment that someone outside Observatory works in, which they cannot choose."""
    chosen = settings.get("default_environment")
    environments = settings.get("environments")
    if isinstance(chosen, str) and chosen:
        return chosen
    return next(iter(environments), None) if isinstance(environments, Mapping) else None


def tables_for(
    rbac: CanonicalRBAC, roles: Iterable[str], action: str, environment: str | None
) -> tuple[Tables, ...]:
    """The tables that the rules let ``roles`` take ``action`` on in ``environment``.

    A rule with a condition, or with a pattern that says nothing plain about schemas and
    tables, is left out: an engine could only take it too widely.
    """
    held = set(roles)
    found = {
        tables
        for rule in rbac.policies.policies
        if rule.effect == PolicyEffect.ALLOW
        and held.intersection(rule.principal_roles)
        and not rule.principal_attributes
        and not rule.resource_attributes
        and fnmatch.fnmatchcase(action, rule.action)
        and fnmatch.fnmatchcase("table", rule.resource_type)
        and (tables := _tables(rule.resource_id_pattern, environment)) is not None
    }
    return (EVERY_TABLE,) if EVERY_TABLE in found else tuple(sorted(found))


_PLAIN = re.compile(r"[\w*-]+")


def _tables(pattern: str, environment: str | None) -> Tables | None:
    """What a rule's pattern says about tables, as ``allows_on_table`` takes it."""
    if pattern.startswith("env="):
        where, about, pattern = pattern.partition("|")
        if environment is None or not fnmatch.fnmatchcase(f"env={environment}", where):
            return None
        pattern = pattern.removeprefix("table_name=")
        if not about:
            return None
    schema, dot, table = pattern.partition(".")
    if not dot:
        # Without a dot, only a * at the end reaches the table.
        if not schema.endswith("*"):
            return None
        table = "*"
    return Tables(schema, table) if _PLAIN.fullmatch(schema) and _PLAIN.fullmatch(table) else None
