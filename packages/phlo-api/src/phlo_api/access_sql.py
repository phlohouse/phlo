"""SQL that shows or changes who may do what, for the Query page, notebooks and People page.

The project's ``access/`` files decide access. The API only reads them, so it
works out a change to refuse what cannot be, and the helper on the host writes
it with ``phlo authz sql``, as it does for the settings.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from fastapi import Request
from phlo.application.access_policies import change_while_running, plan_access_change
from phlo.audit.events import AuditEventType, CanonicalAuditEvent
from phlo.capabilities.authentication import NO_AUTH_USER
from phlo.capabilities.authorization import ProjectAuthorizationPolicyBackend
from phlo.capabilities.interfaces import AuthenticatedSession, AuthPrincipal
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.compliance.audit.sealed import TamperEvidentAuditSink
from phlo.compliance.signatures.service import SignatureService, SignatureServiceConfig
from phlo.compliance.signatures.step_up import project_challenge
from phlo.compliance.signatures.types import SignatureMeaning, SignatureRequest
from phlo.config.project import as_current_format
from phlo.identity.bridge import (
    DEFAULT_GROUP_ROLE_MAPPING,
    ROLE_IN_USE,
    IdentityBridge,
    IdentityBridgeConfig,
    checked_email,
)
from phlo.rbac.files import AccessPlan, AccessRefused, may_give_access
from phlo.rbac.models import CanonicalRBAC
from phlo.rbac.show import Answer, answer, show_hidden, show_labels, show_roles
from phlo.rbac.statements import (
    AccessChange,
    Mask,
    RowFilter,
    SetLabel,
    SettingsStatement,
    Show,
    Statement,
    StatementInvalid,
    UseRole,
    is_own_sql,
    read_statements,
    reason_in,
)
from phlo.security import is_regulated
from phlo.security.mode import audit_enabled, needs_second_factor
from phlo.security.policies_now import project_labels, project_policies, settings_now

from phlo_api.api.authentication import authenticate_request
from phlo_api.api.authorization import get_authorization_backend, role_bridge
from phlo_api.api.operation_controls import audit_operation, project_root, token_withholds
from phlo_api.api.v1_admin_audit import _audit_store
from phlo_api.api.v1_host_jobs import ask_host, finished_on_host
from phlo_api.errors import ConflictError, UnprocessableInputError
from phlo_api.sql_access import DataAccess, QueryDeniedError
from phlo_api.v1_contract import WireModel

_TRIES_SECONDS = 20.0

AccessChanges = Literal["possible", "no_sign_in", "not_allowed", "second_factor", "not_kept"]
_WHY_NOT: dict[AccessChanges, str] = {
    "not_allowed": "Only an administrator can change who may do what.",
    "second_factor": (
        "Changing who may do what needs a sign-in with a second factor from the last five "
        "minutes. Sign in again with one, then try again."
    ),
    "not_kept": "This project does not keep its roles in access/roles.yaml.",
}


class ChangedFile(WireModel):
    path: str
    before: str
    after: str


class AccessView(WireModel):
    """What statements about access changed, or would change."""

    did: list[str]
    # What is not as someone may expect.
    notes: list[str]
    files: list[ChangedFile]


@dataclass
class AccessWork:
    """Statements that their author may run."""

    sql: str
    subject: str
    reason: str | None = None
    answer: Answer | None = None
    plan: AccessPlan | None = None
    # A signed-in person and their session, to sign with where that is asked.
    session: AuthenticatedSession | None = None
    notes: list[str] = field(default_factory=list)
    # What is to be hidden, to try before anyone relies on it.
    hides: list[Mask | RowFilter | SetLabel] = field(default_factory=list)
    # Where to look for personal data, which only the running statement can answer.
    looks: Show | None = None
    access: DataAccess | None = None

    @property
    def changes(self) -> bool:
        """Whether this changes something, and does not only show it."""
        return self.plan is not None

    @property
    def view(self) -> AccessView | None:
        if self.plan is None:
            return None
        return AccessView(
            did=self.plan.did,
            notes=[*self.plan.notes, *self.notes],
            files=[
                ChangedFile(path=one.path, before=one.before, after=one.after)
                for one in self.plan.files
            ],
        )

    @property
    def rows(self) -> dict[str, Any]:
        """The answer as a query engine gives one."""
        return answer_rows(self.answer)


def answer_rows(shown: Answer | None) -> dict[str, Any]:
    """An answer of phlo's own as a query engine gives one."""
    return {
        "columns": [{"name": name, "type": None} for name in shown.columns] if shown else [],
        "rows": shown.rows if shown else [],
        "has_more": False,
    }


