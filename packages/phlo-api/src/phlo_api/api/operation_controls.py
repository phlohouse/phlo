"""Controls for scoped operation routes: auth scopes, audit, rate limits, idempotency.

Mutating operations claim an idempotency key in PostgreSQL (shared mode) or
SQLite (single-process development) before touching the provider. A pending
or unknown claim yields a stable 409 instead of a duplicate mutation.
Audit records append under a cross-process file
lock with rotation, and a committed-but-unaudited mutation raises
MutationSucceededAuditFailed rather than reporting failure.
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import os
import sqlite3
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from phlo.application.discovery import require_capability
from phlo.audit.events import AuditEventType, AuditPersistenceError, CanonicalAuditEvent
from phlo.config.process import get_process_settings as get_core_process_settings
from phlo.operations.journal import RATE_BUCKET_CAP, OperationExclusionConflict
from phlo.plugins.observatory_settings import (
    OperationalSettings,
    StorageUnavailableError,
    get_operational_settings,
)
from phlo.security.enforcement import EnforcementContext
from phlo.security.mode import audit_enabled, requires_http_authorization

from phlo_api.api.authentication import (
    API_TOKENS,
    CURRENT_PRINCIPAL,
    CURRENT_ROLE,
    get_request_principal,
)
from phlo_api.api.authorization import get_authorization_mode
from phlo_api.errors import BackendUnavailableError
from phlo_api.settings import get_deployment_settings
from phlo_api.settings import get_settings as get_api_settings

_TOKEN_CONFIG_ENV = "PHLO_API_TOKENS"
_DEFAULT_IDEMPOTENCY_RETENTION_HOURS = 24
# Busy timeout (ms) for SQLite write contention during atomic idempotency claims.
_IDEMPOTENCY_BUSY_TIMEOUT_MS = 5000
# Default Retry-After (seconds) surfaced for a live pending idempotency claim.
_IDEMPOTENCY_RETRY_AFTER_SECONDS = 2
_STATE_PENDING = "pending"
_STATE_COMPLETED = "completed"
_STATE_UNKNOWN = "unknown"
_STATE_FAILED = "failed"
_STATE_SAFE_TO_RETRY = "safe_to_retry"
_RATE_LIMITS: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
_RATE_LIMIT_LOCK = Lock()
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _shared_controls(db_url: str, namespace: str) -> Any:
    provider = require_capability(
        "operation_control_store",
        needed_for="Shared operation controls",
        install_hint="install a provider such as phlo-postgres",
    ).provider
    return provider.open(db_url, namespace)


def shared_operation_controls() -> Any | None:
    """Resolve package-owned settings without tying shared identity to local paths."""
    settings = get_api_settings()
    if not settings.phlo_api_operation_controls_db_url:
        return None
    namespace = settings.phlo_api_operation_controls_namespace.strip()
    if not namespace:
        raise BackendUnavailableError("Shared operation controls require a stable namespace.")
    return _shared_controls(settings.phlo_api_operation_controls_db_url, namespace)


def initialize_operation_controls() -> None:
    """Validate shared storage, or warn about unsupported multi-worker local mode."""
    store = shared_operation_controls()
    if store is not None:
        store.initialize()
    elif get_deployment_settings().workers > 1:
        logger.warning(
            "Local operation controls require one worker and one replica; "
            "configure shared PostgreSQL operation controls before enabling mutations."
        )


@contextmanager
def operation_exclusion(operation: str, target: str):
    """Add PostgreSQL exclusion to callers that retain their local development lock."""
    store = shared_operation_controls()
    try:
        if store is None:
            yield
        else:
            with store.exclusion(operation, target):
                yield
    except OperationExclusionConflict as exc:
        raise IdempotencyConflict({"error": "operation_in_progress"}, retry_after=2) from exc


@contextmanager
def reclamation_guard(identities: list[tuple[str, str]]):
    """Inspect outcomes and exclusions under the same lock used to insert claims.

    Callers keep this guard through local disposal. It does not resolve, expire
    or rewrite any operation; unavailable storage must never authorize deletion.
    """
    store = shared_operation_controls()
    try:
        if store is not None:
            with store.reclamation_guard(identities):
                yield
        else:
            conn = _idempotency_connection()
            try:
                conn.execute("PRAGMA busy_timeout = 0")
                conn.execute("BEGIN IMMEDIATE")
                for operation, target in identities:
                    active = conn.execute(
                        "SELECT 1 FROM operations WHERE project=? AND operation=? "
                        "AND (target=? OR exclusion_target=?) AND state IN ('pending','unknown') LIMIT 1",
                        (str(project_root()), operation, target, target),
                    ).fetchone()
                    if active:
                        raise OperationExclusionConflict(
                            "An unresolved mutation requires retained inputs"
                        )
                yield
            finally:
                conn.close()
    except OperationExclusionConflict as exc:
        raise IdempotencyConflict({"error": "reclamation_requires_resolved_mutations"}) from exc
    except sqlite3.Error as exc:
        raise StorageUnavailableError("Operation evidence is unavailable for reclamation") from exc


def validate_payload_retention(created_at: str) -> None:
    """Do not dispose source evidence before the configured retention minimum."""
    years = get_operational_settings().retention_years
    try:
        created = datetime.fromisoformat(created_at)
        if created.tzinfo is None:
            raise ValueError("A retention timestamp requires a timezone")
        if years is None:
            return
        try:
            deadline = created.replace(year=created.year + years)
        except ValueError:
            deadline = created.replace(year=created.year + years, day=28) + timedelta(days=1)
    except (ValueError, TypeError) as exc:
        raise StorageUnavailableError("Artifact retention evidence is unavailable") from exc
    if datetime.now(UTC) < deadline:
        unit = "year" if years == 1 else "years"
        raise IdempotencyConflict(
            {
                "error": "retention_minimum_not_elapsed",
                "message": f"Configured retention is {years} calendar {unit}. Payload reclamation is eligible no earlier than {deadline.isoformat()}.",
            }
        )


class MutationSucceededAuditFailed(HTTPException):
    """Stable outcome when a provider mutation committed but its audit did not."""

    def __init__(self, *, operation: str, target: str) -> None:
        super().__init__(
            status_code=500,
            detail={
                "error": "mutation_succeeded_audit_failed",
                "mutation": {"operation": operation, "target": target},
            },
        )


class MutationRejected(HTTPException):
    """A route proves rejection before any irreversible action starts.

    Do not wrap generic provider errors or post-consumption signature errors
    in this type. Those outcomes must retain unknown-outcome exclusion.
    """


class MutationDeferred(MutationRejected):
    """A proven pre-submission refusal permits retry, but never key rebinding.

    Retry safety does not guarantee eventual success: a retained terminal
    journal entry can permanently refuse the same operation id.
    """


class NothingChanged(Exception):
    """Carries a failure from ``before_change`` to the operation controls, which unpack it."""

    def __init__(self, error: Exception) -> None:
        super().__init__(str(error))
        self.error = error


@contextmanager
def before_change() -> Generator[None]:
    """Wrap the part of ``execute`` that only reads and checks.

    Whatever fails in here failed before anything was changed, so the target is
    free for the next attempt. Without this, one failed look (a stale version, a
    service that is down) keeps an unknown outcome, which refuses the target for good.
    The caller still gets the failure itself.
    """
    try:
        yield
    except (MutationRejected, NothingChanged):
        raise
    except Exception as exc:
        raise NothingChanged(exc) from exc


class IdempotencyConflict(HTTPException):
    """Stable 409 raised when an idempotency key is pending or has an unknown outcome."""

    def __init__(self, detail: dict[str, Any], retry_after: int | None = None) -> None:
        headers: dict[str, str] = {}
        if retry_after is not None:
            headers["Retry-After"] = str(retry_after)
        super().__init__(status_code=409, detail=detail, headers=headers or None)


def project_root() -> Path:
    """Resolve the Phlo project root from PHLO_PROJECT_PATH, defaulting to the cwd."""
    return Path(get_core_process_settings().get("PHLO_PROJECT_PATH", ".")).resolve()


def load_operational_settings() -> OperationalSettings:
    """Translate unavailable or corrupt governance storage to the API's 503 boundary."""
    try:
        return get_operational_settings()
    except StorageUnavailableError as exc:
        raise BackendUnavailableError(
            "Governance settings are unavailable; restore durable settings storage before retrying."
        ) from exc


