"""Tests for the bundled local sign-in: its tokens, issuer rules and CLI helpers."""

from __future__ import annotations

import base64
import functools
import json

import httpx
import pytest

from phlo.capabilities.authentication import _load_jwt_config
from phlo.infrastructure import sign_in
from phlo.security.oidc_identity import OIDCIdentityValidator


@functools.cache
def _jwks() -> dict:
    from cryptography.hazmat.primitives.asymmetric import rsa

    numbers = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    numbers = numbers.public_numbers()

    def b64(value: int) -> str:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    key = {"kty": "RSA", "kid": "k", "alg": "RS256", "use": "sig"}
    return {"keys": [{**key, "n": b64(numbers.n), "e": b64(numbers.e)}]}


def _validator(issuer: str, jwks_url: str, *, allow: bool = True) -> OIDCIdentityValidator:
    class _Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self):
            yield json.dumps(_jwks()).encode()

    return OIDCIdentityValidator(
        issuer=issuer,
        audience="phlo",
        jwks_url=jwks_url,
        allow_insecure_loopback_http=allow,
        stream=lambda *_a, **_kw: _Response(),
    )


def test_local_subject_matches_the_dex_encoding() -> None:
    """Verify the generated account's subject is Dex's protobuf user and connector IDs."""
    subject = sign_in.local_subject()
    assert subject == "Cgtsb2NhbC1hZG1pbhIFbG9jYWw"
    decoded = base64.urlsafe_b64decode(subject + "=" * (-len(subject) % 4))
    assert decoded == b"\n\x0blocal-admin\x12\x05local"


def test_local_issuer_is_allowed_only_on_loopback_with_the_opt_in() -> None:
    """Verify an http issuer works for the local provider only, never elsewhere."""
    _validator("http://localhost:5556/dex", "http://dex:5556/dex/keys")
    _validator("http://127.0.0.1:5556/dex", "http://127.0.0.1:5556/dex/keys")
    refused = [
        ("http://localhost:5556/dex", "http://dex:5556/dex/keys", False),
        ("http://idp.example/dex", "http://dex:5556/dex/keys", True),
        ("http://localhost:5556/dex", "http://idp.example/keys", True),
        ("https://idp.example", "http://dex:5556/dex/keys", True),
    ]
    for issuer, jwks_url, allow in refused:
        with pytest.raises(ValueError, match="incomplete or insecure"):
            _validator(issuer, jwks_url, allow=allow)


@pytest.mark.parametrize(
    ("name", "value"),
    [("PHLO_ENVIRONMENT", "production"), ("PHLO_REGULATED", "true")],
)
def test_insecure_http_is_refused_in_protected_deployments(monkeypatch, name, value) -> None:
    """Verify the local-only http issuer cannot be switched on in production."""
    monkeypatch.setenv("PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP", "true")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="local sign-in only"):
        _load_jwt_config()


def test_legacy_shared_secret_is_ignored_when_issuer_keys_are_configured(monkeypatch) -> None:
    """Verify an old generated JWT secret never verifies tokens beside issuer keys."""
    monkeypatch.setenv("PHLO_AUTH_JWT_SECRET", "legacy-secret")
    monkeypatch.setenv("PHLO_AUTH_JWT_JWKS_URL", "https://idp.example/keys")
    assert _load_jwt_config()["secret"] is None
    monkeypatch.delenv("PHLO_AUTH_JWT_JWKS_URL")
    assert _load_jwt_config()["secret"] == "legacy-secret"


def test_is_local_sign_in_needs_jwt_and_the_bundled_provider() -> None:
    """Verify only a jwt project with Dex enabled counts as local sign-in."""
    local = {"authentication": {"provider": "jwt"}, "services": {"dex": {"enabled": True}}}
    assert sign_in.is_local_sign_in(local)
    assert not sign_in.is_local_sign_in({**local, "services": {"dex": {"enabled": False}}})
    assert not sign_in.is_local_sign_in({**local, "authentication": {"provider": "static"}})
    assert not sign_in.is_local_sign_in({})


def test_local_access_token_uses_the_password_grant(monkeypatch) -> None:
    """Verify the CLI signs in with the generated account and never without a password."""
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(
            200, json={"access_token": "token"}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(sign_in.httpx, "post", post)
    env = {
        "DEX_PORT": "5557",
        "PHLO_SIGN_IN_PASSWORD": "pw",
        "OAUTH2_PROXY_CLIENT_SECRET": "cs",
    }
    assert sign_in.local_access_token(env) == "token"
    url, kwargs = calls[0]
    assert url == "http://localhost:5557/dex/token"
    assert kwargs["data"]["grant_type"] == "password"
    assert kwargs["data"]["username"] == "admin@phlo.localhost"
    assert kwargs["auth"] == ("phlo", "cs")
    assert kwargs["trust_env"] is False
    with pytest.raises(RuntimeError, match="credentials are missing"):
        sign_in.local_access_token({"OAUTH2_PROXY_CLIENT_SECRET": "cs"})


def test_gateway_auth_headers_only_for_a_local_signed_in_stack(tmp_path, monkeypatch) -> None:
    """Verify the CLI sends the local token only to this machine's gateway."""
    monkeypatch.setattr(sign_in, "_TOKENS", {})
    monkeypatch.setattr(sign_in, "local_access_token", lambda *_a, **_kw: "token")
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    compose = phlo_dir / "docker-compose.yml"
    compose.write_text("services:\n  postgres: {}\n")

    assert sign_in.gateway_auth_headers("http://localhost:10006", tmp_path) == {}
    compose.write_text("services:\n  oauth2-proxy: {}\n  dex: {}\n  gateway: {}\n")
    assert sign_in.gateway_auth_headers("https://dagster.example", tmp_path) == {}
    assert sign_in.gateway_auth_headers("http://127.0.0.1:10006", tmp_path) == {
        "Authorization": "Bearer token"
    }
