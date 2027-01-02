"""Changes to the project's access files, worked out before anything is written.

``access/roles.yaml`` and ``access/policies.yaml`` decide who may do what, and
nothing else does. Observatory, the SQL statements about access and ``phlo
authz sql`` all change them through here, so a comment that someone wrote in
them stays and a change that would lock everybody out is refused.
"""

from __future__ import annotations

import copy
import fnmatch
import os
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from phlo.config.layout import POLICIES_FILE, ROLES_FILE
from phlo.config.project_file import FileChange
from phlo.config.yaml_blocks import render_changes
from phlo.rbac.hidden import HiddenEditor
from phlo.rbac.models import (
    BUILT_IN_ROLES,
    CanonicalAction,
    CanonicalRBAC,
    PoliciesConfig,
    PolicyRule,
    RolesConfig,
)
from phlo.rbac.refused import AccessRefused
from phlo.rbac.starting_rules import rules_of_a_new_role
from phlo.rbac.statements import (
    AccessChange,
    CreateRole,
    CreateUser,
    DropRole,
    DropUser,
    HiddenChange,
    HideLabel,
    Mask,
    NotPersonal,
    Privilege,
    RoleGrant,
    RowFilter,
    SetLabel,
    TableGrant,
    Tables,
)
from phlo.yaml_reader import load_yaml

ACTIONS: Mapping[Privilege, str] = {
    "select": CanonicalAction.TABLE_QUERY.value,
    "write": CanonicalAction.TABLE_WRITE.value,
}
_MAY: Mapping[Privilege, str] = {"select": "read", "write": "change"}
_SUBJECTS = {"user": "users", "service": "services"}


@dataclass(frozen=True, slots=True)
class AccessPlan:
    """What a change does to the access files, and what to tell the person who asked."""

    did: list[str]
    files: list[FileChange]
    after: CanonicalRBAC
    # What is not as they may expect.
    notes: list[str] = field(default_factory=list)
    # Those whose roles the files decide from now on, whatever groups they are in.
    newly_listed: list[str] = field(default_factory=list)
    # The project's settings afterwards, when what is hidden changes.
    settings: dict[str, Any] | None = None


def plan_access(root: Path, changes: Sequence[AccessChange]) -> AccessPlan:
    """Work out what ``changes`` do together. Nothing is written.

    Raises ``AccessRefused`` when one of them cannot be made, or when nobody
    would be an administrator afterwards.
    """
    texts = {name: _read(root, name) for name in (ROLES_FILE, POLICIES_FILE)}
    documents = {name: _document(name, text) for name, text in texts.items()}
    before = _checked(documents)
    editor = _Editor(
        copy.deepcopy(documents[ROLES_FILE]), copy.deepcopy(documents[POLICIES_FILE]), root
    )
    for change in changes:
        editor.make(change)
    updated = {ROLES_FILE: editor.roles, POLICIES_FILE: editor.policies}
    after = _checked(updated)
    if administrators(before) and not administrators(after):
        raise AccessRefused(
            "Nobody would be an administrator afterwards, so nothing was changed. "
            "Make someone else one first."
        )
    files = [
        FileChange(name, texts[name], render_changes(texts[name], document))
        for name, document in updated.items()
        if document != documents[name]
    ]
    for change in files:
        if load_yaml(change.after) != updated[change.path]:
            raise AccessRefused(f"{change.path} is written in a way that phlo cannot change.")
    hidden = editor.hidden.files() if editor.hidden is not None else []
    if editor.hidden is not None:
        editor.notes += editor.hidden.still_open()
    return AccessPlan(
        editor.did,
        [*files, *hidden],
        after,
        editor.notes,
        editor.newly_listed,
        editor.hidden.settings if editor.hidden is not None and hidden else None,
    )


