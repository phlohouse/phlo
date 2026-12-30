"""The tokens of programs and the signatures of people, kept in the database.

Who may do what is not kept here: ``access/roles.yaml`` says it.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.compliance.signatures.types import SignatureMeaning, SignatureRecord, SignatureRequest
from phlo.plugins.observatory_settings import (
    ObservatorySettingsStorageConfig,
    SettingsScope,
    SettingsStore,
    StorageCorruptionError,
    StorageUnavailableError,
    get_settings_service,
)
from phlo.security.mode import needs_second_factor

if TYPE_CHECKING:
    from collections.abc import Callable

_NAMESPACE = "phlo.identity.authority"
_SCHEMA_VERSION = 1


class IdentityConflictError(ValueError):
    """Raised when an identity mutation conflicts with its current version."""


@dataclass(frozen=True)
class IdentityServiceAccount:
    """Service-account metadata; its bearer secret is never returned by reads."""

    subject: str
    name: str
    active: bool
    version: int
    created_at: str


@dataclass(frozen=True)
class StoredSignature:
    """A persisted signature and its single-use consumption state."""

    record: SignatureRecord
    consumed_at: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def _timestamp() -> str:
    return _now().isoformat()


class IdentityAuthority:
    """Keep them in the shared, transactional SettingsStore.

    The authority occupies one settings record so its mutations use the store's
    atomic `mutate` operation. In PostgreSQL mode that operation serializes
    across replicas with a transaction-scoped advisory lock.
    """

    def __init__(self, store: SettingsStore | None = None) -> None:
        if store is None:
            if ObservatorySettingsStorageConfig().observatory_settings_backend != "postgres":
                raise StorageUnavailableError(
                    "Identity authority requires shared PostgreSQL storage"
                )
            store = get_settings_service()
        self._store = store

    def create_service_account(
        self,
        *,
        name: str,
        idempotency_key: str | None = None,
        actor_subject: str | None = None,
    ) -> tuple[IdentityServiceAccount, str]:
        """Create a phlo service identity and return its random bearer secret once.

        ``access/roles.yaml`` says what it may do, as for everyone.
        """
        if not name.strip():
            raise ValueError("Service-account name is required.")
        if idempotency_key is not None and (not idempotency_key.strip() or not actor_subject):
            raise ValueError("An actor is required when using an idempotency key.")
        subject = f"phlo-service:{secrets.token_urlsafe(12)}"
        token = secrets.token_urlsafe(40)
        normalized_name = name.strip()
        request_digest = hashlib.sha256(normalized_name.encode()).hexdigest()
        operation_id = (
            hashlib.sha256(f"{actor_subject}\0{idempotency_key}".encode()).hexdigest()
            if idempotency_key is not None
            else None
        )
        item = {
            "name": normalized_name,
            "active": True,
            "version": 1,
            "created_at": _timestamp(),
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        }

        def insert(state: dict[str, Any]) -> dict[str, Any]:
            if operation_id is not None:
                prior = state["operations"].get(operation_id)
                if prior is not None:
                    if prior["request_digest"] != request_digest:
                        raise IdentityConflictError(
                            "Idempotency key was already used for a different request."
                        )
                    raise IdentityConflictError(
                        "Service account already exists; its one-time token is not replayed."
                    )
            state["service_accounts"][subject] = item
            if operation_id is not None:
                state["operations"][operation_id] = {
                    "request_digest": request_digest,
                    "subject": subject,
                    "completed_at": _timestamp(),
                }
            return state

        self._mutate(insert)
        return _service_account(subject, item), token

    def service_accounts(self) -> list[IdentityServiceAccount]:
        state = self._read()
        return sorted(
            (
                _service_account(subject, item)
                for subject, item in state["service_accounts"].items()
            ),
            key=lambda item: item.subject,
        )

    def authenticate_service_token(self, token: str) -> tuple[str, str] | None:
        """Constant-time match a managed service secret to its active identity."""
        digest = hashlib.sha256(token.encode()).hexdigest()
        for subject, item in self._read()["service_accounts"].items():
            if item["active"] and secrets.compare_digest(item["token_hash"], digest):
                return subject, item["name"]
        return None

    def revoke_service_account(self, subject: str, expected_version: int) -> IdentityServiceAccount:
        """Revoke a service account and invalidate its credential atomically."""
        result: IdentityServiceAccount | None = None

        def revoke(state: dict[str, Any]) -> dict[str, Any]:
            nonlocal result
            item = state["service_accounts"].get(subject)
            if item is None or item["version"] != expected_version or not item["active"]:
                raise IdentityConflictError("Service account is missing or has changed.")
            updated = {
                **item,
                "active": False,
                "token_hash": "",
                "version": expected_version + 1,
            }
            state["service_accounts"][subject] = updated
            result = _service_account(subject, updated)
            return state

        self._mutate(revoke)
        assert result is not None
        return result

    def discard_service_account(self, subject: str) -> None:
        """Undo a creation that did not get far enough for anyone to see the token.

        Its idempotency key can be used again.
        """

        def discard(state: dict[str, Any]) -> dict[str, Any]:
            state["service_accounts"].pop(subject, None)
            # Signatures keep their keys here too, without a subject.
            state["operations"] = {
                key: item
                for key, item in state["operations"].items()
                if item.get("subject") != subject
            }
            return state

        self._mutate(discard)

    def save_signature(self, record: SignatureRecord) -> None:
        """Persist a valid signature bound to its actor, action, target, and version."""
        self.save_signature_idempotent(record, idempotency_key=None, request_digest=None)

    def save_signature_idempotent(
        self,
        record: SignatureRecord,
        *,
        idempotency_key: str | None,
        request_digest: str | None,
    ) -> SignatureRecord:
        """Atomically persist or replay a signature for the same actor, key, and intent."""
        if (
            not record.action
            or not record.record_type
            or not record.record_id
            or not record.record_version
            or not record.has_valid_hash()
        ):
            raise ValueError("Signature is incomplete or invalid.")
        if idempotency_key is not None and (not idempotency_key.strip() or not request_digest):
            raise ValueError("A request digest is required when using an idempotency key.")
        item = _signature_data(record)
        item["consumed_at"] = None
        operation_id = (
            hashlib.sha256(
                f"signature\0{record.signer_subject}\0{idempotency_key}".encode()
            ).hexdigest()
            if idempotency_key is not None
            else None
        )
        result = record

        def insert(state: dict[str, Any]) -> dict[str, Any]:
            nonlocal result
            if operation_id is not None:
                prior = state["operations"].get(operation_id)
                if prior is not None:
                    if prior["request_digest"] != request_digest:
                        raise IdentityConflictError(
                            "Idempotency key was already used for a different signature request."
                        )
                    stored = state["signatures"].get(prior["signature_id"])
                    if stored is None:
                        raise StorageCorruptionError("Identity authority state is unavailable")
                    result = _signature_record(stored)
                    return state
            if record.signature_id in state["signatures"]:
                raise IdentityConflictError("Signature already exists.")
            state["signatures"][record.signature_id] = item
            if operation_id is not None:
                state["operations"][operation_id] = {
                    "request_digest": request_digest,
                    "signature_id": record.signature_id,
                    "completed_at": _timestamp(),
                }
            return state

        self._mutate(insert)
        return result

    def note_signer_email(self, signature_id: str, email: str) -> None:
        """Keep the signer's checked email, by which ``access/roles.yaml`` may name them."""

        def note(state: dict[str, Any]) -> dict[str, Any]:
            state["signatures"][signature_id]["signer_email"] = email
            return state

        self._mutate(note)

    def consume_signature(
        self,
        signature_id: str,
        expected: SignatureRequest,
        *,
        review: tuple[str, SignatureRequest] | None = None,
        may_review: Callable[[str, str | None], bool] | None = None,
    ) -> bool:
        """Consume exact approval and optional independent review atomically.

        ``may_review`` says whether a person, by subject and checked email, may review.
        """
        consumed = False
        assurances = {"mfa"} if needs_second_factor() else {"mfa", "session"}

        def consume(state: dict[str, Any]) -> dict[str, Any]:
            nonlocal consumed
            intents = [(signature_id, expected)]
            if review is not None:
                review_id, reviewer = review
                signed = state["signatures"].get(review_id, {})
                if (
                    review_id == signature_id
                    or reviewer.signer_subject == expected.signer_subject
                    or reviewer.meaning != SignatureMeaning.REVIEWED
                    or expected.meaning != SignatureMeaning.APPROVED
                    or reviewer.action != expected.action
                    or reviewer.record_type != expected.record_type
                    or reviewer.record_id != expected.record_id
                    or reviewer.record_version != expected.record_version
                    or may_review is None
                    or not may_review(reviewer.signer_subject, signed.get("signer_email"))
                ):
                    return state
                intents.append(review)
            for identifier, intent in intents:
                item = state["signatures"].get(identifier)
                if item is None or item["consumed_at"] is not None:
                    return state
                record = _signature_record(item)
                if (
                    not record.has_valid_hash()
                    or record.authentication_assurance not in assurances
                    or record.signer_subject != intent.signer_subject
                    or record.meaning != intent.meaning
                    or record.action != intent.action
                    or record.record_type != intent.record_type
                    or record.record_id != intent.record_id
                    or record.record_version != intent.record_version
                    or (
                        intent.justification is not None
                        and record.justification != intent.justification
                    )
                ):
                    return state
            consumed = True
            for identifier, _ in intents:
                state["signatures"][identifier]["consumed_at"] = _timestamp()
            return state

        self._mutate(consume)
        return consumed

    def signatures(self, signer_subject: str) -> list[StoredSignature]:
        """Return signatures issued by one actor without exposing other actors' records."""
        items = self._read()["signatures"].items()
        return sorted(
            (
                StoredSignature(_signature_record(item), item["consumed_at"])
                for _, item in items
                if item["signer_subject"] == signer_subject
            ),
            key=lambda item: item.record.signed_at,
            reverse=True,
        )

    def every_signature(self) -> list[dict[str, Any]]:
        """Return what everyone signed, the oldest first, for an auditor."""
        found = self._read()["signatures"].values()
        return sorted(
            (
                {**_signature_data(_signature_record(item)), "consumed_at": item["consumed_at"]}
                for item in found
            ),
            key=lambda item: str(item["signed_at"]),
        )

    def _read(self) -> dict[str, Any]:
        record = self._store.get(SettingsScope.GLOBAL, _NAMESPACE)
        if record is None:
            return _empty_state()
        return _validate_state(record.settings)

    def _mutate(self, mutation: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        def apply(current: dict[str, Any] | None) -> dict[str, Any]:
            state = _empty_state() if current is None else _validate_state(current)
            return mutation(state)

        self._store.mutate(SettingsScope.GLOBAL, _NAMESPACE, apply)


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": _SCHEMA_VERSION,
        "service_accounts": {},
        "signatures": {},
        "operations": {},
    }