def require_scope(request: Request, required_scope: str) -> dict[str, Any]:
    """Require a bearer token with the requested scope or admin."""
    # The development principal applies only when authorization stays fully
    # opt-in: no production or regulated HTTP authorization requirement
    # (ADR 0047 decision 2) and a resolved ``optional`` mode. Every other
    # combination resolves the request principal and enforces the scope.
    if not requires_http_authorization() and get_authorization_mode() == "optional":
        return {"subject": "development:anonymous", "scopes": ["admin"]}

    principal = get_request_principal(request)
    if principal is not None:
        # A token that names a scope of Phlo goes no further, whatever the person's groups
        # and roles allow.
        scopes = _principal_scopes(principal.claims, principal.attributes, ())
        if scopes.isdisjoint(_SCOPES) and principal.issuer != API_TOKENS:
            scopes = _principal_scopes(principal.claims, principal.attributes, principal.groups)
            if required_scope not in scopes and "admin" not in scopes:
                # Roles granted in the project's authorization (``phlo authz``)
                # count too: an identity provider need not issue groups.
                scopes |= _role_scopes(request)
        if required_scope in scopes or "admin" in scopes:
            return {"subject": principal.subject, "scopes": sorted(scopes)}
        raise HTTPException(
            status_code=403, detail={"error": "forbidden", "required_scope": required_scope}
        )

    raise HTTPException(
        status_code=401, detail={"error": "unauthorized", "reason": "missing_or_invalid_token"}
    )


