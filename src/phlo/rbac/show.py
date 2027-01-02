"""Answers to SHOW USERS, SHOW ROLES, SHOW GRANTS and SHOW MASKS, out of the project's access files."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from phlo.rbac.files import ACTIONS, table_rules
from phlo.rbac.hidden import whom
from phlo.rbac.models import BUILT_IN_ROLES, CanonicalRBAC, PolicyRule
from phlo.rbac.statements import Privilege, Show, StatementInvalid, Tables
from phlo.security.access_policy import (
    AccessPolicies,
    TableAccessPolicy,
    is_emptied,
    policies_for_table,
)
from phlo.security.labels import Followed

_PRIVILEGES: tuple[Privilege, ...] = ("select", "write")
_GRANTS = ("privilege", "on", "role", "rule")


@dataclass(frozen=True, slots=True)
class Answer:
    """A table to show."""

    columns: tuple[str, ...]
    rows: list[dict[str, Any]]

    @classmethod
    def of(cls, columns: tuple[str, ...], rows: Iterable[tuple[Any, ...]]) -> Answer:
        return cls(columns, [dict(zip(columns, row, strict=True)) for row in rows])


def answer(rbac: CanonicalRBAC, show: Show, mine: Iterable[str] = ()) -> Answer:
    """Answer ``show``. ``mine`` are the roles of whoever asks, for SHOW GRANTS by itself."""
    if show.name is not None and show.kind == "role" and show.name not in every_role(rbac):
        raise StatementInvalid(f"There is no role {show.name}.")
    match show.what:
        case "users":
            return show_users(rbac)
        case "roles":
            return show_roles(rbac)
        case "grants_of" if show.name:
            return grants_of_role(rbac, show.name)
        case "grants_on" if show.tables:
            return grants_on_tables(rbac, show.tables)
    if show.name is None:
        return grants_to_roles(rbac, mine)
    if show.kind == "role":
        return grants_to_roles(rbac, (show.name,))
    people = rbac.roles.subjects
    subjects = people.users if show.kind == "user" else people.services
    if show.name not in subjects:
        raise StatementInvalid(
            f"access/roles.yaml does not name {show.name}. "
            "Someone who is not in it has the roles of their groups at your sign-in service."
        )
    return grants_to_roles(rbac, subjects[show.name] or ())


def every_role(rbac: CanonicalRBAC) -> list[str]:
    """The roles that there are, those that come with phlo included."""
    return sorted({*BUILT_IN_ROLES, *rbac.roles.roles})


def show_users(rbac: CanonicalRBAC) -> Answer:
    """Everyone whom roles.yaml names."""
    people = rbac.roles.subjects
    return Answer.of(
        ("name", "kind", "roles"),
        (
            (name, kind, ", ".join(roles or ()))
            for kind, subjects in (("user", people.users), ("service", people.services))
            for name, roles in sorted(subjects.items())
        ),
    )


def show_roles(rbac: CanonicalRBAC, only: Iterable[str] | None = None) -> Answer:
    """The roles, or those in ``only``."""
    wanted = None if only is None else set(only)
    defined = rbac.roles.roles
    return Answer.of(
        ("name", "about", "includes", "comes_with_phlo"),
        (
            (
                name,
                defined[name].description if name in defined else None,
                ", ".join(sorted(rbac.roles.get_effective_roles(name) - {name})),
                name in BUILT_IN_ROLES,
            )
            for name in every_role(rbac)
            if wanted is None or name in wanted
        ),
    )


def grants_to_roles(rbac: CanonicalRBAC, roles: Iterable[str]) -> Answer:
    """What ``roles`` may do together, tables first."""
    held = {one for role in roles for one in rbac.roles.get_effective_roles(role)}
    rows = {
        (privilege, _where(rule), role, rule.policy_id)
        for rule in rbac.policies.policies
        for role in sorted(held.intersection(rule.principal_roles))
        for privilege in _privileges(rule)
    }
    order = {privilege.upper(): at for at, privilege in enumerate(_PRIVILEGES)}
    return Answer.of(
        _GRANTS, sorted(rows, key=lambda row: (order.get(row[0], len(order)), *row[1:]))
    )


def grants_of_role(rbac: CanonicalRBAC, role: str) -> Answer:
    """Who has ``role``, by name or through another role."""
    people = rbac.roles.subjects
    rows: list[tuple[str, str, str]] = []
    for kind, subjects in (("user", people.users), ("service", people.services)):
        for name, roles in sorted(subjects.items()):
            through = [one for one in roles or () if role in rbac.roles.get_effective_roles(one)]
            if through:
                rows.append((name, kind, role if role in through else through[0]))
    rows += [
        (name, "role", role)
        for name in sorted(rbac.roles.roles)
        if name != role and role in rbac.roles.get_effective_roles(name)
    ]
    return Answer.of(("name", "kind", "through"), rows)


def grants_on_tables(rbac: CanonicalRBAC, tables: Tables) -> Answer:
    """Which roles may use all of ``tables``."""
    rows = [
        (privilege.upper(), _where(rule), role, rule.policy_id)
        for privilege in _PRIVILEGES
        for role in every_role(rbac)
        for rule in table_rules(rbac, (role,), privilege, tables)
    ]
    return Answer.of(_GRANTS, rows)


def show_hidden(policies: AccessPolicies | None, tables: Tables | None) -> Answer:
    """What is hidden of ``tables``, or of every table, and from whom."""
    if policies is None:
        found: list[TableAccessPolicy] = []
    elif tables is None:
        found = policies.tables
    elif tables.pattern.endswith("*"):
        schema = tables.pattern.removesuffix("*").removesuffix(".").lower()
        found = [one for one in policies.tables if schema in ("", one.schema_name.lower())]
    else:
        found = policies_for_table(policies, *tables.pattern.split("."))
    rows = [
        (one.table, hides, shows, whom(one.model_dump(exclude_none=True)))
        for one in sorted(found, key=lambda one: one.table)
        for hides, shows in [
            *(
                (column, _shown_instead(one, column))
                for column in one.column_masks
                if column not in one.because or one.because[column].expected
            ),
            *([("rows", f"where {one.row_filter}")] if one.row_filter else []),
        ]
    ]
    return Answer.of(("table", "hides", "shows", "from"), rows)


def _shown_instead(entry: TableAccessPolicy, column: str) -> str:
    mask = entry.column_masks[column]
    because = entry.because.get(column)
    shown = "nothing" if is_emptied(mask) else mask
    return f"{shown}, as it has the label {because.label}" if because else shown


def show_labels(
    followed: Followed, policies: AccessPolicies | None, tables: Tables | None
) -> Answer:
    """Every column with a label, what it was made from, and from whom it is hidden."""
    rules: dict[str, list[str]] = {}
    for rule in policies.labels if policies is not None else ():
        rules.setdefault(rule.label, []).append(whom(rule.model_dump(exclude_none=True)))
    rows = [
        (
            table,
            column,
            label,
            f"{origin.table}.{origin.column}" if origin else None,
            " and ".join(rules.get(label, ["nobody"])),
        )
        for table, columns in followed.tables.items()
        if tables is None or fnmatch.fnmatch(table, tables.pattern.lower())
        for column, labels in columns.items()
        for label, origin in labels.items()
    ]
    return Answer.of(("table", "column", "label", "made_from", "hidden_from"), rows)


def _privileges(rule: PolicyRule) -> list[str]:
    """What a rule is called in SQL: SELECT and WRITE for tables, and otherwise its action."""
    if not fnmatch.fnmatch("table", rule.resource_type):
        return [rule.action]
    about_tables: list[str] = [
        privilege.upper()
        for privilege in _PRIVILEGES
        if fnmatch.fnmatch(ACTIONS[privilege], rule.action)
    ]
    return about_tables if rule.action in ACTIONS.values() else [*about_tables, rule.action]


def _where(rule: PolicyRule) -> str:
    kind = "" if rule.resource_type in {"*", "table"} else f"{rule.resource_type} "
    pattern = rule.resource_id_pattern
    if pattern.startswith("env="):
        env, _, rest = pattern.removeprefix("env=").partition("|")
        rest = rest.removeprefix("table_name=") or "*"
        return f"{kind}{rest}" + ("" if env == "*" else f" in {env}")
    return f"{kind}{pattern}"
