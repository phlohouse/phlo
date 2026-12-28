"""OIDC/JWKS hardening tests for the Dagster boundary.

Covers HTTPS-only JWKS fetches with explicit loopback opt-in, bounded numeric
configuration, one refresh then a global cooldown for unknown key ids, atomic
rejection of malformed or oversized JWKS documents, fail-closed cache-refresh
failures, and claim allowlisting on the resulting principal.
"""

from __future__ import annotations

import time

import httpx
import pytest
from _oidc_test_helpers import (
    AUDIENCE,
    ISSUER,
    JWKS_URL,
    JWKSResponse,
    jwk_for_private,
    key_and_jwks,
    token,
)
from phlo.identity.bridge import checked_email

from phlo_dagster.oidc_identity import OIDCIdentityValidator


def _configure(monkeypatch, *, allow_http: bool = True) -> None:
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_JWKS_URL", JWKS_URL)
    if allow_http:
        monkeypatch.setenv("PHLO_DAGSTER_OIDC_ALLOW_INSECURE_HTTP", "true")


def test_http_jwks_requires_explicit_loopback_test_opt_in(monkeypatch) -> None:
    _configure(monkeypatch, allow_http=False)

    with pytest.raises(ValueError, match="incomplete or insecure"):
        OIDCIdentityValidator()

    monkeypatch.setenv("PHLO_DAGSTER_OIDC_ALLOW_INSECURE_HTTP", "true")
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_JWKS_URL", "http://keycloak.example/certs")
    with pytest.raises(ValueError, match="incomplete or insecure"):
        OIDCIdentityValidator()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PHLO_DAGSTER_OIDC_LEEWAY_SECONDS", "-1"),
        ("PHLO_DAGSTER_OIDC_LEEWAY_SECONDS", "301"),
        ("PHLO_DAGSTER_OIDC_JWKS_CACHE_TTL_SECONDS", "0"),
        ("PHLO_DAGSTER_OIDC_JWKS_CACHE_TTL_SECONDS", "86401"),
        ("PHLO_DAGSTER_OIDC_LEEWAY_SECONDS", "not-an-int"),
    ],
)
def test_oidc_numeric_configuration_is_bounded(monkeypatch, name: str, value: str) -> None:
    _configure(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=name):
        OIDCIdentityValidator()


def test_unknown_kids_refresh_once_then_global_cooldown(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    _configure(monkeypatch)
    responses = [JWKSResponse(jwks), JWKSResponse(jwks)]
    fetches = 0

    def fetch(*_args, **_kwargs):
        nonlocal fetches
        fetches += 1
        return responses[min(fetches - 1, len(responses) - 1)]

    monkeypatch.setattr("phlo_dagster.oidc_identity.httpx.stream", fetch)
    validator = OIDCIdentityValidator()

    assert validator.validate(token(private_key, kid="random-a")) is None
    assert validator.validate(token(private_key, kid="random-b")) is None
    assert fetches == 2


def test_shared_verifier_accepts_access_token_without_optional_nbf(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )

    principal = OIDCIdentityValidator().validate(token(private_key, omit_claims={"nbf"}))

    assert principal is not None
    assert principal.subject == "viewer@example.com"


def test_shared_verifier_rejects_invalid_signature_and_required_claims(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    wrong_key, _ = key_and_jwks()
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )
    validator = OIDCIdentityValidator()
    invalid_tokens = (
        token(private_key, issuer="https://wrong-issuer.test"),
        token(private_key, audience="wrong-audience"),
        token(private_key, expires_in=-60),
        token(private_key, omit_claims={"sub"}),
        token(wrong_key),
    )

    assert all(validator.validate(value) is None for value in invalid_tokens)


def test_unknown_kid_refreshes_for_key_rotation(monkeypatch) -> None:
    private_a, jwks_a = key_and_jwks()
    private_b, _ = key_and_jwks()
    jwks_b = {"keys": [jwk_for_private(private_b, kid="key-2")]}
    _configure(monkeypatch)
    responses = [JWKSResponse(jwks_a), JWKSResponse(jwks_b)]
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: responses.pop(0),
    )
    validator = OIDCIdentityValidator()

    principal = validator.validate(token(private_b, kid="key-2"))

    assert principal is not None
    assert principal.subject == "viewer@example.com"