def token_withholds(request: Request, scope: str) -> bool:
    """Whether the caller's token names what it is for, and ``scope`` is not in it.

    Such a token goes no further than its scopes, whatever the person may do.
    """
    principal = get_request_principal(request)
    if principal is None:
        return False
    named = _principal_scopes(principal.claims, principal.attributes, ())
    limited = not named.isdisjoint(_SCOPES) or principal.issuer == API_TOKENS
    return limited and named.isdisjoint({scope, "admin"})


def enforce_rate_limit(subject: str, operation: str) -> None:
    """Enforce a per-subject, per-operation sliding-window limit (60 s)."""
    limit = _operation_limit(operation)
    store = shared_operation_controls()
    if store is not None:
        allowed = store.rate_limit(_idempotency_hash(subject), operation, limit)
    else:
        allowed = _local_rate_limit(subject, operation, limit)
    if not allowed:
        raise HTTPException(
            status_code=429, detail={"error": "rate_limited", "limit_per_minute": limit}
        )


def _local_rate_limit(subject: str, operation: str, limit: int) -> bool:
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        # Expire idle keys before enforcing the LRU cap. Never evict a live
        # bucket: cycling subjects must not reset an existing principal's limit.
        while _RATE_LIMITS:
            oldest = next(iter(_RATE_LIMITS))
            if _RATE_LIMITS[oldest][-1] >= now - 60:
                break
            del _RATE_LIMITS[oldest]
        identity = (subject, operation)
        if identity not in _RATE_LIMITS:
            if len(_RATE_LIMITS) >= RATE_BUCKET_CAP or limit <= 0:
                return False
            _RATE_LIMITS[identity] = deque()
        bucket = _RATE_LIMITS[identity]
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        _RATE_LIMITS.move_to_end(identity)
        return True


def audit_operation(
    *,
    operation: str,
    target: str,
    dry_run: bool,
    auth: dict[str, Any],
    payload: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    seal: bool = True,
) -> None:
    """Write down what was done: in the project's journal, and in the audit log where that is on.

    The audit log gets the operation, its target and how it went, and never the payload,
    which can hold SQL or what somebody typed. So ``target`` names a thing, not its value.
    ``seal`` is off for what only read, and where the caller puts a fuller event in the
    audit log itself.
    """
    audit_dir = project_root() / ".phlo" / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_path = audit_dir / "operations.jsonl"
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "surface": "phlo-api",
        "operation": operation,
        "target": target,
        "dry_run": dry_run,
        "subject": auth["subject"],
        # The one role that they worked in, or null when all of theirs counted.
        "role": CURRENT_ROLE.get(),
        "scopes": auth["scopes"],
        "payload": payload or {},
        "result": result or {},
    }
    _append_audit_record(audit_path, record)
    if seal and not dry_run and audit_enabled():
        outcome = (result or {}).get("outcome")
        _seal_operation(
            operation, target, auth["subject"], outcome if isinstance(outcome, str) else ""
        )


def _seal_operation(operation: str, target: str, subject: str, outcome: str) -> None:
    principal = CURRENT_PRINCIPAL.get()
    # What the host does is named after what it changes, such as secrets.set.
    operation = operation.removeprefix("host_jobs.")
    kind, named, _ = operation.partition(".")
    event = CanonicalAuditEvent(
        event_type=AuditEventType.MUTATION,
        surface="phlo-api",
        actor_subject=subject,
        actor_type=principal.principal_type if principal else "unknown",
        actor_roles=principal.groups if principal else (),
        authentication_source=(principal.issuer if principal else None) or "phlo-authentication",
        action=operation,
        resource_type=kind if named else "project",
        resource_id=target,
        decision="allow",
        reason_code="operation_recorded",
        outcome=outcome,
    )
    try:
        EnforcementContext.get_instance().audit_emitter.emit(event, require_durable=True)
    except AuditPersistenceError as exc:
        raise BackendUnavailableError(
            "phlo could not write this in the audit log. Look whether it was done before you "
            "try again."
        ) from exc