def write_access(root: Path, plan: AccessPlan) -> None:
    """Write a plan. Nothing is written when someone edited one of the files meanwhile."""
    for change in plan.files:
        path = root / change.path
        if (path.read_text(encoding="utf-8") if path.is_file() else "") != change.before:
            raise AccessRefused(
                f"{change.path} was edited in the meantime, so nothing was changed. Try again."
            )
    for change in plan.files:
        _replace(root / change.path, change.after)


def administrators(rbac: CanonicalRBAC) -> frozenset[str]:
    """The people who may decide who has access."""
    return frozenset(
        subject
        for subject in rbac.roles.subjects.users
        if may_give_access(rbac, rbac.effective_roles_for_subject(subject, "user"))
    )


def may_give_access(rbac: CanonicalRBAC, roles: Iterable[str]) -> bool:
    """Whether one of ``roles`` may decide who has access."""
    held = set(roles)
    return any(
        held.intersection(rule.principal_roles)
        and not rule.principal_attributes
        and not rule.resource_attributes
        and fnmatch.fnmatch(CanonicalAction.ADMIN_MANAGE.value, rule.action)
        and fnmatch.fnmatch("admin", rule.resource_type)
        and fnmatch.fnmatch("project", rule.resource_id_pattern)
        for rule in rbac.policies.policies
    )


def table_rules(
    rbac: CanonicalRBAC, roles: Iterable[str], privilege: Privilege, tables: Tables
) -> list[PolicyRule]:
    """The rules that let one of ``roles`` use all of ``tables``."""
    held = set(roles)
    return [
        rule
        for rule in rbac.policies.policies
        if held.intersection(rule.principal_roles)
        and fnmatch.fnmatch(ACTIONS[privilege], rule.action)
        and fnmatch.fnmatch("table", rule.resource_type)
        and _covers(rule.resource_id_pattern, tables.pattern)
    ]


def _covers(pattern: str, tables: str) -> bool:
    if pattern.startswith("env="):
        _, _, pattern = pattern.partition("|")
        pattern = pattern.removeprefix("table_name=") or "*"
    return fnmatch.fnmatch(tables, pattern)


