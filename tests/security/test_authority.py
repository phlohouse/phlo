"""Behavioral tests for Phlo's durable identity authority contract."""

from __future__ import annotations

from dataclasses import replace

import pytest

from phlo.compliance.signatures.types import SignatureMeaning, SignatureRecord, SignatureRequest
from phlo.identity.authority import IdentityAuthority, IdentityConflictError
from phlo.plugins.observatory_settings import InMemorySettingsService, SettingsScope


def _authority() -> IdentityAuthority:
    return IdentityAuthority(InMemorySettingsService())


def test_service_account_secret_is_one_time_and_revocable() -> None:
    authority = _authority()
    account, token = authority.create_service_account(name="scheduler")

    assert authority.authenticate_service_token(token) == (account.subject, "scheduler")
    assert all("token" not in item.__dict__ for item in authority.service_accounts())

    revoked = authority.revoke_service_account(account.subject, expected_version=account.version)

    assert revoked.active is False
    assert authority.authenticate_service_token(token) is None


def test_service_account_creation_key_prevents_duplicate_secret_issuance() -> None:
    authority = _authority()
    account, token = authority.create_service_account(
        name="scheduler",
        idempotency_key="create-scheduler-1",
        actor_subject="admin-id",
    )

    with pytest.raises(IdentityConflictError, match="one-time token is not replayed"):
        authority.create_service_account(
            name="scheduler",
            idempotency_key="create-scheduler-1",
            actor_subject="admin-id",
        )

    assert len(authority.service_accounts()) == 1
    assert authority.authenticate_service_token(token) == (account.subject, "scheduler")


def test_a_creation_that_is_undone_gives_its_key_back() -> None:
    authority = _authority()
    kept, _ = authority.create_service_account(name="other")
    keyed = {"name": "scheduler", "idempotency_key": "one", "actor_subject": "admin-id"}
    account, token = authority.create_service_account(**keyed)
    asked = SignatureRequest(
        signer_subject="admin-id",
        meaning=SignatureMeaning.APPROVED,
        action="admin.role.change",
        record_type="member",
        record_id="alice-id",
        record_version="2",
    )
    signature = SignatureRecord.from_request(asked, authentication_assurance="mfa")
    signed = {"idempotency_key": "two", "request_digest": "digest"}
    authority.save_signature_idempotent(signature, **signed)
    authority.discard_service_account(account.subject)

    assert [item.subject for item in authority.service_accounts()] == [kept.subject]
    assert authority.authenticate_service_token(token) is None
    assert authority.create_service_account(**keyed)[0].name == "scheduler"
    assert authority.save_signature_idempotent(signature, **signed) == signature


def test_signatures_are_actor_action_target_version_bound_and_single_use() -> None:
    authority = _authority()
    expected = SignatureRequest(
        signer_subject="admin-id",
        meaning=SignatureMeaning.APPROVED,
        action="admin.role.change",
        record_type="member",
        record_id="alice-id",
        record_version="2",
    )
    record = SignatureRecord.from_request(expected, authentication_assurance="mfa")
    authority.save_signature(record)

    assert (
        authority.consume_signature(record.signature_id, replace(expected, action="admin.invite"))
        is False
    )
    assert (
        authority.consume_signature(record.signature_id, replace(expected, record_id="bob-id"))
        is False
    )
    assert (
        authority.consume_signature(record.signature_id, replace(expected, record_version="3"))
        is False
    )
    assert (
        authority.consume_signature(record.signature_id, replace(expected, signer_subject="other"))
        is False
    )
    assert authority.consume_signature(record.signature_id, expected) is True
    assert authority.consume_signature(record.signature_id, expected) is False
    assert authority.signatures("admin-id")[0].consumed_at is not None


@pytest.mark.parametrize("asks", [True, False])
def test_a_signature_without_a_second_factor_counts_unless_the_project_asks_for_one(
    monkeypatch: pytest.MonkeyPatch, asks: bool
) -> None:
    monkeypatch.setattr("phlo.identity.authority.needs_second_factor", lambda: asks)
    authority = _authority()
    expected = SignatureRequest(
        signer_subject="admin-id",
        meaning=SignatureMeaning.APPROVED,
        action="admin.role.change",
        record_type="member",
        record_id="alice-id",
        record_version="2",
    )
    record = SignatureRecord.from_request(expected, authentication_assurance="session")
    authority.save_signature(record)

    assert authority.consume_signature(record.signature_id, expected) is not asks


def test_tampered_signature_record_fails_verification() -> None:
    store = InMemorySettingsService()
    authority = IdentityAuthority(store)
    expected = SignatureRequest(
        signer_subject="admin-id",
        meaning=SignatureMeaning.APPROVED,
        action="admin.role.change",
        record_type="member",
        record_id="alice-id",
        record_version="2",
    )
    record = SignatureRecord.from_request(expected, authentication_assurance="mfa")
    authority.save_signature(record)

    def tamper(current):
        state = current
        state["signatures"][record.signature_id]["action"] = "admin.invite"
        return state

    store.mutate(
        SettingsScope.GLOBAL,
        "phlo.identity.authority",
        tamper,
    )

    assert authority.consume_signature(record.signature_id, expected) is False