@contextmanager
def _audit_write_lock(audit_dir: Path):
    """Acquire the project-owned cross-process lock for the audit writer."""
    lock_path = audit_dir / "operations.lock"
    if os.name == "nt":
        import msvcrt

        with lock_path.open("a+b") as handle:
            while True:
                try:
                    # Keep the lock file contentless: another process holding
                    # this byte-range lock prevents even reads of the same byte.
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EDEADLK}:
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


def _append_audit_record(path: Path, record: dict[str, Any]) -> None:
    """Rotate if needed and durably append exactly one JSONL record while locked."""
    with _audit_write_lock(path.parent):
        _rotate_audit_log(path)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def read_operation_audit(operation: str) -> list[dict[str, Any]]:
    """Read the bounded, retained API audit segments in append order."""
    audit_dir = project_root() / ".phlo" / "audit"
    if not audit_dir.exists():
        return []
    records: list[dict[str, Any]] = []
    with _audit_write_lock(audit_dir):
        max_files = get_api_settings().phlo_api_audit_max_files
        if not 1 <= max_files <= 20:
            raise ValueError("Audit retention exceeds the supported read bound.")
        path = audit_dir / "operations.jsonl"
        paths = [path.with_name(f"{path.name}.{index}") for index in range(max_files, 0, -1)]
        paths.append(path)
        size = sum(segment.stat().st_size for segment in paths if segment.exists())
        if size > 64 * 1024 * 1024:
            raise ValueError("Audit history exceeds the supported read bound.")
        for segment in paths:
            if not segment.exists():
                continue
            with segment.open(encoding="utf-8") as handle:
                for line in handle:
                    record = json.loads(line)
                    if not isinstance(record, dict):
                        raise ValueError("Audit history contains an invalid record.")
                    if record.get("operation") == operation:
                        records.append(record)
    return records


def _rotate_audit_log(path: Path) -> None:
    api_settings = get_api_settings()
    max_bytes = api_settings.phlo_api_audit_max_bytes
    max_files = api_settings.phlo_api_audit_max_files
    if max_bytes <= 0 or max_files <= 0 or not path.exists() or path.stat().st_size < max_bytes:
        return
    oldest = path.with_name(f"{path.name}.{max_files}")
    if oldest.exists():
        settings = get_operational_settings()
        if settings.retention_years is not None:
            # This journal has no legal-hold or authenticated archive protocol.
            # A retention minimum is not permission to delete older evidence.
            raise StorageUnavailableError(
                f"Audit retention requires at least {settings.retention_years} years of preservation. "
                "Rotation cannot discard evidence; configure a larger journal capacity or "
                "an operator-reviewed archive before retrying. Sealed audit records are not expired."
            )
        oldest.unlink()
    for index in range(max_files - 1, 0, -1):
        candidate = path.with_name(f"{path.name}.{index}")
        if candidate.exists():
            candidate.replace(path.with_name(f"{path.name}.{index + 1}"))
    path.replace(path.with_name(f"{path.name}.1"))
    if os.name != "nt":
        directory_descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)