def _validate_state(state: dict[str, Any]) -> dict[str, Any]:
    if state.get("schema_version") != _SCHEMA_VERSION or any(
        not isinstance(state.get(key), dict) for key in ("service_accounts", "signatures")
    ):
        raise StorageCorruptionError("Identity authority state is unavailable")
    state.setdefault("operations", {})
    if not isinstance(state["operations"], dict):
        raise StorageCorruptionError("Identity authority state is unavailable")
    return state


def _service_account(subject: str, item: dict[str, Any]) -> IdentityServiceAccount:
    return IdentityServiceAccount(
        subject=subject,
        name=item["name"],
        active=item["active"],
        version=item["version"],
        created_at=item["created_at"],
    )


def _signature_data(record: SignatureRecord) -> dict[str, Any]:
    return {
        "signature_id": record.signature_id,
        "signer_subject": record.signer_subject,
        "meaning": record.meaning.value,
        "record_type": record.record_type,
        "record_id": record.record_id,
        "record_version": record.record_version,
        "action": record.action,
        "justification": record.justification,
        "signed_at": record.signed_at,
        "authentication_assurance": record.authentication_assurance,
        "signature_hash": record.signature_hash,
    }


def _signature_record(item: dict[str, Any]) -> SignatureRecord:
    return SignatureRecord(
        signature_id=item["signature_id"],
        signer_subject=item["signer_subject"],
        meaning=SignatureMeaning(item["meaning"]),
        record_type=item["record_type"],
        record_id=item["record_id"],
        record_version=item["record_version"],
        action=item["action"],
        justification=item["justification"],
        signed_at=item["signed_at"],
        authentication_assurance=item["authentication_assurance"],
        signature_hash=item["signature_hash"],
    )
