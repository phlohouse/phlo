"""Behavioral rules for authentication, authorization, security, RBAC, and secrets."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.capabilities import authentication
from phlo.cli.commands import secrets as secrets_cmd
from phlo.config import project_secrets
from phlo.rbac import compilers as rbac_compilers
from phlo.rbac import starting_rules as rbac_starting_rules
from phlo.rbac import statements as rbac_statements
from phlo.security import (
    advisor,
    gating,
    mode,
    oidc_identity,
    personal_data,
    service_identity,
)


def test_proxy_auth_rejects_expired_and_future_timestamps_and_defaults_remote_addr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The limit is five minutes, so the clock may not go on while the edges are tried.
    moment = datetime(2026, 1, 1, tzinfo=UTC)

    class StoppedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(authentication, "datetime", StoppedClock)
    secret = "proxy-shared-secret"
    provider = authentication.ProxyAuthenticationProvider(
        shared_secret=secret,
        trusted_proxies=["127.0.0.1"],
    )

    def make_req(ts: float, remote_addr: str | None = "127.0.0.1") -> authentication.RequestContext:
        ts_str = str(int(ts))
        addr = remote_addr or ""
        payload = f"{ts_str}:{addr}::alice::"
        sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        return authentication.RequestContext(
            headers={
                provider._header_subject: "alice",
                provider._timestamp_header: ts_str,
                provider._signature_header: sig,
            },
            remote_addr=remote_addr,
        )

    now = moment.timestamp()
    ok = provider.authenticate(make_req(now))
    assert ok.authenticated is True
    assert ok.principal is not None
    assert ok.principal.subject == "alice"
    assert provider.authenticate(make_req(now - 300)).authenticated is True
    assert provider.authenticate(make_req(now + 300)).authenticated is True
    assert provider.authenticate(make_req(now - 301)).authenticated is False
    assert provider.authenticate(make_req(now + 301)).authenticated is False

    # remote_addr=None falls back to "unknown" when proxy check is bypassed.
    open_provider = authentication.ProxyAuthenticationProvider(shared_secret=secret)
    open_provider._is_from_trusted_proxy = lambda _req: True  # type: ignore[method-assign]  # reason: test remote_addr fallback independently of proxy IP check
    result = open_provider.authenticate(make_req(now, remote_addr=None))
    assert result.authenticated is True
    assert result.session is not None
    assert result.session.attributes["remote_addr"] == "unknown"


def test_service_identity_rejects_malformed_credentials_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def write_secret(name: str, text: str) -> Path:
        p = tmp_path / name
        p.write_text(text)
        p.chmod(0o600)
        return p

    bad_list = write_secret("list.json", "[]")
    monkeypatch.setenv("PHLO_SERVICE_CREDENTIALS_FILE", str(bad_list))
    with pytest.raises(RuntimeError, match="must be a JSON object"):
        service_identity.load_service_identity_credentials()

    empty_keys = write_secret("empty_keys.json", json.dumps({"caller": {"audience": {"keys": {}}}}))
    monkeypatch.setenv("PHLO_SERVICE_CREDENTIALS_FILE", str(empty_keys))
    with pytest.raises(RuntimeError, match="missing keys"):
        service_identity.load_service_identity_credentials()

    empty_secret = write_secret(
        "empty_secret.json",
        json.dumps({"caller": {"audience": {"keys": {"k1": {"secret": ""}}}}}),
    )
    monkeypatch.setenv("PHLO_SERVICE_CREDENTIALS_FILE", str(empty_secret))
    with pytest.raises(RuntimeError, match="missing secret"):
        service_identity.load_service_identity_credentials()


def test_oidc_jwks_cache_hit_force_refresh_and_300_redirect_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # HTTP 300 redirect is refused (300 <= status_code < 400).
    class FakeResponse:
        status_code = 300

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    orig_refresh = oidc_identity.OIDCIdentityValidator._refresh_keys
    monkeypatch.setattr(
        oidc_identity.OIDCIdentityValidator, "_refresh_keys", lambda self, force=False: True
    )
    validator = oidc_identity.OIDCIdentityValidator(
        issuer="https://idp.example.com",
        audience="phlo",
        jwks_url="https://idp.example.com/jwks.json",
        stream=lambda *a, **kw: FakeResponse(),
    )
    monkeypatch.setattr(oidc_identity.OIDCIdentityValidator, "_refresh_keys", orig_refresh)
    with pytest.raises(ValueError, match="redirects are not allowed"):
        validator._fetch_signing_keys()

    # Cache hit skips fetch when not forced and within TTL; force=True refreshes.
    fetches: list[str] = []
    validator._keys = {"k1": {}}
    validator._keys_fetched_at = time.monotonic()
    monkeypatch.setattr(
        validator, "_fetch_signing_keys", lambda: fetches.append("fetched") or {"k2": {}}
    )
    assert validator._refresh_keys(force=False) is True
    assert fetches == []
    assert validator._refresh_keys(force=True) is True
    assert fetches == ["fetched"]


def test_personal_data_name_length_boundary_advisor_details_gating_and_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # _is_name exact boundary: 80 chars accepted, 81 chars rejected.
    assert personal_data._is_name("a" * 80) is True
    assert personal_data._is_name("a" * 81) is False

    # AdvisorCheck includes details only when non-empty.
    with_details = advisor.AdvisorCheck("c1", advisor.AdvisorState.WARN, "msg", details={"k": "v"})
    without_details = advisor.AdvisorCheck("c2", advisor.AdvisorState.OK, "msg")
    assert with_details.to_payload()["details"] == {"k": "v"}
    assert "details" not in without_details.to_payload()

    # Unsupported services raise UnsupportedSurfaceError.
    for svc in sorted(gating.UNSUPPORTED_SERVICES):
        with pytest.raises(gating.UnsupportedSurfaceError):
            gating.check_service_allowed(svc, regulated=True)

    # is_regulated() forces audit_enabled() to True.
    monkeypatch.setattr(mode, "is_regulated", lambda: True)
    assert mode.audit_enabled() is True


def test_rbac_compilers_backend_names_statements_unquote_and_starting_rules() -> None:
    assert rbac_compilers.MinioCompiler().backend_name == "minio"
    assert rbac_compilers.NessieCompiler().backend_name == "nessie"

    # Single-char quote string must NOT be stripped to empty string.
    assert rbac_statements._unquoted('"') == '"'
    assert rbac_statements._unquoted("'") == "'"
    assert rbac_statements._unquoted('"orders"') == "orders"

    # Starting rule policy_id omits kind when "*".
    star = rbac_starting_rules._rule("analyst", "trino", "table.read", "*", "orders", 0)
    typed = rbac_starting_rules._rule("analyst", "trino", "table.read", "table", "orders", 0)
    assert star["policy_id"] == "starting-analyst-trino-table-read-0"
    assert typed["policy_id"] == "starting-analyst-trino-table-read-table-0"


def test_project_secrets_missing_key_raises_and_cli_hides_secret_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    enc = phlo_dir / "secrets.sops.env"
    enc.write_text("SOPS=encrypted\n")

    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    monkeypatch.delenv("SOPS_AGE_KEY_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from types import SimpleNamespace

    monkeypatch.setattr(
        project_secrets, "_encrypted_document", lambda d: SimpleNamespace(recipients=())
    )
    with pytest.raises(project_secrets.SecretsUnavailableError):
        project_secrets._decrypt(enc, phlo_dir)

    # phlo secrets set prompts with hide_input=True and confirmation_prompt=True and stores the value.
    prompt_kwargs: list[dict[str, Any]] = []
    written_items: list[dict[str, str]] = []
    monkeypatch.setattr(secrets_cmd, "_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(
        secrets_cmd,
        "prompt_value",
        lambda *a, **kw: prompt_kwargs.append(kw) or "super-secret",
    )
    monkeypatch.setattr(
        secrets_cmd.store,
        "update_project_secrets",
        lambda d, items: written_items.append(dict(items)) or (d / "secrets.sops.env"),
    )
    res = CliRunner().invoke(secrets_cmd.secrets_group, ["set", "API_KEY"])
    assert res.exit_code == 0
    assert prompt_kwargs and prompt_kwargs[0].get("hide_input") is True
    assert prompt_kwargs[0].get("confirmation_prompt") is True
    assert written_items == [{"API_KEY": "super-secret"}]


def test_jwt_mutually_exclusive_secret_jwks_and_issuer_verification() -> None:
    import base64

    with pytest.raises(ValueError, match="mutually exclusive"):
        authentication.JWTAuthenticationProvider(
            secret="s", jwks_url="https://idp.example.com/jwks.json"
        )

    # JWT issuer mismatch is rejected when issuer is configured.
    secret = "jwt-test-secret-32-bytes-minimum!"
    provider = authentication.JWTAuthenticationProvider(secret=secret, issuer="https://good.idp")

    def make_jwt(claims: dict[str, Any]) -> str:
        def b64(obj: dict[str, Any]) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

        header = b64({"alg": "HS256", "typ": "JWT"})
        body = b64(claims)
        sig = (
            base64.urlsafe_b64encode(
                hmac.new(secret.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        return f"{header}.{body}.{sig}"

    now = int(datetime.now(UTC).timestamp())
    bad_iss = make_jwt({"sub": "alice", "iss": "https://evil.idp", "exp": now + 60})
    good_iss = make_jwt({"sub": "alice", "iss": "https://good.idp", "exp": now + 60})
    assert provider.validate_token(bad_iss) is None
    session = provider.validate_token(good_iss)
    assert session is not None
    assert session.principal.subject == "alice"


def test_oidc_principal_none_groups_and_oversized_jwks_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orig_refresh = oidc_identity.OIDCIdentityValidator._refresh_keys
    monkeypatch.setattr(
        oidc_identity.OIDCIdentityValidator, "_refresh_keys", lambda self, force=False: True
    )

    class HugeResponse:
        status_code = 200

        def __enter__(self) -> HugeResponse:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def iter_bytes(self):
            yield b"x" * (oidc_identity._MAX_JWKS_BYTES + 1)

    validator = oidc_identity.OIDCIdentityValidator(
        issuer="https://idp.example.com",
        audience="phlo",
        jwks_url="https://idp.example.com/jwks.json",
        stream=lambda *a, **kw: HugeResponse(),
    )
    monkeypatch.setattr(oidc_identity.OIDCIdentityValidator, "_refresh_keys", orig_refresh)

    principal = validator._principal_from_claims({"sub": "alice", "groups": None})
    assert principal is not None
    assert principal.groups == ()

    with pytest.raises(ValueError, match="size limit|too large|exceeds"):
        validator._fetch_signing_keys()


def test_service_identity_scoped_token_validation_guards() -> None:
    key = service_identity.WorkloadKey(
        kid="k1",
        secret="workload-signing-secret-32-bytes!",
        state=service_identity.WorkloadKeyState.ACTIVE,
        activated_at=0,
    )
    ring = service_identity.WorkloadKeyRing(
        caller="worker",
        audience="api",
        scp=("read",),
        keys={"k1": key},
    )
    creds = service_identity.ServiceIdentityCredentials({("worker", "api"): ring})
    now = 1_700_000_000

    class _TrackingNonces:
        def __init__(self) -> None:
            self.seen: set[str] = set()

        def consume(self, nonce: str, *, expires_at: datetime) -> bool:
            if nonce in self.seen:
                return False
            self.seen.add(nonce)
            return True

    nonces = _TrackingNonces()
    token = service_identity.create_scoped_service_token(
        caller="worker",
        audience="api",
        scp=("read",),
        credentials=creds,
        now=now,
    )

    # Positive control: valid token accepted once.
    assert (
        service_identity.validate_scoped_service_token(
            token,
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=nonces,
            now=now,
        )
        == "worker"
    )
    # Replayed nonce is rejected.
    assert (
        service_identity.validate_scoped_service_token(
            token,
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=nonces,
            now=now,
        )
        is None
    )

    # Fresh token rejected for wrong caller, wrong audience, wrong scope, expired, or future.
    fresh = service_identity.create_scoped_service_token(
        caller="worker",
        audience="api",
        scp=("read",),
        credentials=creds,
        now=now,
    )
    assert (
        service_identity.validate_scoped_service_token(
            fresh,
            expected_audience="api",
            allowed_caller="other-caller",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now,
        )
        is None
    )
    assert (
        service_identity.validate_scoped_service_token(
            fresh,
            expected_audience="other-api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now,
        )
        is None
    )
    assert (
        service_identity.validate_scoped_service_token(
            fresh,
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("write",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now,
        )
        is None
    )
    assert (
        service_identity.validate_scoped_service_token(
            fresh,
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now + service_identity.WORKLOAD_TOKEN_MAX_AGE_SECONDS + 100,
        )
        is None
    )
    assert (
        service_identity.validate_scoped_service_token(
            "bad-token",
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now,
        )
        is None
    )
    assert (
        service_identity.validate_scoped_service_token(
            "v99.a.b.c",
            expected_audience="api",
            allowed_caller="worker",
            expected_scp=("read",),
            credentials=creds,
            nonce_store=_TrackingNonces(),
            now=now,
        )
        is None
    )


def test_rbac_compiler_files_statements_personal_data_and_preflight_edge_cases() -> None:
    from phlo.rbac import compiler as rbac_compiler
    from phlo.rbac import files as rbac_files
    from phlo.security import production_preflight

    assert rbac_compiler._validate_sql_privilege("SELECT") == "SELECT"
    ctx = rbac_compiler.project_context("trino")
    assert ctx.backend_name == "trino"

    with pytest.raises(ValueError):
        rbac_files._document("roles.yaml", "- not-a-dict\n")

    # WITH GRANT OPTION is rejected on GRANT statements.
    with pytest.raises(rbac_statements.StatementInvalid):
        rbac_statements.read_statements(
            "GRANT SELECT ON TABLE marts.orders TO ROLE analyst WITH GRANT OPTION;"
        )

    # personal_data._leaves flattens nested lists/tuples/sets and skips None.
    assert list(personal_data._leaves([["a", "b"], ("c",), None])) == ["a", "b", "c"]

    # _compose_value returns literal string when not wrapped in ${...}.
    assert (
        production_preflight._compose_value("plain-value", {"plain-value": "other"})
        == "plain-value"
    )
    assert production_preflight._compose_value("${MY_VAR}", {"MY_VAR": "resolved"}) == "resolved"


def test_oidc_rejects_non_rsa_key_and_personal_data_phone_and_singular_rules() -> None:
    with pytest.raises(ValueError, match="not RSA"):
        oidc_identity.OIDCIdentityValidator._add_signing_key(
            {},
            {"kty": "EC", "alg": "RS256", "kid": "ec-1", "use": "sig"},
        )

    # ISO dates must not be misclassified as phone numbers; real phone numbers match.
    assert personal_data._is_phone("2026-12-28") is False
    assert personal_data._is_phone("+1 415 555 0199") is True

    # _one keeps 3-char words intact (< 4) and strips trailing 's' on 4-char words.
    assert personal_data._one("ids") == "ids"
    assert personal_data._one("keys") == "key"


def test_legacy_service_tokens_rejected_in_production_and_regulated_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHLO_SERVICE_SECRET", "legacy-dev-secret-32-bytes-long!")
    monkeypatch.setenv("PHLO_ENVIRONMENT", "dev")
    monkeypatch.delenv("PHLO_REGULATED", raising=False)
    monkeypatch.setattr(mode, "is_regulated", lambda: False)

    # Positive control: valid current token is accepted in development mode.
    token = service_identity.create_service_token("api-service")
    assert service_identity.validate_service_token(token) == "api-service"

    # Production environment rejects both creation and validation of the valid token.
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="development-only"):
        service_identity.create_service_token("api-service")
    assert service_identity.validate_service_token(token) is None

    # Regulated mode rejects both creation and validation even when PHLO_ENVIRONMENT=dev.
    monkeypatch.setenv("PHLO_ENVIRONMENT", "dev")
    monkeypatch.setattr(mode, "is_regulated", lambda: True)
    with pytest.raises(RuntimeError, match="development-only"):
        service_identity.create_service_token("api-service")
    assert service_identity.validate_service_token(token) is None


def test_rbac_minio_bucket_validation_config_errors_and_person_token_validation(
    tmp_path: Path,
) -> None:
    from phlo.rbac import compiler as rbac_compiler
    from phlo.rbac import config as rbac_config
    from phlo.rbac.models import PolicyEffect, PolicyRule

    ctx = rbac_compiler.project_context("minio")
    bad_policy = PolicyRule(
        policy_id="bad-bucket",
        effect=PolicyEffect.ALLOW,
        principal_roles=("analyst",),
        principal_attributes={},
        action="table.read",
        resource_type="object",
        resource_id_pattern="../evil/prefix",
        resource_attributes={},
    )
    with pytest.raises(ValueError, match="Unsafe bucket"):
        rbac_compilers.MinioCompiler()._objects(bad_policy, ctx)

    # RBACConfigLoader.load raises ValueError when policy references an undefined role.
    rbac_dir = tmp_path / "access"
    rbac_dir.mkdir(parents=True)
    (rbac_dir / "roles.yaml").write_text("version: 1\nroles:\n  analyst:\n    description: ok\n")
    (rbac_dir / "policies.yaml").write_text(
        "version: 1\npolicies:\n"
        "  - policy_id: p1\n    effect: allow\n    action: table.read\n"
        "    resource:\n      type: table\n      id_pattern: '*'\n"
        "    principal:\n      roles: [ghost_role]\n"
    )
    with pytest.raises(ValueError, match="Invalid RBAC configuration"):
        rbac_config.RBACConfigLoader(tmp_path).load()

    # Non-name/text person token in GRANT ROLE is rejected.
    with pytest.raises(rbac_statements.StatementInvalid, match="name of a person"):
        rbac_statements.read_statements("GRANT ROLE analyst TO USER ,;")


def test_not_personal_unlisted_readers_identity_state_and_query_auth_validation() -> None:
    from phlo.identity import authority
    from phlo.plugins.compose import query_auth
    from phlo.plugins.observatory_settings import StorageCorruptionError
    from phlo.security import access_policy, not_personal

    with pytest.raises(ValueError, match="must be a list of columns"):
        not_personal.parse_not_personal({"not_personal_data": "sales.customers.id"})

    policies = access_policy.AccessPolicies(
        allow_lists=[
            access_policy.TableAllowList(
                users=["bob"],
                tables=["sales.customers"],
            )
        ]
    )
    # Disabled query_auth block yields no unlisted readers.
    assert (
        access_policy.unlisted_query_readers(
            {"query_auth": {"enabled": False, "users": [{"user": "alice", "access": "read"}]}},
            policies,
        )
        == []
    )
    assert access_policy.unlisted_query_readers(
        {"query_auth": {"enabled": True, "users": [{"user": "alice", "access": "read"}]}},
        policies,
    ) == ["alice"]

    with pytest.raises(StorageCorruptionError, match="Identity authority state is unavailable"):
        authority._validate_state(
            {"schema_version": 1, "service_accounts": {}, "signatures": {}, "operations": []}
        )

    with pytest.raises(ValueError, match="must be a list of users"):
        query_auth.project_query_users({"query_auth": {"users": "alice"}})