def replay_or_execute(
    *,
    idempotency_key: str | None,
    operation: str,
    target: str,
    execute: Callable[[], dict[str, Any]],
    audit: Callable[[dict[str, Any]], None] | None = None,
    exclusion_target: str | None = None,
) -> dict[str, Any]:
    """Return a previous idempotent response or execute and persist the new response.

    The idempotency key is claimed atomically *before* the provider runs, so
    concurrent callers with the same identity never execute the provider more
    than once. A contender either replays a completed response or receives a
    stable ``409`` (in-progress / unknown-outcome) without invoking the provider.

    ``exclusion_target`` identifies the resource independently of actor/payload
    digests and opts into atomic key binding for routes with that contract.
    Without it, the legacy key/operation/target replay identity is preserved.
    Unkeyed calls still claim exclusion, but cannot replay a completed response.
    """
    key_hash = _idempotency_hash(idempotency_key or f"unkeyed:{uuid4()}")
    claim = _claim_idempotency_key(
        key_hash=key_hash, operation=operation, target=target, exclusion_target=exclusion_target
    )
    if claim.claimed:
        pass
    elif claim.state == _STATE_COMPLETED:
        return json.loads(claim.response_json)
    elif claim.state == _STATE_PENDING:
        raise IdempotencyConflict(
            {"error": "idempotency_in_progress"}, retry_after=_IDEMPOTENCY_RETRY_AFTER_SECONDS
        )
    elif claim.state == _STATE_UNKNOWN:
        raise IdempotencyConflict({"error": "idempotency_outcome_unknown"})
    elif claim.state == "target_mismatch":
        raise IdempotencyConflict({"error": "idempotency_key_conflict"})
    elif claim.state in {"operation_pending", "operation_unknown"}:
        raise IdempotencyConflict({"error": claim.state})
    else:
        raise IdempotencyConflict({"error": "idempotency_outcome_failed"})

    try:
        response = execute()
    except MutationRejected as exc:
        _fail_idempotency_claim(
            key_hash=key_hash,
            operation=operation,
            target=target,
            state=_STATE_SAFE_TO_RETRY if isinstance(exc, MutationDeferred) else _STATE_FAILED,
        )
        raise
    except NothingChanged as exc:
        _fail_idempotency_claim(
            key_hash=key_hash, operation=operation, target=target, state=_STATE_SAFE_TO_RETRY
        )
        raise exc.error from exc.error.__cause__
    except BaseException:
        _fail_idempotency_claim(key_hash=key_hash, operation=operation, target=target)
        raise
    if audit is not None:
        try:
            audit(response)
        except BaseException as exc:
            _fail_idempotency_claim(key_hash=key_hash, operation=operation, target=target)
            _emit_audit_failure_signal(operation=operation, target=target, exc=exc)
            raise MutationSucceededAuditFailed(operation=operation, target=target) from exc
    _complete_idempotency_claim(
        key_hash=key_hash, operation=operation, target=target, response=response
    )
    return response


async def replay_or_execute_async(
    *,
    idempotency_key: str | None,
    operation: str,
    target: str,
    execute: Callable[[], Awaitable[dict[str, Any]]],
    audit: Callable[[dict[str, Any]], None] | None = None,
    exclusion_target: str | None = None,
) -> dict[str, Any]:
    """Async variant of replay_or_execute.

    Claims, completion and durable audit writes run in worker threads for both
    backends; only the provider await runs on the event loop.
    """
    key_hash = _idempotency_hash(idempotency_key or f"unkeyed:{uuid4()}")
    claim = await asyncio.to_thread(
        _claim_idempotency_key,
        key_hash=key_hash,
        operation=operation,
        target=target,
        exclusion_target=exclusion_target,
    )
    if claim.claimed:
        pass
    elif claim.state == _STATE_COMPLETED:
        return json.loads(claim.response_json)
    elif claim.state == _STATE_PENDING:
        raise IdempotencyConflict(
            {"error": "idempotency_in_progress"}, retry_after=_IDEMPOTENCY_RETRY_AFTER_SECONDS
        )
    elif claim.state == _STATE_UNKNOWN:
        raise IdempotencyConflict({"error": "idempotency_outcome_unknown"})
    elif claim.state == "target_mismatch":
        raise IdempotencyConflict({"error": "idempotency_key_conflict"})
    elif claim.state in {"operation_pending", "operation_unknown"}:
        raise IdempotencyConflict({"error": claim.state})
    else:
        raise IdempotencyConflict({"error": "idempotency_outcome_failed"})

    try:
        response = await execute()
    except MutationRejected as exc:
        await asyncio.to_thread(
            _fail_idempotency_claim,
            key_hash=key_hash,
            operation=operation,
            target=target,
            state=_STATE_SAFE_TO_RETRY if isinstance(exc, MutationDeferred) else _STATE_FAILED,
        )
        raise
    except NothingChanged as exc:
        await asyncio.to_thread(
            _fail_idempotency_claim,
            key_hash=key_hash,
            operation=operation,
            target=target,
            state=_STATE_SAFE_TO_RETRY,
        )
        raise exc.error from exc.error.__cause__
    except BaseException:
        # Provider raised after the claim: record an unknown outcome so later
        # callers receive a stable 409 and never re-invoke the provider.
        await asyncio.to_thread(
            _fail_idempotency_claim, key_hash=key_hash, operation=operation, target=target
        )
        raise
    if audit is not None:
        try:
            await asyncio.to_thread(audit, response)
        except BaseException as exc:
            await asyncio.to_thread(
                _fail_idempotency_claim, key_hash=key_hash, operation=operation, target=target
            )
            _emit_audit_failure_signal(operation=operation, target=target, exc=exc)
            raise MutationSucceededAuditFailed(operation=operation, target=target) from exc
    await asyncio.to_thread(
        _complete_idempotency_claim,
        key_hash=key_hash,
        operation=operation,
        target=target,
        response=response,
    )
    return response


