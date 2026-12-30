"""What the roles other than admin may do in a lakehouse that phlo sets up.

Nobody has one of these roles until somebody gives it to them. The rules are
written into ``policies.yaml``, where they are the user's to change: a rule that
somebody removed does not come back.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from phlo.rbac.models import BuiltInRole

_ANYWHERE = "everywhere"
# How the ids begin of the rules that phlo writes, those of the first administrator included.
_WRITTEN_BY_PHLO = ("starting-", "observatory-dev-")

# An action, the kind of thing it is for, and which of those. No environment has these.
_Rule = tuple[str, str, tuple[str, ...]]

_SEE: tuple[_Rule, ...] = (
    ("platform_metadata.read", "platform_metadata", ("*",)),
    ("service.read", "service", ("project", "name=*")),
    ("observability.read", "observability", ("project", "run_id=*")),
    ("run.read", "run", ("project_id=*",)),
    ("data_catalog.read", "data_catalog", ("*",)),
    ("table.read", "project", ("project",)),
)
# What services print can hold values from the data, so only those who fix things read it.
_LOOK_INSIDE: tuple[_Rule, ...] = (
    ("audit.read", "audit", ("project", "run_id=*", "asset_key=*")),
    ("maintenance.read", "maintenance", ("project",)),
)

_EVERYWHERE: Mapping[BuiltInRole, tuple[_Rule, ...]] = {
    "viewer": _SEE,
    "analyst": _SEE,
    "developer": (
        *_SEE,
        *_LOOK_INSIDE,
        ("data_catalog.edit", "data_catalog", ("*",)),
        ("object.write", "project", ("project",)),
    ),
    "operator": (*_SEE, *_LOOK_INSIDE),
}

# An action and the kind of thing it is for, in each environment.
_IN_ENVIRONMENT: Mapping[BuiltInRole, tuple[tuple[str, str], ...]] = {
    "viewer": (("*.read", "*"),),
    # run.execute on the project runs notebooks. Pipelines take asset.execute.
    "analyst": (
        ("*.read", "*"),
        ("table.query", "*"),
        ("object.write", "project"),
        ("run.execute", "project"),
    ),
    "developer": (
        ("*.read", "*"),
        ("table.query", "*"),
        ("table.write", "*"),
        ("object.write", "*"),
        ("asset.execute", "*"),
        ("asset.manage", "*"),
        ("run.execute", "*"),
        ("run.manage", "*"),
        ("catalog.manage", "*"),
    ),
    # Runs pipelines and stops them, and changes nothing that people wrote.
    "operator": (
        ("*.read", "*"),
        ("asset.execute", "asset"),
        ("asset.manage", "asset"),
        ("run.manage", "run"),
    ),
}

STARTING_ROLES: tuple[BuiltInRole, ...] = tuple(_IN_ENVIRONMENT)


def starting_rules(
    environments: Iterable[str],
    policies: Sequence[object] = (),
    defined_roles: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Return the rules to add to ``policies``, so that each role can do its work.

    A role that somebody already wrote rules for, or listed in ``roles.yaml``, is
    left to them. One that has phlo's rules gets those for a new environment only.
    """
    existing = [policy for policy in policies if isinstance(policy, dict)]
    ids = [str(policy.get("policy_id")) for policy in existing]
    taken = {*defined_roles, *(role for policy in existing for role in _roles_of(policy))}
    environments = list(environments)
    started = any(_is_ours(policy_id, role) for policy_id in ids for role in STARTING_ROLES)
    # An environment is not new once any rule that phlo wrote names it, also where somebody
    # removed what these roles could do there.
    seen = {
        _pattern_of(policy)
        for policy in existing
        if str(policy.get("policy_id")).startswith(_WRITTEN_BY_PHLO)
    }
    unseen = [one for one in environments if seen.isdisjoint(_in_environment(one))]
    added: list[dict[str, Any]] = []
    for role in STARTING_ROLES:
        if any(_is_ours(policy_id, role) for policy_id in ids):
            new = unseen
        elif started or role in taken:
            continue
        else:
            new = environments
            added.extend(
                _rule(role, _ANYWHERE, action, kind, pattern, index)
                for action, kind, patterns in _EVERYWHERE[role]
                for index, pattern in enumerate(patterns)
            )
        added.extend(
            _rule(role, f"in-{environment}", action, kind, pattern, index)
            for environment in new
            for action, kind in _IN_ENVIRONMENT[role]
            for index, pattern in enumerate(_in_environment(environment))
        )
    return added


# What everyone needs to find their way: which services there are and how the runs went. Saved
# queries and notebooks are theirs to write, and a notebook reads tables only as their role may.
_A_NEW_ROLE: tuple[_Rule, ...] = (
    ("platform_metadata.read", "platform_metadata", ("*",)),
    ("service.read", "service", ("project", "name=*")),
    ("run.read", "run", ("project_id=*",)),
    ("object.read", "*", ("env=*",)),
    ("object.write", "project", ("env=*",)),
    ("run.execute", "project", ("env=*",)),
)


def rules_of_a_new_role(role: str) -> list[dict[str, Any]]:
    """Return what a role that somebody makes may do before it is given any table."""
    return [
        _rule(role, _ANYWHERE, action, kind, pattern, index)
        for action, kind, patterns in _A_NEW_ROLE
        for index, pattern in enumerate(patterns)
    ]


def _in_environment(environment: str) -> tuple[str, str]:
    return f"env={environment}", f"env={environment}|*"


def _is_ours(policy_id: str, role: str) -> bool:
    return policy_id.startswith(f"starting-{role}-")


def _roles_of(policy: Mapping[str, Any]) -> list[str]:
    principal = policy.get("principal")
    roles = principal.get("roles") if isinstance(principal, dict) else None
    return [str(role) for role in roles] if isinstance(roles, list) else []


def _pattern_of(policy: Mapping[str, Any]) -> str:
    resource = policy.get("resource")
    return str(resource.get("id_pattern")) if isinstance(resource, dict) else ""


def _rule(
    role: str, where: str, action: str, kind: str, pattern: str, index: int
) -> dict[str, Any]:
    what = action.replace("*", "all").replace(".", "-")
    about = "" if kind == "*" else f"-{kind}"
    return {
        "policy_id": f"starting-{role}-{where}-{what}{about}-{index}",
        "effect": "allow",
        "principal": {"roles": [role]},
        "action": action,
        "resource": {"type": kind, "id_pattern": pattern},
    }