class _Editor:
    """Makes one change after another in the two documents."""

    def __init__(self, roles: dict[str, Any], policies: dict[str, Any], root: Path) -> None:
        self._root = root
        self.roles = roles
        self.policies = policies
        self.did: list[str] = []
        self.notes: list[str] = []
        self.newly_listed: list[str] = []
        # Read when a change is about it: the rest works without the project's settings.
        self.hidden: HiddenEditor | None = None

    def make(self, change: AccessChange) -> None:
        match change:
            case CreateRole():
                self._create_role(change)
            case DropRole():
                self._drop_role(change)
            case CreateUser():
                self._create_user(change)
            case DropUser():
                self._drop_user(change)
            case RoleGrant(kind="role"):
                self._include(change)
            case RoleGrant():
                self._assign(change)
            case TableGrant():
                self._grant_tables(change)
            case Mask() | RowFilter() | NotPersonal() | SetLabel() | HideLabel():
                self._hide(change)

    # -- roles ---------------------------------------------------------------------------------

    def _create_role(self, change: CreateRole) -> None:
        name = change.name
        if self._is_role(name):
            if not change.unless_there:
                raise AccessRefused(f"There is a role {name} already.")
            self.did.append(f"The role {name} was there already.")
            return
        role: dict[str, Any] = {"description": change.about} if change.about else {}
        self._section(self.roles, "roles")[name] = role
        self._rules().extend(rules_of_a_new_role(name))
        self.did.append(f"Made the role {name}. It may not read any table yet.")

    def _drop_role(self, change: DropRole) -> None:
        name = change.name
        if name in BUILT_IN_ROLES:
            raise AccessRefused(
                f"phlo comes with the role {name}, so it cannot be dropped. "
                "Take away what it may do with REVOKE instead."
            )
        if not self._is_role(name):
            if not change.if_there:
                raise AccessRefused(_no_role(name))
            self.did.append(f"There was no role {name}.")
            return
        if named := self._hidden().hidden_from_role(name):
            raise AccessRefused(
                f"Rules that hide {_listed(named)} name the role {name}. "
                "SHOW MASKS lists them; change those first."
            )
        del self._section(self.roles, "roles")[name]
        for other in self._section(self.roles, "roles").values():
            if isinstance(other, dict) and name in (other.get("inherits") or []):
                _set_list(other, "inherits", [one for one in other["inherits"] if one != name])
        lost = [
            subject
            for people in self._everyone()
            for subject, roles in people.items()
            if name in roles
        ]
        for people in self._everyone():
            for subject, roles in people.items():
                if name in roles:
                    people[subject] = [one for one in roles if one != name]
        self._take_rules_from(name, lambda _rule: True)
        self.did.append(f"Dropped the role {name}.")
        if lost:
            self.notes.append(f"{_listed(lost)} had it, and {_lost(len(lost))} it with that.")

    def _include(self, change: RoleGrant) -> None:
        defined = self._section(self.roles, "roles")
        for name in change.names:
            self._need_roles((name, *change.roles))
            role = defined.setdefault(name, {})
            if not isinstance(role, dict):
                role = defined[name] = {}
            has = list(role.get("inherits") or [])
            if change.give:
                if name in change.roles:
                    raise AccessRefused(f"The role {name} cannot include itself.")
                _set_list(
                    role, "inherits", [*has, *(one for one in change.roles if one not in has)]
                )
                self.did.append(f"Whoever has {name} now has {_listed(change.roles)} too.")
            else:
                missing = [one for one in change.roles if one not in has]
                if missing:
                    raise AccessRefused(f"The role {name} does not include {_listed(missing)}.")
                _set_list(role, "inherits", [one for one in has if one not in change.roles])
                self.did.append(f"{name} does not include {_listed(change.roles)} anymore.")

    # -- people --------------------------------------------------------------------------------

    def _create_user(self, change: CreateUser) -> None:
        people = self._people("user")
        if change.name in people:
            if not change.unless_there:
                raise AccessRefused(f"{change.name} is there already.")
            self.did.append(f"{change.name} was there already.")
            return
        people[change.name] = []
        self.newly_listed.append(change.name)
        self.did.append(f"Added {change.name}, who has no role yet. Give one with GRANT ROLE.")

    def _drop_user(self, change: DropUser) -> None:
        people = self._people(change.kind)
        if change.name not in people:
            if not change.if_there:
                raise AccessRefused(f"There is nobody called {change.name} in {ROLES_FILE}.")
            self.did.append(f"There was nobody called {change.name}.")
            return
        del people[change.name]
        self.did.append(f"Removed {change.name}.")
        if change.kind == "service":
            return
        self.notes.append(
            f"The groups of {change.name} at your sign-in service count again, if you have one. "
            f"To keep someone out, leave them in with no role instead."
        )

    def _assign(self, change: RoleGrant) -> None:
        self._need_roles(change.roles)
        people = self._people(change.kind)
        for name in change.names:
            has = people.get(name)
            if change.give:
                if has is None and change.kind == "user":
                    self.newly_listed.append(name)
                has = has or []
                new = [one for one in change.roles if one not in has]
                people[name] = [*has, *new]
                self.did.append(
                    f"{name} has the {_roles(new)} now."
                    if new
                    else f"{name} had the {_roles(change.roles)} already."
                )
                continue
            missing = [one for one in change.roles if one not in (has or [])]
            if missing or has is None:
                raise AccessRefused(f"{name} does not have the {_roles(missing)}.")
            people[name] = [one for one in has if one not in change.roles]
            self.did.append(
                f"{name} does not have the {_roles(change.roles)} anymore."
                + ("" if people[name] else " They have no role left, so they cannot do anything.")
            )

    # -- tables --------------------------------------------------------------------------------

    def _hide(self, change: HiddenChange) -> None:
        if not isinstance(change, NotPersonal | SetLabel):
            self._check_who(change)
        hidden = self._hidden()
        hidden.make(change)
        self.did += hidden.did
        self.notes += hidden.notes
        hidden.did, hidden.notes = [], []

    def _check_who(self, change: Mask | RowFilter | HideLabel) -> None:
        who = change.who
        if isinstance(change, HideLabel):
            hides = change.so
        else:
            hides = (change.instead if isinstance(change, Mask) else change.only) is not None
        if who is not None and hides:
            self._need_roles(who.roles)
            unknown = [
                one for one in who.users if not any(one in people for people in self._everyone())
            ]
            if unknown:
                self.notes.append(
                    f"{ROLES_FILE} does not name {_listed(unknown)}, so check how you wrote that."
                )

    def _hidden(self) -> HiddenEditor:
        self.hidden = self.hidden or HiddenEditor.of(self._root)
        return self.hidden

    def _grant_tables(self, change: TableGrant) -> None:
        self._need_roles(change.roles)
        for role in change.roles:
            for privilege in change.privileges:
                if change.give:
                    self._let(role, privilege, change.tables)
                else:
                    self._stop(role, privilege, change.tables)

    def _let(self, role: str, privilege: Privilege, tables: Tables) -> None:
        now = self._now()
        if table_rules(now, now.roles.get_effective_roles(role), privilege, tables):
            self.did.append(f"{role} could {_MAY[privilege]} {tables} already.")
            return
        taken = {str(rule.get("policy_id")) for rule in self._rules()}
        policy_id = f"grant-{role}-{privilege}-{tables.pattern}"
        while policy_id in taken:
            policy_id += "-again"
        self._rules().append(
            {
                "policy_id": policy_id,
                "effect": "allow",
                "principal": {"roles": [role]},
                "action": ACTIONS[privilege],
                "resource": {"type": "table", "id_pattern": tables.pattern},
            }
        )
        self.did.append(f"{role} may {_MAY[privilege]} {tables} now.")

    def _stop(self, role: str, privilege: Privilege, tables: Tables) -> None:
        def about_these(rule: Mapping[str, Any]) -> bool:
            resource = rule.get("resource") or {}
            return (
                rule.get("action") == ACTIONS[privilege]
                and resource.get("type", "*") in {"table", "*"}
                and _covers(tables.pattern, _tables_of(str(resource.get("id_pattern", "*"))))
            )

        taken = self._take_rules_from(role, about_these)
        now = self._now()
        left = table_rules(now, now.roles.get_effective_roles(role), privilege, tables)
        if left:
            why = _why_still(role, privilege, tables, left[0])
            if not taken:
                raise AccessRefused(why)
            self.notes.append(why)
        if taken:
            self.did.append(
                f"Took away the rule that let {role} {_MAY[privilege]} {tables}."
                if left
                else f"{role} may not {_MAY[privilege]} {tables} anymore."
            )
        else:
            self.did.append(f"{role} could not {_MAY[privilege]} {tables} already.")

    # -- the documents -------------------------------------------------------------------------

    def _now(self) -> CanonicalRBAC:
        return _checked({ROLES_FILE: self.roles, POLICIES_FILE: self.policies})

    @staticmethod
    def _section(document: dict[str, Any], key: str) -> dict[str, Any]:
        section = document.get(key)
        if not isinstance(section, dict):
            section = document[key] = {}
        return section

    def _people(self, kind: str) -> dict[str, list[str]]:
        return self._section(self._section(self.roles, "subjects"), _SUBJECTS[kind])

    def _everyone(self) -> Iterator[dict[str, list[str]]]:
        subjects = self.roles.get("subjects")
        for key in _SUBJECTS.values():
            people = subjects.get(key) if isinstance(subjects, dict) else None
            if isinstance(people, dict):
                yield people

    def _rules(self) -> list[dict[str, Any]]:
        rules = self.policies.get("policies")
        if not isinstance(rules, list):
            rules = self.policies["policies"] = []
        return rules

    def _take_rules_from(self, role: str, which: Any) -> int:
        """Take ``role`` out of the rules that ``which`` picks; a rule for nobody goes."""
        kept, taken = [], 0
        for rule in self._rules():
            principal = rule.get("principal") or {}
            roles = principal.get("roles") or []
            if role not in roles or not which(rule):
                kept.append(rule)
                continue
            taken += 1
            others = [one for one in roles if one != role]
            if others:
                kept.append({**rule, "principal": {**principal, "roles": others}})
        self.policies["policies"] = kept
        return taken

    def _is_role(self, name: str) -> bool:
        return name in BUILT_IN_ROLES or name in self._section(self.roles, "roles")

    def _need_roles(self, names: Iterable[str]) -> None:
        for name in names:
            if not self._is_role(name):
                raise AccessRefused(_no_role(name))