def _emit_audit_failure_signal(*, operation: str, target: str, exc: BaseException) -> None:
    """Emit an actionable signal without logging mutation payloads or credentials."""
    logger.critical(
        "mutation_succeeded_audit_failed operation=%s target=%s error_type=%s",
        operation,
        target,
        type(exc).__name__,
    )


@dataclass(slots=True)
class _IdempotencyClaim:
    """Result of an idempotency claim attempt for an existing identity."""

    claimed: bool
    state: str
    response_json: str


def resolve_idempotency_claim(
    *,
    idempotency_key: str,
    operation: str,
    target: str,
    resolution: str,
    resolved_by: str,
    evidence: dict[str, Any],
    response: dict[str, Any] | None = None,
) -> None:
    """Durably resolve an unresolved provider mutation from provider evidence.

    Resolution is provider-neutral: callers supply the provider evidence and
    choose whether it proves success, failure, or that another invocation is
    safe. Every resolution is retained in the controls store with its actor
    and evidence; only ``safe_to_retry`` permits another provider invocation.
    """
    if resolution not in {"succeeded", _STATE_FAILED, _STATE_SAFE_TO_RETRY}:
        raise ValueError("resolution must be succeeded, failed, or safe_to_retry")
    if resolution == "succeeded" and response is None:
        raise ValueError("a succeeded resolution requires a response")
    state = _STATE_COMPLETED if resolution == "succeeded" else resolution

    key_hash = _idempotency_hash(idempotency_key)
    store = shared_operation_controls()
    if store is not None:
        store.resolve_idempotency(
            key_hash, operation, target, resolution, resolved_by, evidence, response
        )
        return
    conn = _idempotency_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT state FROM operations
            WHERE project = ? AND key_hash = ? AND operation = ? AND target = ?
            """,
            (str(project_root()), key_hash, operation, target),
        ).fetchone()
        if row is None or str(row[0]) not in {_STATE_PENDING, _STATE_UNKNOWN}:
            resolved_state = _STATE_COMPLETED if resolution == "succeeded" else resolution
            existing_resolution = conn.execute(
                """
                SELECT resolution, resolved_by, evidence_json FROM idempotency_resolutions
                WHERE project = ? AND key_hash = ? AND operation = ? AND target = ?
                ORDER BY rowid DESC LIMIT 1
                """,
                (str(project_root()), key_hash, operation, target),
            ).fetchone()
            if (
                row is not None
                and existing_resolution is not None
                and str(row[0]) == resolved_state
                and str(existing_resolution[0]) == resolution
                and str(existing_resolution[1]) == resolved_by
                and str(existing_resolution[2]) == json.dumps(evidence, sort_keys=True)
            ):
                conn.commit()
                return
            conn.rollback()
            raise ValueError("only pending or unknown idempotency claims can be resolved")

        now = datetime.now(UTC)
        expires_at = (
            now + timedelta(hours=_DEFAULT_IDEMPOTENCY_RETENTION_HOURS)
            if state == _STATE_COMPLETED
            else datetime.max.replace(tzinfo=UTC)
        )
        conn.execute(
            """
            UPDATE operations
            SET state = ?, response_json = ?, expires_at = ?
            WHERE project = ? AND key_hash = ? AND operation = ? AND target = ?
            """,
            (
                state,
                json.dumps(response, sort_keys=True) if response is not None else "",
                expires_at.isoformat(),
                str(project_root()),
                key_hash,
                operation,
                target,
            ),
        )
        conn.execute(
            """
            INSERT INTO idempotency_resolutions(
                project, key_hash, operation, target, resolution, resolved_by, evidence_json, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(project_root()),
                key_hash,
                operation,
                target,
                resolution,
                resolved_by,
                json.dumps(evidence, sort_keys=True),
                now.isoformat(),
            ),
        )
        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _claim_idempotency_key(
    *,
    key_hash: str,
    operation: str,
    target: str,
    exclusion_target: str | None = None,
) -> _IdempotencyClaim:
    """Atomically claim an idempotency identity or report an existing claim's state.

    A ``pending`` row is inserted before provider execution. If the identity
    already exists, the existing row's state (and completed response) is
    returned so the caller can replay or surface a stable conflict.
    """
    store = shared_operation_controls()
    if store is not None:
        return _IdempotencyClaim(
            *store.claim_idempotency(key_hash, operation, target, exclusion_target)
        )
    conn = _idempotency_connection()
    try:
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=_DEFAULT_IDEMPOTENCY_RETENTION_HOURS)
        # BEGIN IMMEDIATE acquires the write lock up front so expiry cleanup and
        # concurrent claims serialize within the same transaction.
        conn.execute("BEGIN IMMEDIATE")
        _delete_expired(conn, commit=False)
        row = conn.execute(
            "SELECT target, state, response_json FROM operations "
            "WHERE project=? AND key_hash=? AND operation=? AND (? OR target=?)",
            (str(project_root()), key_hash, operation, exclusion_target is not None, target),
        ).fetchone()
        if row is not None:
            if row[0] != target:
                return _IdempotencyClaim(False, "target_mismatch", "")
            if row[1] != _STATE_SAFE_TO_RETRY:
                return _IdempotencyClaim(False, str(row[1]), str(row[2]))
        active = conn.execute(
            "SELECT state FROM operations WHERE project=? AND operation=? AND exclusion_target=? "
            "AND state IN ('pending','unknown') LIMIT 1",
            (str(project_root()), operation, exclusion_target or target),
        ).fetchone()
        if active is not None:
            return _IdempotencyClaim(False, "operation_" + str(active[0]), "")
        conn.execute(
            "INSERT INTO operations(project,key_hash,operation,target,state,response_json,created_at,expires_at,exclusion_target) "
            "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(project,key_hash,operation,target) "
            "DO UPDATE SET state=excluded.state,response_json='',created_at=excluded.created_at,expires_at=excluded.expires_at",
            (
                str(project_root()),
                key_hash,
                operation,
                target,
                _STATE_PENDING,
                "",
                now.isoformat(),
                expires_at.isoformat(),
                exclusion_target or target,
            ),
        )
        conn.commit()
        return _IdempotencyClaim(True, _STATE_PENDING, "")
    finally:
        conn.close()


