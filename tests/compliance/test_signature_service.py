"""Tests for the signature service.

Covers default and custom critical-action configuration, signature request
construction, record creation, and step-up authentication challenges.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from phlo.capabilities.interfaces import AuthenticatedSession, AuthPrincipal
from phlo.compliance.signatures import (
    SignatureMeaning,
    SignatureRecord,
    SignatureRequest,
    SignatureService,
    SignatureServiceConfig,
    StepUpResult,
)
from phlo.compliance.signatures.step_up import (
    RecentMfaClaimsChallenge,
    SessionConfirmChallenge,
    StepUpAuthChallenge,
    project_challenge,
)
from phlo.identity.authority import IdentityAuthority
from phlo.plugins.observatory_settings import InMemorySettingsService


class TestSignatureServiceConfig:
    """Tests for SignatureServiceConfig."""

    def test_default_critical_actions(self) -> None:
        """Default config has expected critical actions."""
        config = SignatureServiceConfig()
        assert "dataset.publish" in config.critical_actions
        assert "asset.approve" in config.critical_actions
        assert "admin.manage" in config.critical_actions

    def test_custom_critical_actions(self) -> None:
        """Custom critical actions can be specified."""
        custom_actions = frozenset(["custom.action"])
        config = SignatureServiceConfig(critical_actions=custom_actions)
        assert config.critical_actions == custom_actions


class TestSignatureRecord:
    """Tests for SignatureRecord."""

    def test_from_request_creates_record(self) -> None:
        """SignatureRecord can be created from a SignatureRequest."""
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
            action="dataset.publish",
        )

        record = SignatureRecord.from_request(request)

        assert record.signer_subject == "alice@example.com"
        assert record.meaning == SignatureMeaning.APPROVED
        assert record.record_type == "dataset"
        assert record.record_id == "dataset-123"
        assert record.record_version == "abc123"
        assert record.signature_id is not None
        assert record.signed_at is not None
        assert record.authentication_assurance == "session"
        assert record.signature_hash != ""

    def test_from_request_requires_explicit_hmac_key_in_regulated_mode(self, monkeypatch) -> None:
        """Regulated signatures must not fall back to the deterministic dev key."""
        monkeypatch.setenv("PHLO_REGULATED", "true")
        monkeypatch.delenv("PHLO_SIGNATURE_HMAC_KEY", raising=False)
        monkeypatch.delenv("PHLO_AUDIT_HMAC_KEY", raising=False)
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
            action="dataset.publish",
        )

        with pytest.raises(RuntimeError, match="PHLO_SIGNATURE_HMAC_KEY or PHLO_AUDIT_HMAC_KEY"):
            SignatureRecord.from_request(request)

    def test_from_request_can_use_audit_hmac_key_in_regulated_mode(self, monkeypatch) -> None:
        """Regulated signatures may share configured audit HMAC material."""
        monkeypatch.setenv("PHLO_REGULATED", "true")
        monkeypatch.delenv("PHLO_SIGNATURE_HMAC_KEY", raising=False)
        monkeypatch.setenv("PHLO_AUDIT_HMAC_KEY", "test-audit-key")
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
        )

        record = SignatureRecord.from_request(request)

        assert record.signature_hash != ""

    def test_from_request_with_custom_assurance(self) -> None:
        """SignatureRecord can be created with custom authentication assurance."""
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
        )

        record = SignatureRecord.from_request(request, authentication_assurance="mfa")

        assert record.authentication_assurance == "mfa"

    def test_different_records_produce_different_hashes(self) -> None:
        """Different records produce different signature hashes."""
        request1 = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
        )
        request2 = SignatureRequest(
            signer_subject="bob@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
        )

        record1 = SignatureRecord.from_request(request1)
        record2 = SignatureRecord.from_request(request2)

        assert record1.signature_hash != record2.signature_hash


class MockStepUpChallenge(StepUpAuthChallenge):
    """Mock step-up challenge for testing."""

    def __init__(self, success: bool = True, assurance: str = "mfa") -> None:
        self._success = success
        self._assurance = assurance

    def challenge(self, session: AuthenticatedSession) -> StepUpResult:
        return StepUpResult(success=self._success, assurance_level=self._assurance)


class TestSignatureService:
    """Tests for SignatureService."""

    def _make_session(self, subject: str = "alice@example.com") -> AuthenticatedSession:
        """Create a test session."""
        return AuthenticatedSession(
            principal=AuthPrincipal(subject=subject, principal_type="user"),
            auth_method="oidc",
            provider_name="test",
        )

    def _repository(self) -> IdentityAuthority:
        return IdentityAuthority(InMemorySettingsService())

    def test_require_signature_for_critical_action(self) -> None:
        """Critical actions require signatures."""
        service = SignatureService()
        assert service.require_signature("dataset.publish", "dataset") is True
        assert service.require_signature("asset.approve", "asset") is True

    def test_require_signature_for_non_critical_action(self) -> None:
        """Non-critical actions do not require signatures."""
        service = SignatureService()
        assert service.require_signature("dataset.read", "dataset") is False
        assert service.require_signature("dataset.write", "dataset") is False

    def test_sign_creates_signature_record(self) -> None:
        """sign() creates a SignatureRecord with audit event."""
        service = SignatureService(
            config=SignatureServiceConfig(
                critical_actions=frozenset(["dataset.publish"]),
                step_up_challenge=MockStepUpChallenge(success=True),
            ),
            audit_emitter=None,
            signature_repository=self._repository(),
        )
        session = self._make_session()
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
            action="dataset.publish",
        )

        record = service.sign(request, session)

        assert record.signer_subject == "alice@example.com"
        assert record.meaning == SignatureMeaning.APPROVED
        assert record.signature_hash != ""

    def test_sign_fails_on_signer_mismatch(self) -> None:
        """sign() fails when signer does not match session principal."""
        service = SignatureService()
        session = self._make_session(subject="alice@example.com")
        request = SignatureRequest(
            signer_subject="bob@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
        )

        with pytest.raises(ValueError, match="Signer subject mismatch"):
            service.sign(request, session)

    def test_sign_fails_on_step_up_failure(self) -> None:
        """sign() fails when step-up authentication fails."""
        service = SignatureService(
            config=SignatureServiceConfig(
                critical_actions=frozenset(["dataset.publish"]),
                step_up_challenge=MockStepUpChallenge(success=False),
            ),
            signature_repository=self._repository(),
        )
        session = self._make_session()
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
            action="dataset.publish",
        )

        with pytest.raises(PermissionError, match="Step-up authentication failed"):
            service.sign(request, session)

    def test_sign_records_assurance_level(self) -> None:
        """sign() records the assurance level from step-up challenge."""
        service = SignatureService(
            config=SignatureServiceConfig(
                critical_actions=frozenset(["dataset.publish"]),
                step_up_challenge=MockStepUpChallenge(success=True, assurance="re-authenticated"),
            ),
            signature_repository=self._repository(),
        )
        session = self._make_session()
        request = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version="abc123",
            action="dataset.publish",
        )

        record = service.sign(request, session)

        assert record.authentication_assurance == "re-authenticated"

    @pytest.mark.parametrize("record_version", ["v1", "v2-modified"])
    def test_verify_signature_denies_without_a_verifiable_record(self, record_version: str) -> None:
        """No stored signature cannot verify either original or changed content."""
        service = SignatureService()

        expected = SignatureRequest(
            signer_subject="alice@example.com",
            meaning=SignatureMeaning.APPROVED,
            record_type="dataset",
            record_id="dataset-123",
            record_version=record_version,
            action="dataset.publish",
        )
        assert service.verify_signature("missing-signature", expected) is False


class TestSessionConfirmChallenge:
    """Tests for SessionConfirmChallenge."""

    def test_challenge_denies_when_no_step_up_verification_occurs(self) -> None:
        """A session alone does not satisfy a step-up authentication request."""
        session = AuthenticatedSession(
            principal=AuthPrincipal(subject="alice@example.com", principal_type="user"),
            auth_method="oidc",
            provider_name="test",
        )

        challenge = SessionConfirmChallenge()
        result = challenge.challenge(session)

        assert result.success is False
        assert result.assurance_level == "none"
        assert result.message is not None


class TestRecentMfaClaimsChallenge:
    """Tests for step-up claims supplied by a validated JWT provider."""

    def _session(self, *, provider: str = "jwt", principal_type: str = "user", claims=None):
        return AuthenticatedSession(
            principal=AuthPrincipal(
                subject="alice@example.com",
                principal_type=principal_type,
                claims=claims or {},
            ),
            auth_method="bearer_token",
            provider_name=provider,
            attributes={
                "jwt_issuer": "https://issuer.example",
                "jwt_audience": "phlo-api",
                "jwt_issuer_validated": "true",
                "jwt_audience_validated": "true",
            },
        )

    def test_accepts_recent_verified_mfa_claims(self) -> None:
        """Only recent MFA claims from the configured JWT provider qualify."""
        from datetime import UTC, datetime

        session = self._session(
            claims={"auth_time": datetime.now(UTC).timestamp() - 30, "amr": ["pwd", "mfa"]}
        )

        result = RecentMfaClaimsChallenge().challenge(session)

        assert result.success is True
        assert result.assurance_level == "mfa"

    @pytest.mark.parametrize(
        ("provider", "principal_type", "claims"),
        [
            ("static", "user", {"auth_time": 0, "amr": ["mfa"]}),
            ("jwt", "service", {"auth_time": 0, "amr": ["mfa"]}),
            ("jwt", "user", {"auth_time": 0, "amr": ["pwd"]}),
            ("jwt", "user", {"auth_time": True, "amr": ["mfa"]}),
            ("jwt", "user", {"auth_time": float("nan"), "amr": ["mfa"]}),
        ],
    )
    def test_rejects_untrusted_or_incomplete_claims(self, provider, principal_type, claims) -> None:
        """Non-JWT, non-human, stale, and malformed claims cannot step up."""
        result = RecentMfaClaimsChallenge().challenge(
            self._session(provider=provider, principal_type=principal_type, claims=claims)
        )

        assert result.success is False
        assert result.assurance_level == "none"

    def test_rejects_future_authentication_time(self) -> None:
        """A future auth_time is invalid rather than fresh."""
        from datetime import UTC, datetime

        session = self._session(
            claims={"auth_time": datetime.now(UTC).timestamp() + 5, "amr": ["mfa"]}
        )

        assert RecentMfaClaimsChallenge().challenge(session).success is False

    def test_requires_configured_issuer_and_audience_validation(self) -> None:
        from datetime import UTC, datetime

        session = self._session(claims={"auth_time": datetime.now(UTC).timestamp(), "amr": ["mfa"]})

        assert (
            RecentMfaClaimsChallenge().challenge(replace(session, attributes={})).success is False
        )

    def test_requires_positive_maximum_age(self) -> None:
        with pytest.raises(ValueError, match="must be positive"):
            RecentMfaClaimsChallenge(max_age_seconds=0)

    @pytest.mark.parametrize(
        ("asks", "provider", "principal_type", "claims", "assurance"),
        [
            (False, "static", "user", {}, "session"),
            (False, "static", "service", {}, "none"),
            (True, "static", "user", {}, "none"),
        ],
    )
    def test_a_project_chooses_whether_a_sign_in_is_enough(
        self, monkeypatch, asks, provider, principal_type, claims, assurance
    ) -> None:
        """Without the setting any signed-in person will do, and a program never does."""
        monkeypatch.setattr("phlo.compliance.signatures.step_up.needs_second_factor", lambda: asks)
        session = self._session(provider=provider, principal_type=principal_type, claims=claims)
        assert project_challenge().challenge(session).assurance_level == assurance

    def test_a_recent_second_factor_is_written_down_when_nobody_asked(self, monkeypatch) -> None:
        """The record says how sure the sign-in was, not how sure it had to be."""
        from datetime import UTC, datetime

        monkeypatch.setattr("phlo.compliance.signatures.step_up.needs_second_factor", lambda: False)
        claims = {"auth_time": datetime.now(UTC).timestamp() - 30, "amr": ["mfa"]}
        challenge = project_challenge().challenge(self._session(claims=claims))
        assert challenge.assurance_level == "mfa"

    @pytest.mark.parametrize(
        ("setting", "asks"),
        [
            ("", False),
            ("api: {second_factor: true}\n", True),
            ("regulated: true\n", True),
            ("regulated: true\napi: {second_factor: false}\n", True),
        ],
    )
    def test_regulated_mode_always_asks_for_it(
        self, tmp_path, monkeypatch, setting: str, asks: bool
    ) -> None:
        """Turning the setting off does not weaken a regulated project."""
        from phlo.config.project import clear_config_cache
        from phlo.security.mode import needs_second_factor

        monkeypatch.delenv("PHLO_REGULATED", raising=False)
        (tmp_path / "phlo.yaml").write_text(f"name: shop\n{setting}")
        monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
        monkeypatch.chdir(tmp_path)
        clear_config_cache()
        try:
            assert needs_second_factor() is asks
        finally:
            clear_config_cache()


class TestSignatureMeaning:
    """Tests for SignatureMeaning enum."""

    def test_all_meanings_exist(self) -> None:
        """All expected signature meanings exist."""
        assert SignatureMeaning.APPROVED == "approved"
        assert SignatureMeaning.RELEASED == "released"
        assert SignatureMeaning.REVIEWED == "reviewed"
        assert SignatureMeaning.ACKNOWLEDGED == "acknowledged"
        assert SignatureMeaning.AUTHORED == "authored"

    def test_meanings_are_strings(self) -> None:
        """Signature meanings are string values."""
        for meaning in SignatureMeaning:
            assert isinstance(meaning, str)