def project_backend() -> ProjectAuthorizationPolicyBackend | None:
    """The rules of the project's own files, unless something else decides access here."""
    backend = get_authorization_backend()
    return backend if isinstance(backend, ProjectAuthorizationPolicyBackend) else None


def changing_access(request: Request, access: DataAccess) -> AccessChanges:
    """Say whether this caller can change who may do what, or what is missing for it."""
    backend = project_backend()
    if backend is None or backend.rbac is None:
        return "not_kept"
    if token_withholds(request, "admin") or not access.may_give_access():
        return "not_allowed"
    return _who_is_there(request)[0]


def _who_is_there(request: Request) -> tuple[AccessChanges, AuthenticatedSession | None]:
    result = authenticate_request(request)
    if result.principal is None or result.principal.subject == NO_AUTH_USER:
        return ("second_factor" if needs_second_factor() else "no_sign_in"), None
    session = result.session
    if not isinstance(session, AuthenticatedSession):
        return "second_factor", None
    if not project_challenge().challenge(session).success:
        return ("second_factor" if needs_second_factor() else "not_allowed"), None
    return "possible", session


def read_own_sql(sql: str) -> list[Statement] | None:
    """The statements in ``sql`` when phlo answers them itself, or ``None``."""
    return read_statements(sql) if is_own_sql(sql) else None


def plan_access_sql(
    request: Request,
    actor: AuthPrincipal,
    sql: str,
    access: DataAccess,
    *,
    reason: str | None = None,
) -> AccessWork | None:
    """Check statements about access and work out what they do.

    ``None`` when ``sql`` is about something else. Raises ``StatementInvalid``
    when it cannot be done, and ``QueryDeniedError`` when this person may not.
    """
    statements = read_own_sql(sql)
    if statements is None or all(isinstance(one, SettingsStatement) for one in statements):
        return None
    work = AccessWork(sql=sql, subject=actor.subject, reason=reason or reason_in(sql))
    shows = [one for one in statements if isinstance(one, Show)]
    if shows:
        if len(statements) > 1:
            raise StatementInvalid("Run SHOW by itself.")
        if shows[0].what == "personal":
            if not access.may_see_access():
                raise QueryDeniedError(
                    "Only someone who may see who has access can look for personal data."
                    + access.said_role(),
                    code="access_show_denied",
                )
            work.looks, work.access = shows[0], access
        else:
            work.answer = _shown(shows[0], actor, access)
        return work
    if any(isinstance(one, SettingsStatement) for one in statements):
        raise StatementInvalid("Change settings and access one after the other, not together.")
    changes = [one for one in statements if not isinstance(one, Show | UseRole | SettingsStatement)]
    if len(changes) < len(statements):
        raise StatementInvalid("Run USE ROLE by itself.")
    standing = changing_access(request, access)
    if said := _WHY_NOT.get(standing):
        raise QueryDeniedError(said + access.said_role(), code="access_change_denied")
    if is_regulated() and not work.reason:
        raise StatementInvalid(
            "This lakehouse keeps a reason for each change of access. "
            "Write it above the SQL as a comment, such as -- why: she joined the team"
        )
    work.session = _who_is_there(request)[1]
    work.plan = _planned(changes)
    work.hides = [one for one in changes if isinstance(one, Mask | RowFilter | SetLabel)]
    _keep_the_door_open(work, actor)
    if standing == "possible" and work.plan.newly_listed:
        work.notes.append(
            "For someone who is in access/roles.yaml, only that file counts from now on, "
            "whatever groups they are in at your sign-in service."
        )
    return work