def _complete_idempotency_claim(
    *, key_hash: str, operation: str, target: str, response: dict[str, Any]
) -> None:
    """Mark a claimed identity completed and persist its response for replay."""
    store = shared_operation_controls()
    if store is not None:
        store.finish_idempotency(key_hash, operation, target, _STATE_COMPLETED, response)
        return
    conn = _idempotency_connection()
    try:
        changed = conn.execute(
            """
            UPDATE operations
            SET state = ?, response_json = ?, expires_at = ?
            WHERE project = ? AND key_hash = ? AND operation = ? AND target = ? AND state = 'pending'
            """,
            (
                _STATE_COMPLETED,
                json.dumps(response, sort_keys=True),
                (
                    datetime.now(UTC) + timedelta(hours=_DEFAULT_IDEMPOTENCY_RETENTION_HOURS)
                ).isoformat(),
                str(project_root()),
                key_hash,
                operation,
                target,
            ),
        ).rowcount
        if changed != 1:
            raise StorageUnavailableError("Operation claim changed before completion")
        conn.commit()
    finally:
        conn.close()


def _fail_idempotency_claim(
    *, key_hash: str, operation: str, target: str, state: str = _STATE_UNKNOWN
) -> None:
    """Retain unknown outcomes, or release exclusion for proven rejections."""
    store = shared_operation_controls()
    if store is not None:
        store.finish_idempotency(key_hash, operation, target, state)
        return
    conn = _idempotency_connection()
    try:
        changed = conn.execute(
            """
            UPDATE operations
            SET state = ?
            WHERE project = ? AND key_hash = ? AND operation = ? AND target = ? AND state = 'pending'
            """,
            (
                state,
                str(project_root()),
                key_hash,
                operation,
                target,
            ),
        ).rowcount
        if changed != 1:
            raise StorageUnavailableError("Operation claim changed before completion")
        conn.commit()
    finally:
        conn.close()


