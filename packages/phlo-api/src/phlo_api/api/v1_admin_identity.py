"""Phlo-owned durable identity administration and action-bound signatures."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from typing import Annotated, Literal, TypeVar

from fastapi import APIRouter, Header, HTTPException, Query, Request
from phlo.audit.events import AuditEventType, CanonicalAuditEvent
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.capabilities.interfaces import (
    AuthenticatedSession,
    AuthorizationDecision,
    AuthPrincipal,
    ResourceRef,
)
from phlo.capabilities.read_only_query import ReadOnlyQueryEngine, ReadOnlyQueryUnavailable
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.compliance.audit.sealed import TamperEvidentAuditSink
from phlo.compliance.signatures.service import SignatureService, SignatureServiceConfig
from phlo.compliance.signatures.step_up import project_challenge, what_signing_needs
from phlo.compliance.signatures.types import SignatureMeaning, SignatureRequest
from phlo.config.process import get_process_settings
from phlo.config.project import get_environment_targets, runs_without_containers
from phlo.identity.authority import (
    IdentityAuthority,
    IdentityConflictError,
    IdentityServiceAccount,
    StoredSignature,
)
from phlo.identity.bridge import DEFAULT_GROUP_ROLE_MAPPING, checked_email
from phlo.plugins.observatory_settings import (
    SettingsScope,
    StorageUnavailableError,
    get_settings_service,
    parse_operational_settings,
)
from phlo.rbac.models import BUILT_IN_ROLES, CanonicalRBAC, SubjectAssignment
from phlo.rbac.statements import StatementInvalid
from phlo.security.enforcement import EnforcementContext
from phlo.security.mode import is_regulated
from pydantic import Field, field_validator

from phlo_api.access_sql import (
    AccessChanges,
    AccessView,
    AccessWork,
    changing_access,
    make_access_change,
    plan_access_sql,
    project_backend,
    try_hiding,
)
from phlo_api.api.authentication import authenticate_request, get_request_principal
from phlo_api.api.authorization import (
    create_decision_context,
    get_authorization_backend,
    resolve_request_principal,
    roles_in_use,
)
from phlo_api.api.operation_controls import MutationRejected
from phlo_api.api.v1_admin_audit import _audit_store
from phlo_api.errors import BackendUnavailableError, UnprocessableInputError
from phlo_api.sql_access import access_of
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 admin identity"])

SignedAction = Literal[
    "incident.resolve",
    "branch.merge",
    "staging.promote",
    "asset.audit.publish",
]
SignatureMeaningValue = Literal["approved", "released", "reviewed", "acknowledged", "authored"]
_SETTINGS_KEY = "phlo.identity.admin-settings"
_Result = TypeVar("_Result")


class RolePolicyView(WireModel):
    policy_id: str
    effect: str
    action: str
    resource_type: str
    resource_id_pattern: str
    principal_attribute_names: list[str]
    resource_attribute_names: list[str]


class RoleView(WireModel):
    name: str
    description: str | None = None
    # phlo comes with it, so it cannot be dropped.
    built_in: bool
    # People in these groups of the sign-in service have the role.
    groups: list[str]
    # Those that roles.yaml gives this role have these too.
    includes: list[str]
    policies: list[RolePolicyView]


class RoleSubjectView(WireModel):
    """Someone, or a program, that roles.yaml gives roles."""

    subject: str
    kind: Literal["user", "service"]
    roles: list[str]


class RoleCatalog(WireModel):
    assignment_scope: Literal["installation"] = "installation"
    policy_status: Literal["available", "unavailable"]
    # Whether you can give and take roles now, or what stands in the way.
    changes: AccessChanges
    # Whether a program can get a token of its own: phlo keeps those in its database.
    programs: bool
    # Whether a change has to say why.
    needs_reason: bool
    # Whether phlo can add a sign-in page itself: it is a container, so not without them.
    sign_in_page: bool
    subjects: list[RoleSubjectView]
    items: list[RoleView]


class PermissionView(WireModel):
    allowed: bool
    reason_code: str | None


class ServiceAccountView(WireModel):
    subject: str
    name: str
    roles: list[str]
    active: bool
    version: int
    created_at: str


class ServiceAccountPage(WireModel):
    items: list[ServiceAccountView]


class ServiceAccountCreate(WireModel):
    name: str = Field(min_length=1, max_length=120)
    roles: list[str] = Field(min_length=1, max_length=50)
    reason: str | None = Field(default=None, max_length=4000)

    @field_validator("name")
    @classmethod
    def _name_something(cls, name: str) -> str:
        if not (stripped := name.strip()):
            raise ValueError("Name the account.")
        return stripped


class ServiceAccountCreated(WireModel):
    account: ServiceAccountView
    token: str


class SignatureCreate(WireModel):
    action: SignedAction
    target_type: Literal[
        "incident",
        "branch",
        "promotion",
        "asset_contract",
    ]
    target_id: str = Field(min_length=1, max_length=512)
    target_version: str = Field(min_length=1, max_length=256)
    meaning: SignatureMeaningValue = "approved"
    justification: str = Field(min_length=1, max_length=4000)


class SignatureView(WireModel):
    signature_id: str
    signer_subject: str
    meaning: SignatureMeaning
    action: str
    target_type: str
    target_id: str
    target_version: str
    justification: str | None
    signed_at: str
    authentication_assurance: str
    signature_hash: str
    consumed_at: str | None


class SignaturePage(WireModel):
    items: list[SignatureView]


class AdminSettings(WireModel):
    version: int = Field(ge=0)
    values: dict[str, str | int | float | bool | None] = Field(max_length=100)


class AdminSettingsUpdate(WireModel):
    expected_version: int = Field(ge=0)
    values: dict[str, str | int | float | bool | None] = Field(max_length=100)

    @field_validator("values")
    @classmethod
    def validate_values(
        cls, values: dict[str, str | int | float | bool | None]
    ) -> dict[str, str | int | float | bool | None]:
        blocked = ("token", "password", "secret", "credential", "api_key", "private_key")
        for key, value in values.items():
            normalized = key.casefold()
            if not key.strip() or len(key) > 120:
                raise ValueError("Setting names must be 1 to 120 characters.")
            if any(part in normalized for part in blocked):
                raise ValueError("Credentials cannot be stored in Phlo settings.")
            if isinstance(value, str) and len(value) > 4000:
                raise ValueError("String settings cannot exceed 4000 characters.")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Numeric settings must be finite.")
        parse_operational_settings(values)
        return values


def _authority() -> IdentityAuthority:
    if not get_process_settings().phlo_identity_authority_enabled:
        raise BackendUnavailableError("Phlo identity authority is disabled.")
    try:
        return IdentityAuthority()
    except StorageUnavailableError as exc:
        raise BackendUnavailableError("Durable identity storage is unavailable.") from exc


def _identity_call[Result](operation: Callable[[], Result]) -> Result:
    try:
        return operation()
    except StorageUnavailableError as exc:
        raise BackendUnavailableError("Durable identity storage is unavailable.") from exc


def _actor(request: Request) -> AuthPrincipal:
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return principal


def _audit(event: CanonicalAuditEvent) -> None:
    with _audit_store() as store:
        TamperEvidentAuditSink(store).write(event)


def _view_service_account(account: IdentityServiceAccount) -> ServiceAccountView:
    return ServiceAccountView.model_validate(
        {
            "subject": account.subject,
            "name": account.name,
            "roles": _service_roles(account.subject),
            "active": account.active,
            "version": account.version,
            "created_at": account.created_at,
        }
    )


def _view_signature(item: StoredSignature) -> SignatureView:
    record = item.record
    return SignatureView(
        signature_id=record.signature_id,
        signer_subject=record.signer_subject,
        meaning=record.meaning,
        action=record.action,
        target_type=record.record_type,
        target_id=record.record_id,
        target_version=record.record_version,
        justification=record.justification,
        signed_at=record.signed_at,
        authentication_assurance=record.authentication_assurance,
        signature_hash=record.signature_hash,
        consumed_at=item.consumed_at,
    )


def _expected_signature(
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    target_version: str,
    meaning: SignatureMeaning = SignatureMeaning.APPROVED,
    justification: str | None = None,
) -> SignatureRequest:
    return SignatureRequest(
        signer_subject=actor,
        meaning=meaning,
        action=action,
        record_type=target_type,
        record_id=target_id,
        record_version=target_version,
        justification=justification,
    )


def _consume_signature(
    authority: IdentityAuthority,
    signature_id: str,
    expected: SignatureRequest,
    *,
    mutation_not_started: bool = False,
) -> None:
    """Consume approval, with a proven rejection only before any action starts.

    Sequential approvals must leave this flag false after the first consumption.
    Storage and audit errors never become proven rejections.
    """
    if not _identity_call(lambda: authority.consume_signature(signature_id, expected)):
        _audit(
            CanonicalAuditEvent(
                event_type=AuditEventType.AUTHORIZATION,
                surface="phlo-api",
                actor_subject=expected.signer_subject,
                actor_type="user",
                authentication_source="phlo-authentication",
                action=expected.action,
                resource_type=expected.record_type,
                resource_id=expected.record_id,
                decision="deny",
                reason_code="signature_missing_stale_reused_or_mismatched",
                outcome="failure",
                attributes={
                    "signature_id": signature_id,
                    "expected_version": expected.record_version,
                },
            )
        )
        error_type = MutationRejected if mutation_not_started else HTTPException
        raise error_type(
            status_code=409, detail="Signature is missing, stale, reused, or mismatched."
        )


def _action_audit(
    *,
    actor: AuthPrincipal,
    action: str,
    target_type: str,
    target_id: str,
    signature_id: str,
    outcome: str = "success",
    target_version: str | None = None,
) -> None:
    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.MUTATION,
            surface="phlo-api",
            actor_subject=actor.subject,
            actor_type=actor.principal_type,
            actor_roles=roles_in_use(actor),
            authentication_source=actor.issuer or "phlo-authentication",
            action=action,
            resource_type=target_type,
            resource_id=target_id,
            decision="allow" if outcome == "success" else "skip",
            reason_code="signed_admin_action" if outcome == "success" else "signed_action_attempt",
            outcome=outcome,
            attributes={
                "signature_id": signature_id,
                **({"expected_version": target_version} if target_version is not None else {}),
            },
        )
    )


@router.get("/admin/settings", response_model=AdminSettings)
def v1_admin_settings_get() -> AdminSettings:
    """Read the settings that an administrator can change in Observatory."""
    try:
        record = get_settings_service().get(SettingsScope.GLOBAL, _SETTINGS_KEY)
    except StorageUnavailableError as exc:
        raise BackendUnavailableError("Durable settings storage is unavailable.") from exc
    return (
        AdminSettings(version=0, values={})
        if record is None
        else AdminSettings.model_validate(record.settings)
    )


@router.put("/admin/settings", response_model=AdminSettings)
def v1_admin_settings_put(payload: AdminSettingsUpdate, request: Request) -> AdminSettings:
    """Change the settings that an administrator can change in Observatory."""
    result: AdminSettings | None = None
    actor = _actor(request)
    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.MUTATION,
            surface="phlo-api",
            actor_subject=actor.subject,
            actor_type=actor.principal_type,
            actor_roles=roles_in_use(actor),
            authentication_source=actor.issuer or "phlo-authentication",
            action="settings.manage",
            resource_type="settings",
            resource_id=_SETTINGS_KEY,
            decision="skip",
            reason_code="settings_update_attempt",
            outcome="attempted",
            attributes={"expected_version": payload.expected_version},
        )
    )

    def update(current: dict[str, object] | None) -> dict[str, object]:
        nonlocal result
        version = current.get("version", 0) if current else 0
        if isinstance(version, bool) or not isinstance(version, int):
            raise StorageUnavailableError("Stored settings are malformed.")
        if version != payload.expected_version:
            raise HTTPException(status_code=409, detail="Settings have changed.")
        result = AdminSettings(version=version + 1, values=payload.values)
        return result.model_dump()

    try:
        get_settings_service().mutate(SettingsScope.GLOBAL, _SETTINGS_KEY, update)
    except StorageUnavailableError as exc:
        raise BackendUnavailableError("Durable settings storage is unavailable.") from exc
    assert result is not None
    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.MUTATION,
            surface="phlo-api",
            actor_subject=actor.subject,
            actor_type=actor.principal_type,
            actor_roles=roles_in_use(actor),
            authentication_source=actor.issuer or "phlo-authentication",
            action="settings.manage",
            resource_type="settings",
            resource_id=_SETTINGS_KEY,
            decision="allow",
            reason_code="settings_updated",
            outcome="success",
            attributes={"version": result.version},
        )
    )
    return result


def _decide(
    request: Request, actor: AuthPrincipal, action: str, resource: ResourceRef, env: str | None
) -> AuthorizationDecision | None:
    """Ask the rules about this caller, as the API itself does. None means they cannot answer.

    It is only a question, so it leaves no access decision in the audit log.
    """
    if is_regulated():
        enforcement = EnforcementContext.get_instance()
        principal = enforcement.canonicalize(actor)
        backend = enforcement.authorization_backend
    else:
        principal = resolve_request_principal(request, require_auth=True)
        backend = get_authorization_backend()
    if principal is None or backend is None:
        return None
    decision = backend.explain_decision(
        principal, action, resource, create_decision_context(request, env)
    )
    return None if decision.reason_code == "backend_unavailable" else decision


def _keeps_tokens() -> bool:
    """Whether this lakehouse has the database that keeps the tokens of programs."""
    try:
        _authority()
    except BackendUnavailableError:
        return False
    return True


def _role_groups(role: str) -> list[str]:
    """List the groups of the sign-in service that have a role."""
    if is_regulated():
        # Groups give nobody a role there.
        return []
    return sorted(group for group, given in DEFAULT_GROUP_ROLE_MAPPING.items() if given == role)


@router.get("/admin/roles", response_model=RoleCatalog)
def v1_admin_roles(request: Request) -> RoleCatalog:
    """List the roles, what each one allows, and who has it in roles.yaml."""
    backend = get_authorization_backend()
    rules = (
        backend.policy_rules() if isinstance(backend, DefaultAuthorizationPolicyBackend) else None
    )
    rbac = getattr(backend, "rbac", None)
    configured = rbac.roles if isinstance(rbac, CanonicalRBAC) else None
    defined = configured.roles if configured else {}
    assigned = configured.subjects if configured else SubjectAssignment()
    return RoleCatalog(
        policy_status="unavailable" if rules is None else "available",
        changes=changing_access(request, access_of(request, "")),
        programs=_keeps_tokens(),
        needs_reason=is_regulated(),
        sign_in_page=not runs_without_containers(),
        subjects=[
            RoleSubjectView(subject=subject, kind=kind, roles=roles)
            for kind, subjects in (("user", assigned.users), ("service", assigned.services))
            for subject, roles in sorted(subjects.items())
        ],
        items=[
            RoleView(
                name=role,
                description=defined[role].description if role in defined else None,
                built_in=role in BUILT_IN_ROLES,
                groups=_role_groups(role),
                includes=(
                    sorted(configured.get_effective_roles(role) - {role})
                    if configured and role in defined
                    else []
                ),
                policies=[
                    RolePolicyView(
                        policy_id=rule.policy_id,
                        effect=rule.effect,
                        action=rule.action,
                        resource_type=rule.resource_type,
                        resource_id_pattern=rule.resource_id_pattern,
                        principal_attribute_names=sorted(rule.principal_attributes),
                        resource_attribute_names=sorted(rule.resource_attributes),
                    )
                    for rule in rules or ()
                    if not rule.principal_roles or role in rule.principal_roles
                ],
            )
            for role in sorted({*BUILT_IN_ROLES, *defined})
        ],
    )


@router.get("/admin/permissions", response_model=PermissionView)
def v1_admin_permissions(
    request: Request,
    action: Annotated[str, Query(min_length=1, max_length=120)],
    resource_type: Annotated[str, Query(min_length=1, max_length=120)],
    resource_id: Annotated[str, Query(min_length=1, max_length=512)],
    environment: str | None = None,
) -> PermissionView:
    """List what you are allowed to do.

    This checks only the supplied resource identity, without resource attributes;
    it does not authorize a mutation or bypass that operation's own checks.
    """
    decision = _decide(
        request,
        _actor(request),
        action,
        ResourceRef(resource_type=resource_type, resource_id=resource_id),
        environment,
    )
    if decision is None:
        raise BackendUnavailableError("Permission evaluation is unavailable.")
    return PermissionView(allowed=decision.allowed, reason_code=decision.reason_code)


def _service_roles(subject: str) -> list[str]:
    backend = project_backend()
    rbac = backend.rbac if backend is not None else None
    return list(rbac.roles.subjects.services.get(subject) or ()) if rbac is not None else []


@router.get("/admin/service-accounts", response_model=ServiceAccountPage)
def v1_admin_service_accounts() -> ServiceAccountPage:
    """List the accounts that programs use."""
    accounts = _identity_call(lambda: _authority().service_accounts())
    return ServiceAccountPage(items=[_view_service_account(item) for item in accounts])


@router.post("/admin/service-accounts", response_model=ServiceAccountCreated, status_code=201)
async def v1_admin_service_account_create(
    payload: ServiceAccountCreate,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> ServiceAccountCreated:
    """Make an account for a program. Its token is shown once."""
    actor = _actor(request)
    authority = _authority()
    roles = ", ".join(_quoted(role) for role in payload.roles)

    def giving(subject: str) -> AccessWork:
        sql = f"GRANT ROLE {roles} TO SERVICE {_quoted(subject)}"
        return _planned(request, sql, payload.reason)

    # Before there is a token, so that a refusal leaves none behind.
    giving("phlo-service:new")
    try:
        account, token = await asyncio.to_thread(
            _identity_call,
            lambda: authority.create_service_account(
                name=payload.name,
                idempotency_key=idempotency_key,
                actor_subject=actor.subject,
            ),
        )
    except IdentityConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        await make_access_change(giving(account.subject))
    except Exception:
        # Nobody saw the token yet, and the same request has to work when it is sent again.
        await asyncio.to_thread(authority.discard_service_account, account.subject)
        raise
    return ServiceAccountCreated(account=_view_service_account(account), token=token)


@router.delete("/admin/service-accounts/{subject}", response_model=ServiceAccountView)
async def v1_admin_service_account_revoke(
    subject: str,
    request: Request,
    expected_version: Annotated[int, Header(ge=1)],
    reason: Annotated[str | None, Query(max_length=4000)] = None,
) -> ServiceAccountView:
    """Stop a program's account from working."""
    work = _planned(request, f"DROP SERVICE IF EXISTS {_quoted(subject)}", reason)
    authority = _authority()
    try:
        account = await asyncio.to_thread(
            _identity_call, lambda: authority.revoke_service_account(subject, expected_version)
        )
    except IdentityConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # The token has stopped working by now, whatever happens to its line in the file.
    await make_access_change(work)
    return _view_service_account(account)


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _planned(request: Request, sql: str, reason: str | None) -> AccessWork:
    """Statements about access that this caller may run, or the reason why not."""
    try:
        work = plan_access_sql(request, _actor(request), sql, access_of(request, ""), reason=reason)
    except StatementInvalid as exc:
        raise UnprocessableInputError(str(exc), code="statement_invalid") from exc
    if work is None or work.plan is None:
        raise UnprocessableInputError(
            "Send statements that change access, such as GRANT ROLE.", code="statement_invalid"
        )
    return work