def test_jwks_preload_ignores_rsa_encryption_keys(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    encryption_key = dict(jwks["keys"][0])
    encryption_key.update({"kid": "encryption-key", "alg": "RSA-OAEP", "use": "enc"})
    jwks["keys"].append(encryption_key)
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )

    principal = OIDCIdentityValidator().validate(token(private_key))

    assert principal is not None
    assert principal.subject == "viewer@example.com"


def test_expired_cache_refresh_failure_fails_closed_and_backs_off(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    _configure(monkeypatch)
    fetches = 0

    def fetch(*_args, **_kwargs):
        nonlocal fetches
        fetches += 1
        if fetches == 1:
            return JWKSResponse(jwks)
        raise httpx.HTTPError("identity provider unavailable")

    monkeypatch.setenv("PHLO_DAGSTER_OIDC_JWKS_CACHE_TTL_SECONDS", "1")
    monkeypatch.setattr("phlo_dagster.oidc_identity.httpx.stream", fetch)
    validator = OIDCIdentityValidator()
    validator._keys_fetched_at = time.monotonic() - 2

    assert validator.validate(token(private_key)) is None
    assert validator.validate(token(private_key)) is None
    assert fetches == 2


@pytest.mark.parametrize(
    "mutate",
    [
        lambda key: key.update({"alg": None, "kty": "EC"}),
        lambda key: key.update({"alg": "HS256"}),
        lambda key: key.update({"use": "enc"}),
        lambda key: key.update({"key_ops": ["sign"]}),
        lambda key: key.update({"n": "bad"}),
    ],
)
def test_malformed_jwks_document_is_rejected_atomically(monkeypatch, mutate) -> None:
    _private_key, jwks = key_and_jwks()
    mutate(jwks["keys"][0])
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )

    with pytest.raises(RuntimeError, match="preload failed"):
        OIDCIdentityValidator()


def test_a_key_without_an_algorithm_is_read_by_its_type(monkeypatch) -> None:
    # Microsoft Entra leaves it out.
    private_key, jwks = key_and_jwks()
    del jwks["keys"][0]["alg"]
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream", lambda *_args, **_kwargs: JWKSResponse(jwks)
    )
    assert OIDCIdentityValidator().validate(token(private_key)) is not None


def test_duplicate_kids_and_oversized_documents_are_rejected(monkeypatch) -> None:
    _private_key, jwks = key_and_jwks()
    jwks["keys"].append(dict(jwks["keys"][0]))
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )
    with pytest.raises(RuntimeError, match="preload failed"):
        OIDCIdentityValidator()

    private_key, valid_jwks = key_and_jwks()
    del private_key
    oversized = JWKSResponse(valid_jwks)
    oversized.content = b"x" * (1_048_576 + 1)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: oversized,
    )
    with pytest.raises(RuntimeError, match="preload failed"):
        OIDCIdentityValidator()


def test_oidc_principal_drops_unallowlisted_claims(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )
    principal = OIDCIdentityValidator().validate(
        token(private_key, extra_claims={"secret": "must-not-survive", "roles": ["admin"]})
    )

    assert principal is not None
    assert "secret" not in principal.claims
    assert "roles" not in principal.claims


def test_oidc_principal_keeps_whether_the_address_was_checked(monkeypatch) -> None:
    private_key, jwks = key_and_jwks()
    _configure(monkeypatch)
    monkeypatch.setattr(
        "phlo_dagster.oidc_identity.httpx.stream",
        lambda *_args, **_kwargs: JWKSResponse(jwks),
    )
    validator = OIDCIdentityValidator()

    def address(**claims):
        principal = validator.validate(
            token(private_key, extra_claims={"email": "a@b.c", **claims})
        )
        assert principal is not None
        return checked_email(principal)

    assert address() == "a@b.c"
    assert address(email_verified=True) == "a@b.c"
    assert address(email_verified=False) is None


def test_invalid_timing_is_ignored_until_oidc_is_configured(monkeypatch) -> None:
    for key in ("ISSUER", "AUDIENCE", "JWKS_URL", "CA_FILE"):
        monkeypatch.delenv(f"PHLO_DAGSTER_OIDC_{key}", raising=False)
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_LEEWAY_SECONDS", "1.0")
    assert not OIDCIdentityValidator().configured
    monkeypatch.setenv("PHLO_DAGSTER_OIDC_ISSUER", "https://issuer.example")
    with pytest.raises(ValueError, match="PHLO_DAGSTER_OIDC_LEEWAY_SECONDS must be an integer"):
        OIDCIdentityValidator()