def idempotency_key_target(idempotency_key: str, operation: str) -> str | None:
    """Return the target an idempotency key is already durably bound to, if any.

    Used to reject a reused key that conflicts with a different target (e.g. a
    different plan token) before any provider invocation, instead of silently
    claiming a second identity for the same key.
    """
    store = shared_operation_controls()
    if store is not None:
        return store.idempotency_target(_idempotency_hash(idempotency_key), operation)
    conn = _idempotency_connection()
    try:
        row = conn.execute(
            """
            SELECT target FROM operations
            WHERE project = ? AND key_hash = ? AND operation = ?
            LIMIT 1
            """,
            (str(project_root()), _idempotency_hash(idempotency_key), operation),
        ).fetchone()
        return str(row[0]) if row is not None else None
    finally:
        conn.close()


# A token that names one of these may do no more than it says, whoever it stands for.
_ORDINARY_SCOPES = frozenset({"lakehouse:read", "lakehouse:operate", "project:write"})
_SCOPES = _ORDINARY_SCOPES | {"admin"}


def _role_scopes(request: Request) -> set[str]:
    """Return what the caller's roles in this project count for, or nothing.

    A route also asks the project's rules. They say precisely what a role may do,
    so with rules in force a role is not held back by a scope that no sign-in
    service gives. Only the admin role counts as the ``admin`` scope.
    """
    from phlo_api.api.authorization import get_authorization_backend, resolve_request_principal

    try:
        principal = resolve_request_principal(request, require_auth=True)
        ruled = get_authorization_backend() is not None
    # reason: an unresolved role store grants nothing, whatever the failure.
    except Exception:  # noqa: BLE001
        logger.warning("scope_role_resolution_failed", exc_info=True)
        return set()
    roles = set(principal.roles) if principal is not None else set()
    return roles | _ORDINARY_SCOPES if roles and ruled else roles


def _principal_scopes(claims: dict[str, Any], attributes: dict[str, Any], groups: Any) -> set[str]:
    raw_scopes: list[Any] = []
    for source in (claims, attributes):
        raw_scopes.extend(_scope_values(source.get("scope")))
        raw_scopes.extend(_scope_values(source.get("scopes")))
    raw_scopes.extend(_scope_values(groups))
    return {str(scope) for scope in raw_scopes if str(scope).strip()}


def _scope_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item for item in value.replace(",", " ").split() if item]
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value]
    return [str(value)]


def _operation_limit(operation: str) -> int:
    settings = get_api_settings()
    if operation in {"materialize_asset", "backfill_asset"}:
        return settings.phlo_api_rate_limit_materialize
    if operation == "retry_failed_run":
        return settings.phlo_api_rate_limit_retry
    if operation == "cancel_run":
        return settings.phlo_api_rate_limit_cancel
    return settings.phlo_api_rate_limit_mutation


def _idempotency_connection() -> sqlite3.Connection:
    state_dir = project_root() / ".phlo" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(state_dir / "operations.sqlite")
    try:
        conn.execute(f"PRAGMA busy_timeout = {_IDEMPOTENCY_BUSY_TIMEOUT_MS}")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operations(
                project TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                operation TEXT NOT NULL,
                target TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'completed',
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY(project, key_hash, operation, target)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_resolutions(
                project TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                operation TEXT NOT NULL,
                target TEXT NOT NULL,
                resolution TEXT NOT NULL,
                resolved_by TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                resolved_at TEXT NOT NULL
            )
            """
        )
        _migrate_operations_schema(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _migrate_operations_schema(conn: sqlite3.Connection) -> None:
    """Add the ``state`` column, defaulting existing completed rows to ``completed``.

    The migration is backward-compatible: pre-existing rows (which only ever
    held successful, replayable responses) are treated as ``completed`` so they
    remain replayable after the schema change.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(operations)").fetchall()}
        if "state" not in columns:
            conn.execute(
                "ALTER TABLE operations ADD COLUMN state TEXT NOT NULL DEFAULT 'completed'"
            )
        if "exclusion_target" not in columns:
            conn.execute(
                "ALTER TABLE operations ADD COLUMN exclusion_target TEXT NOT NULL DEFAULT ''"
            )
            conn.execute("UPDATE operations SET exclusion_target=target")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _delete_expired(conn: sqlite3.Connection, *, commit: bool = True) -> None:
    """Expire completed rows only.

    Pending and unknown claims never expire: retries must keep receiving the
    stable conflict until a resolution records the provider outcome.
    """
    conn.execute(
        "DELETE FROM operations WHERE state = ? AND expires_at < ?",
        (_STATE_COMPLETED, datetime.now(UTC).isoformat()),
    )
    if commit:
        conn.commit()


def _idempotency_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()