def _first_engine() -> tuple[ReadOnlyQueryEngine, str]:
    """The project's query engine, on the first of its environments."""
    try:
        env, target = next(iter(get_environment_targets().items()))
        _, engine = resolve_read_only_query()
        return engine, engine.scope(env, target.nessie_ref)
    except (ReadOnlyQueryUnavailable, OSError, TypeError, ValueError) as exc:
        raise BackendUnavailableError("The query engine is not there to try this out.") from exc


class AccessChange(WireModel):
    sql: str = Field(min_length=1, max_length=64 * 1024)
    # Kept in the audit log, and in the commit where the project commits its changes.
    reason: str | None = Field(default=None, max_length=4000)
    check: bool = Field(default=False, description="Say what would change, and change nothing.")


@router.post("/admin/access", response_model=AccessView)
async def v1_admin_access_change(payload: AccessChange, request: Request) -> AccessView:
    """Change who may do what, with statements such as ``GRANT ROLE analyst TO USER anna``."""
    work = _planned(request, payload.sql, payload.reason)
    if work.hides:
        engine, scope = _first_engine()
        try:
            await try_hiding(work, engine, scope)
        except StatementInvalid as exc:
            raise UnprocessableInputError(str(exc), code="statement_invalid") from exc
    if not payload.check:
        await make_access_change(work)
    assert work.view is not None
    return work.view