def _planned(changes: Sequence[AccessChange]) -> AccessPlan:
    root = project_root()
    try:
        plan = plan_access_change(root, changes)
    except AccessRefused as exc:
        raise StatementInvalid(str(exc)) from exc
    if plan.settings is not None:
        after = as_current_format(plan.settings)
        change = change_while_running(settings_now(root), after)
        plan.notes.extend(change.notes)
        if change.restart:
            plan.notes.append(
                "For programs that ask the engine themselves, restart "
                f"{' and '.join(change.restart)} once on the Services page."
            )
    return plan


def _keep_the_door_open(work: AccessWork, actor: AuthPrincipal) -> None:
    """Refuse a change after which its author could not take it back."""
    assert work.plan is not None
    after = work.plan.after
    attributes = {key: value for key, value in actor.attributes.items() if key != ROLE_IN_USE}
    bridge = IdentityBridge(
        IdentityBridgeConfig(
            canonical_rbac=after,
            group_role_mapping={} if is_regulated() else DEFAULT_GROUP_ROLE_MAPPING.copy(),
        )
    )
    if not may_give_access(after, bridge.canonicalize(replace(actor, attributes=attributes)).roles):
        raise StatementInvalid(
            "You would not be an administrator afterwards, so nothing was changed. "
            "Another administrator can do this."
        )


def _shown(show: Show, actor: AuthPrincipal, access: DataAccess) -> Answer:
    backend = project_backend()
    rbac = backend.rbac if backend is not None else None
    if not isinstance(rbac, CanonicalRBAC):
        raise StatementInvalid(_WHY_NOT["not_kept"])
    if access.may_see_access():
        if show.what in ("masks", "labels"):
            try:
                policies = project_policies()
                if show.what == "labels":
                    return show_labels(project_labels(), policies, show.tables)
            except ValueError as exc:
                raise StatementInvalid(f"access_policies are invalid: {exc}") from exc
            return show_hidden(policies, show.tables)
        return answer(rbac, show, access.principal.roles)
    names = {actor.subject, checked_email(actor)}
    usable = set(role_bridge().usable_roles(access.held))
    if show.what == "roles":
        return show_roles(rbac, usable)
    if show.what == "grants_to" and (
        show.name is None
        or (show.kind == "user" and show.name in names)
        or (show.kind == "role" and show.name in usable)
    ):
        return answer(rbac, show, access.principal.roles)
    raise QueryDeniedError(
        "Only an administrator can see what others may do. SHOW GRANTS says what you may do.",
        code="access_show_denied",
    )


async def try_hiding(work: AccessWork | None, engine: ReadOnlyQueryEngine, scope: str) -> None:
    """Have the engine read what will be shown instead, and refuse what it cannot.

    A mask or label for a column with a typing error in its name would hide nothing.
    """
    for sql in filter(None, map(_what_is_shown, work.hides if work is not None else ())):
        try:
            await engine.run(
                engine.validate(sql, scope),
                scope=scope,
                limit=1,
                budget=ReadOnlyQueryBudget(rows=1, seconds=_TRIES_SECONDS, admission_wait=5),
            )
        except (ReadOnlyQueryInvalid, ReadOnlyQueryRejected) as exc:
            raise StatementInvalid(
                f"The query engine cannot do that, so nothing was changed. {exc}"
            ) from exc
        except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
            raise StatementInvalid(
                f"phlo could not try this out first, so nothing was changed. {exc}"
            ) from exc