def _tables_of(pattern: str) -> str:
    """The tables that a rule's pattern is about, without its environment."""
    if not pattern.startswith("env="):
        return pattern
    return pattern.partition("|")[2].removeprefix("table_name=") or "*"


def _why_still(role: str, privilege: Privilege, tables: Tables, rule: PolicyRule) -> str:
    through = next((one for one in rule.principal_roles if one != role), role)
    said = f"{role} may still {_MAY[privilege]} {tables}"
    if role not in rule.principal_roles:
        return f"{said}, because it includes the role {through}."
    about = Tables(_tables_of(rule.resource_id_pattern))
    if rule.action != ACTIONS[privilege]:
        return f"{said}, through the rule {rule.policy_id} in {POLICIES_FILE}."
    where = "ALL SCHEMAS" if about.pattern == "*" else f"SCHEMA {about.pattern.removesuffix('.*')}"
    return (
        f"{said}, because it may {_MAY[privilege]} {about}. "
        f"Take that away with REVOKE {privilege.upper()} ON {where} FROM ROLE {role}, "
        "and then give it what it needs."
    )


def _no_role(name: str) -> str:
    return f"There is no role {name}. Make it with CREATE ROLE {name}."


def _roles(names: Sequence[str]) -> str:
    return f"role {names[0]}" if len(names) == 1 else f"roles {_listed(names)}"


