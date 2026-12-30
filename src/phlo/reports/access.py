"""Who saved a report, and who may open or change it.

A report is built with the access of whoever saved it last, so that they can show
others what they see themselves. A file alone can never name that person: anybody
who can change the project's files could then read as somebody else. So phlo keeps
its own record of each save, under ``.phlo/report-saves/``, with what was saved. A
report that was changed in another way is built as for nobody phlo knows, until
somebody saves it in Observatory again.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import AuthPrincipal, Principal
from phlo.identity.bridge import (
    ROLE_IN_USE,
    IdentityBridge,
    IdentityBridgeConfig,
    checked_email,
    create_regulated_bridge,
)
from phlo.project_files import digest
from phlo.security.reader import Reader

if TYPE_CHECKING:
    from collections.abc import Mapping

    from phlo.capabilities.report_renderers import ReportOutline
    from phlo.reports.files import People, ReportFile

SAVES = Path(".phlo") / "report-saves"


@dataclass(frozen=True, slots=True)
class Person:
    """Somebody as the sign-in service knew them when they saved. Never what they may do."""

    subject: str
    kind: str = "user"
    email: str | None = None
    groups: tuple[str, ...] = ()
    # The one role they worked in, or None when all of theirs counted.
    role: str | None = None

    @classmethod
    def of(cls, actor: AuthPrincipal) -> Person:
        """The caller of a request."""
        return cls(
            subject=actor.subject,
            kind=actor.principal_type,
            # Only one that was checked, since roles.yaml can name people by it.
            email=checked_email(actor),
            groups=tuple(actor.groups),
            role=actor.attributes.get(ROLE_IN_USE),
        )

    def principal(self) -> AuthPrincipal:
        """The same person, to ask what they may do now."""
        return AuthPrincipal(
            subject=self.subject,
            principal_type=self.kind,
            email=self.email,
            groups=self.groups,
            attributes={ROLE_IN_USE: self.role} if self.role else {},
        )

    @property
    def names(self) -> frozenset[str]:
        """What the project's files can call them."""
        return frozenset(filter(None, (self.subject, self.email)))


@dataclass(frozen=True, slots=True)
class Save:
    """Who has a report, who saved it last, and exactly what they saved."""

    author: Person
    saved_by: Person
    content: str
    saved_at: str


def content_digest(file: ReportFile, outline: ReportOutline) -> str:
    """Names what a build of this report reads and who sees it, with everything it includes."""
    return digest(
        json.dumps(
            [
                file.name,
                file.text,
                file.settings.model_dump(mode="json"),
                dict(outline.queries),
                {key: str(value) for key, value in outline.parameters.items()},
            ],
            sort_keys=True,
        )
    )


def record_save(
    root: Path, file: ReportFile, outline: ReportOutline, *, author: Person, saved_by: Person
) -> Save:
    """Note that somebody who may do so saved this report."""
    save = Save(author, saved_by, content_digest(file, outline), datetime.now(UTC).isoformat())
    path = _record(root, file.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(_as_json(save), sort_keys=True), encoding="utf-8")
    temporary.replace(path)
    return save


def read_save(root: Path, name: str) -> Save | None:
    """The last save of a report, or None when it was never saved through phlo."""
    try:
        data = json.loads(_record(root, name).read_text(encoding="utf-8"))
        return Save(
            author=_person(data["author"]),
            saved_by=_person(data["saved_by"]),
            content=str(data["content"]),
            saved_at=str(data["saved_at"]),
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return None  # Unreadable is the same as never saved: nobody's access is used.


def forget_save(root: Path, name: str) -> None:
    """Forget who saved a report that is gone, so that a new one of its name starts afresh."""
    _record(root, name).unlink(missing_ok=True)


def builds_as(save: Save | None, file: ReportFile, outline: ReportOutline) -> Person | None:
    """Whose access a build of the report uses, or None for that of nobody phlo knows."""
    if save is None or save.content != content_digest(file, outline):
        return None
    return save.saved_by


@dataclass(frozen=True, slots=True)
class ReportAccess:
    """What somebody may do with one report."""

    open: bool
    edit: bool
    # Who may open it, when it is built, where it goes, and whether it is there at all.
    manage: bool


def access_to(
    file: ReportFile, save: Save | None, reader: Reader | None, *, manages_all: bool
) -> ReportAccess:
    """What ``reader`` may do with a report.

    Its author, and whoever ``manages_all`` reports, may do everything. A report
    that nobody saved through phlo has no author, so only the latter manage it.
    """
    if reader is None:
        everyone = file.settings.readers.everyone
        return ReportAccess(open=manages_all or everyone, edit=manages_all, manage=manages_all)
    author = save is not None and bool(save.author.names & reader.names)
    manage = manages_all or author
    edit = manage or includes(file.settings.editors, reader)
    return ReportAccess(edit or includes(file.settings.readers, reader), edit, manage)


def includes(people: People, reader: Reader) -> bool:
    """Whether somebody is one of ``people``, with the roles that they work in now."""
    return (
        people.everyone
        or bool(reader.names & set(people.users))
        or bool(reader.working_as & set(people.roles))
    )


def person_now(root: Path, person: Person) -> tuple[Reader, Principal]:
    """What a person may see at this moment, by the project's rules as they are now.

    Raises ``ValueError`` when they no longer have the role that they saved it in.
    """
    from phlo.rbac.config import RBACConfigLoader
    from phlo.security.mode import is_regulated

    try:
        rbac = RBACConfigLoader(root).load()
    except FileNotFoundError:
        rbac = None
    bridge = (
        create_regulated_bridge(canonical_rbac=rbac)
        if is_regulated()
        else IdentityBridge(IdentityBridgeConfig(canonical_rbac=rbac))
    )
    held = bridge.canonicalize(replace(person, role=None).principal())
    working = bridge.canonicalize(person.principal())
    return Reader(person.names, frozenset(held.roles), frozenset(working.roles)), working


def _record(root: Path, name: str) -> Path:
    return root / SAVES / f"{name}.json"


def _as_json(save: Save) -> dict[str, Any]:
    def one(person: Person) -> dict[str, Any]:
        return {
            "subject": person.subject,
            "kind": person.kind,
            "email": person.email,
            "groups": list(person.groups),
            "role": person.role,
        }

    return {
        "author": one(save.author),
        "saved_by": one(save.saved_by),
        "content": save.content,
        "saved_at": save.saved_at,
    }


def _person(data: Mapping[str, Any]) -> Person:
    return Person(
        subject=str(data["subject"]),
        kind=str(data["kind"]),
        email=data["email"] if isinstance(data["email"], str) else None,
        groups=tuple(str(item) for item in data["groups"]),
        role=data["role"] if isinstance(data["role"], str) else None,
    )