def _what_is_shown(change: Mask | RowFilter | SetLabel) -> str | None:
    if isinstance(change, SetLabel):
        if not change.so:
            return None
        return f'SELECT "{change.column}" AS as_it_is FROM {change.table} LIMIT 1'
    if isinstance(change, RowFilter):
        only = change.only
        return f"SELECT 1 AS a_row FROM {change.table} WHERE ({only}) LIMIT 1" if only else None
    if change.instead is None:
        return None
    return (
        f'SELECT "{change.column}" AS as_it_is, ({change.instead}) AS as_shown '
        f"FROM {change.table} LIMIT 1"
    )


async def make_access_change(work: AccessWork) -> None:
    """Have the host write the change, and use the new rules from then on."""
    if work.plan is None or not work.plan.files:
        return
    await asyncio.to_thread(_sign, work)
    _audit(work, "started")
    try:
        details = {"sql": work.sql, "by": work.subject, "why": work.reason}
        # The audit log has this with its SQL already.
        job = await ask_host(
            {"subject": work.subject, "scopes": []}, "access.change", details, seal=False
        )
        done = await finished_on_host(
            job["id"], then="Look at SHOW GRANTS in a moment.", code="access_change_waits"
        )
    except Exception:
        _audit(work, "failed")
        raise
    if (backend := project_backend()) is not None:
        await asyncio.to_thread(backend.refresh)
    _audit(work, done.state)
    if done.state != "done":
        raise ConflictError(done.said or "The host could not write the change.")


def _sign(work: AccessWork) -> None:
    """Keep an electronic signature with the reason, where regulated mode asks for one."""
    if not is_regulated() or work.plan is None:
        return
    from phlo.identity.authority import IdentityAuthority

    if work.session is None:
        raise QueryDeniedError("Only a person who signed in can change access here.")
    after = "\0".join(change.after for change in work.plan.files)
    request = SignatureRequest(
        signer_subject=work.subject,
        meaning=SignatureMeaning.APPROVED,
        action="access.change",
        record_type="access",
        record_id="project",
        record_version=hashlib.sha256(after.encode()).hexdigest(),
        justification=work.reason,
    )
    authority = IdentityAuthority()
    record = SignatureService(
        config=SignatureServiceConfig(step_up_challenge=project_challenge()),
        signature_repository=authority,
    ).sign(request, work.session)
    if not authority.consume_signature(record.signature_id, request):
        raise ConflictError("The signature for this change could not be kept.")


def _audit(work: AccessWork, outcome: str) -> None:
    did = work.plan.did if work.plan else []
    if audit_enabled():
        with _audit_store() as kept:
            TamperEvidentAuditSink(kept).write(
                CanonicalAuditEvent(
                    event_type=AuditEventType.MUTATION,
                    surface="phlo-api",
                    actor_subject=work.subject,
                    actor_type="user",
                    authentication_source="phlo-authentication",
                    action="access.change",
                    resource_type="access",
                    resource_id="project",
                    decision="allow",
                    reason_code="access_sql",
                    outcome=outcome,
                    attributes={"sql": work.sql, "why": work.reason or ""},
                )
            )
    audit_operation(
        operation="access.change",
        target="access",
        dry_run=False,
        auth={"subject": work.subject, "scopes": []},
        payload={"sql": work.sql, "why": work.reason},
        result={"outcome": outcome, "did": did},
        seal=False,
    )


def invalid(exc: StatementInvalid) -> UnprocessableInputError:
    """The error that says how to write a statement instead."""
    return UnprocessableInputError(str(exc), code="statement_invalid")


__all__ = [
    "AccessChanges",
    "AccessView",
    "AccessWork",
    "answer_rows",
    "changing_access",
    "invalid",
    "make_access_change",
    "plan_access_sql",
    "project_backend",
    "read_own_sql",
    "try_hiding",
]