def _lost(count: int) -> str:
    return "has lost" if count == 1 else "have lost"


def _listed(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _set_list(holder: dict[str, Any], key: str, values: list[str]) -> None:
    if values:
        holder[key] = values
    else:
        holder.pop(key, None)


def _checked(documents: Mapping[str, Mapping[str, Any]]) -> CanonicalRBAC:
    try:
        rbac = CanonicalRBAC.from_configs(
            RolesConfig.from_dict(dict(documents[ROLES_FILE])),
            PoliciesConfig.from_dict(dict(documents[POLICIES_FILE])),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise AccessRefused(f"The files in access/ are not valid: {exc}") from exc
    if errors := rbac.validate():
        raise AccessRefused(f"The files in access/ are not valid: {'; '.join(errors)}")
    return rbac


def _read(root: Path, name: str) -> str:
    try:
        return (root / name).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise AccessRefused(
            f"This project has no {name}. `phlo services init` writes a first one, and keeps "
            "the settings that you have."
        ) from None


def _document(name: str, text: str) -> dict[str, Any]:
    try:
        document = load_yaml(text) or {}
    except yaml.YAMLError as exc:
        raise AccessRefused(f"{name} is not valid YAML: {exc}") from exc
    if not isinstance(document, dict):
        raise AccessRefused(f"{name} does not hold settings by name.")
    return document


def _replace(path: Path, text: str) -> None:
    """Swap the file for its new text at once: a service may read it at any moment."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        temporary.chmod(mode)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