@router.post("/signatures", response_model=SignatureView, status_code=201)
def v1_signature_create(
    payload: SignatureCreate,
    request: Request,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> SignatureView:
    """Sign something electronically."""
    result = authenticate_request(request)
    if not result.authenticated or result.principal is None or result.session is None:
        raise HTTPException(status_code=401, detail="Authenticated session is required.")
    if not isinstance(result.session, AuthenticatedSession):
        raise HTTPException(status_code=401, detail="Verified authentication session is required.")
    session = result.session
    authority = _authority()
    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.SIGNATURE,
            surface="phlo-api",
            actor_subject=result.principal.subject,
            actor_type=result.principal.principal_type,
            actor_roles=roles_in_use(result.principal),
            authentication_source=session.provider_name,
            action="signature.create",
            resource_type=payload.target_type,
            resource_id=payload.target_id,
            decision="skip",
            reason_code="signature_create_attempt",
            outcome="attempted",
            attributes={"action": payload.action, "target_version": payload.target_version},
        )
    )
    signature_request = SignatureRequest(
        signer_subject=result.principal.subject,
        meaning=SignatureMeaning(payload.meaning),
        action=payload.action,
        record_type=payload.target_type,
        record_id=payload.target_id,
        record_version=payload.target_version,
        justification=payload.justification,
    )
    service = SignatureService(
        config=SignatureServiceConfig(step_up_challenge=project_challenge()),
        signature_repository=authority,
    )
    try:
        record = _identity_call(
            lambda: service.sign(signature_request, session, idempotency_key=idempotency_key)
        )
    except IdentityConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=what_signing_needs()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.SIGNATURE,
            surface="phlo-api",
            actor_subject=record.signer_subject,
            actor_type=result.principal.principal_type,
            actor_roles=roles_in_use(result.principal),
            authentication_source=session.provider_name,
            action="signature.create",
            resource_type=record.record_type,
            resource_id=record.record_id,
            decision="allow",
            reason_code="signature_recorded",
            outcome="success",
            attributes={
                "signature_id": record.signature_id,
                "meaning": record.meaning,
                "action": record.action,
                "target_version": record.record_version,
                "authentication_assurance": record.authentication_assurance,
                "signature_hash": record.signature_hash,
            },
        )
    )
    if email := checked_email(result.principal):
        _identity_call(lambda: authority.note_signer_email(record.signature_id, email))
    stored = next(
        item
        for item in _identity_call(lambda: authority.signatures(record.signer_subject))
        if item.record.signature_id == record.signature_id
    )
    return _view_signature(stored)


@router.get("/signatures", response_model=SignaturePage)
def v1_signatures(request: Request) -> SignaturePage:
    """List your electronic signatures."""
    actor = _actor(request)
    signatures = _identity_call(lambda: _authority().signatures(actor.subject))
    return SignaturePage(items=[_view_signature(item) for item in signatures])
