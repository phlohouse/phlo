"""Whole-operation behavioral tests for authentication, production preflight, project secrets, and secret rotation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import types
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo import secret_rotation
from phlo.capabilities import authentication
from phlo.capabilities.interfaces import RequestContext
from phlo.capabilities.registry import clear_capabilities
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.secrets import SecretBackendContext
from phlo.config import project_secrets
from phlo.security import production_preflight
from phlo.security.production_preflight import (
    ProductionReadinessCheckId,
    ProductionReadinessReasonCode,
    ProductionReadinessState,
    run_production_readiness,
)
from phlo.upgrade.engine import CommandResult

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

# ---------------------------------------------------------------------------
# Helpers & in-memory fakes
# ---------------------------------------------------------------------------


class _FakeRotationStack:
    """In-memory stack recording every restart, health check, and command in order."""

    def __init__(
        self,
        transcript: list[str],
        *,
        fail_recreate_on: int | None = None,
    ) -> None:
        self.transcript = transcript
        self.recreate_calls = 0
        self.fail_recreate_on = fail_recreate_on

    def recreate(self, services: Sequence[str]) -> None:
        self.recreate_calls += 1
        self.transcript.append(f"stack:recreate:{','.join(services)}")
        if self.fail_recreate_on == self.recreate_calls:
            raise secret_rotation.RotationError("compose recreate failed")

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        self.transcript.append(f"stack:wait_healthy:{','.join(services)}:{int(timeout)}")
        return []

    def exec_in(
        self, service: str, argv: Sequence[str], *, env: Mapping[str, str] | None = None
    ) -> CommandResult:
        self.transcript.append(f"stack:exec:{service}:{' '.join(argv)}")
        return CommandResult(0, "", "")


class _InMemorySecretBackend:
    """In-memory external secret manager for move_to_provider / move_to_project."""

    def __init__(
        self,
        initial: dict[str, str] | None = None,
        *,
        corrupt_readback: bool = False,
        revisions: dict[str, dict[str, str]] | None = None,
    ) -> None:
        self.store: dict[str, str] = dict(initial or {})
        self.corrupt_readback = corrupt_readback
        self.revisions: dict[str, dict[str, str]] = dict(revisions or {})
        self.events: list[str] = []

    def describe(self, context: SecretBackendContext) -> str:
        return f"vault://{context.settings.get('path', 'default')}"

    def read(self, context: SecretBackendContext) -> dict[str, str]:
        self.events.append("backend:read")
        if self.corrupt_readback:
            return {k: f"stale-{v}" for k, v in self.store.items()}
        return dict(self.store)

    def read_revision(self, context: SecretBackendContext, revision: str) -> dict[str, str]:
        self.events.append(f"backend:read_revision:{revision}")
        if revision not in self.revisions:
            raise KeyError(f"unknown revision {revision}")
        return dict(self.revisions[revision])

    def write(self, context: SecretBackendContext, values: Mapping[str, str]) -> None:
        self.events.append(f"backend:write:{','.join(sorted(values))}")
        self.store = dict(values)


def _make_jwt(secret: str, claims: dict[str, Any]) -> str:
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


def _write_minimal_project(
    root: Path,
    *,
    env_local_text: str = "PHLO_ENVIRONMENT=production\n",
    env_local_mode: int = 0o600,
    compose_text: str | None = None,
    phlo_yaml: str = "format_version: 2\nname: demo\n",
) -> Path:
    phlo_dir = root / ".phlo"
    phlo_dir.mkdir(parents=True, exist_ok=True)
    (root / "phlo.yaml").write_text(phlo_yaml, encoding="utf-8")
    env_local = phlo_dir / ".env.local"
    env_local.write_text(env_local_text, encoding="utf-8")
    env_local.chmod(env_local_mode)
    if compose_text is None:
        compose_text = (
            "services:\n"
            "  postgres:\n"
            "    image: postgres:16\n"
            "    ports:\n"
            '      - "127.0.0.1:5432:5432"\n'
            "    environment:\n"
            "      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-fallback_pass}\n"
        )
    (phlo_dir / "docker-compose.yml").write_text(compose_text, encoding="utf-8")
    return phlo_dir


# ---------------------------------------------------------------------------
# 1. Secret rotation whole-run pipelines
# ---------------------------------------------------------------------------


def test_secret_rotation_full_run_rollback_and_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    secrets_path = project_secrets.plaintext_secrets_path(phlo_dir)
    secrets_path.parent.mkdir(parents=True, exist_ok=True)
    secrets_path.write_text("DB_PASSWORD=old-pass\nAPI_KEY=old-key\n", encoding="utf-8")
    secrets_path.chmod(0o600)

    transcript: list[str] = []
    applying_snapshots: list[Any] = []
    fail_verify = {"flag": False}

    hook_mod = types.ModuleType("_phlo_test_rotation_hooks")

    def apply_db(ctx: Any) -> None:
        transcript.append(f"apply:{ctx.service}:{ctx.name}:{ctx.old}->{ctx.new}")
        journal_path = tmp_path / secret_rotation.JOURNAL
        if journal_path.is_file():
            applying_snapshots.append(
                json.loads(journal_path.read_text(encoding="utf-8")).get("applying")
            )

    def verify_db(ctx: Any) -> None:
        transcript.append(f"verify:{ctx.service}:{ctx.name}:{ctx.new}")
        if fail_verify["flag"]:
            raise RuntimeError("db rejected new password")

    hook_mod.apply_db = apply_db  # type: ignore[attr-defined]  # reason: dynamic test hook module
    hook_mod.verify_db = verify_db  # type: ignore[attr-defined]  # reason: dynamic test hook module
    monkeypatch.setitem(sys.modules, "_phlo_test_rotation_hooks", hook_mod)

    plan = secret_rotation.RotationPlan(
        secrets=(
            secret_rotation.SecretPlan(
                name="DB_PASSWORD",
                services=("postgres", "api"),
                action="apply",
                appliers=(("postgres", "_phlo_test_rotation_hooks:apply_db"),),
                verifiers=(("postgres", "_phlo_test_rotation_hooks:verify_db"),),
            ),
        ),
        running=("postgres", "api"),
    )

    # 1a. Refusal with blockers changes nothing.
    blocked_plan = secret_rotation.RotationPlan(
        secrets=plan.secrets,
        running=("postgres",),
        blockers=("postgres is not running",),
    )
    before_bytes = secrets_path.read_text(encoding="utf-8")
    with pytest.raises(secret_rotation.RotationError, match="postgres is not running"):
        secret_rotation.rotate(tmp_path, blocked_plan, stack=_FakeRotationStack(transcript))
    assert secrets_path.read_text(encoding="utf-8") == before_bytes
    assert not (tmp_path / secret_rotation.JOURNAL).exists()
    assert transcript == []

    # 1b. Empty rotating plan refused without touching files.
    empty_plan = secret_rotation.RotationPlan(secrets=(), running=("postgres",))
    with pytest.raises(secret_rotation.RotationError, match="Nothing to rotate"):
        secret_rotation.rotate(tmp_path, empty_plan, stack=_FakeRotationStack(transcript))
    assert secrets_path.read_text(encoding="utf-8") == before_bytes

    # 1c. Happy-path full rotation records every step and cleans up journal + previous values.
    stack = _FakeRotationStack(transcript)
    result = secret_rotation.rotate(
        tmp_path,
        plan,
        stack=stack,
        generate=lambda name: "new-pass" if name == "DB_PASSWORD" else "unused",
        report=lambda msg: transcript.append(f"report:{msg}"),
        health_timeout=30.0,
    )
    assert result.rotated == ["DB_PASSWORD"]
    assert result.restarted == ["postgres", "api"]
    assert result.steps == [
        "changed DB_PASSWORD in postgres",
        "checked DB_PASSWORD in postgres",
    ]
    assert applying_snapshots == [["DB_PASSWORD", "postgres", "_phlo_test_rotation_hooks:apply_db"]]
    assert transcript == [
        "report:Wrote new values for DB_PASSWORD to the project's secrets.",
        "report:Changing DB_PASSWORD in postgres...",
        "apply:postgres:DB_PASSWORD:old-pass->new-pass",
        "report:Restarting postgres, api...",
        "stack:recreate:postgres,api",
        "stack:wait_healthy:postgres,api:30",
        "report:Checking DB_PASSWORD works in postgres...",
        "verify:postgres:DB_PASSWORD:new-pass",
    ]
    stored = project_secrets.read_project_secrets(phlo_dir)
    assert stored == {"DB_PASSWORD": "new-pass", "API_KEY": "old-key"}
    assert not (tmp_path / secret_rotation.JOURNAL).exists()

    # 1d. Verifier failure triggers automatic rollback in reverse order and restores exact values.
    transcript.clear()
    fail_verify["flag"] = True
    rollback_stack = _FakeRotationStack(transcript)
    with pytest.raises(
        secret_rotation.RotationError,
        match="Rotation failed and was undone: postgres: _phlo_test_rotation_hooks:verify_db failed: db rejected new password",
    ):
        secret_rotation.rotate(
            tmp_path,
            plan,
            stack=rollback_stack,
            generate=lambda _name: "bad-pass",
            report=lambda msg: transcript.append(f"report:{msg}"),
            health_timeout=30.0,
        )
    assert "apply:postgres:DB_PASSWORD:bad-pass->new-pass" in transcript
    assert project_secrets.read_project_secrets(phlo_dir) == {
        "DB_PASSWORD": "new-pass",
        "API_KEY": "old-key",
    }
    assert not (tmp_path / secret_rotation.JOURNAL).exists()

    # 1e. Rollback where recreate fails still restores old values and reports that clearly.
    transcript.clear()
    failing_rollback_stack = _FakeRotationStack(transcript, fail_recreate_on=2)
    with pytest.raises(
        secret_rotation.RotationError,
        match="old values are back in place",
    ):
        secret_rotation.rotate(
            tmp_path,
            plan,
            stack=failing_rollback_stack,
            generate=lambda _name: "bad-pass-2",
            report=lambda msg: transcript.append(f"report:{msg}"),
            health_timeout=30.0,
        )
    assert project_secrets.read_project_secrets(phlo_dir) == {
        "DB_PASSWORD": "new-pass",
        "API_KEY": "old-key",
    }


# ---------------------------------------------------------------------------
# 2. Project secrets whole-run lifecycle & edge-value table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("EMPTY_VAL", ""),
        ("ONE_CHAR", "x"),
        ("TWO_QUOTES", '""'),
        ("SINGLE_QUOTES", "''"),
        ("SPACED", "hello world"),
        ("SPECIAL", "a=b:c/d+e"),
    ],
)
def test_project_secrets_plaintext_round_trip_edge_values(
    tmp_path: Path, key: str, value: str
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(parents=True)
    project_secrets.update_project_secrets(phlo_dir, {key: value})
    assert project_secrets.secrets_form(phlo_dir) == "plaintext"
    assert project_secrets.read_project_secrets(phlo_dir)[key] == value


def test_project_secrets_provider_move_lifecycle_and_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(parents=True)
    (tmp_path / "phlo.yaml").write_text("format_version: 2\nname: demo\n", encoding="utf-8")
    project_secrets.update_project_secrets(phlo_dir, {"DB_PASS": "s1", "API_KEY": "k1"})
    plaintext_path = project_secrets.plaintext_secrets_path(phlo_dir)

    # Refusal: "file" is not valid for move_to_provider and leaves files untouched.
    with pytest.raises(project_secrets.ProjectSecretsError, match="move_to_project"):
        project_secrets.move_to_provider(phlo_dir, "file", {})
    assert plaintext_path.is_file()

    # Refusal: backend already holds different secrets -> refuses and leaves local files untouched.
    occupied_backend = _InMemorySecretBackend({"DB_PASS": "other-project"})
    monkeypatch.setattr(
        project_secrets,
        "_provider",
        lambda _dir, name, settings: project_secrets.SecretsProvider(
            name,
            occupied_backend,
            SecretBackendContext(
                settings=dict(settings), project_root=tmp_path, project_name="demo"
            ),
        ),
    )
    with pytest.raises(project_secrets.ProjectSecretsError, match="already holds 1 secrets"):
        project_secrets.move_to_provider(phlo_dir, "vault", {"path": "prod"})
    assert plaintext_path.is_file()
    assert project_secrets.secrets_form(phlo_dir) == "plaintext"

    # Refusal: backend read-back mismatch -> refuses and leaves local files untouched.
    corrupt_backend = _InMemorySecretBackend(corrupt_readback=True)
    monkeypatch.setattr(
        project_secrets,
        "_provider",
        lambda _dir, name, settings: project_secrets.SecretsProvider(
            name,
            corrupt_backend,
            SecretBackendContext(
                settings=dict(settings), project_root=tmp_path, project_name="demo"
            ),
        ),
    )
    with pytest.raises(project_secrets.ProjectSecretsError, match="did not return the secrets"):
        project_secrets.move_to_provider(phlo_dir, "vault", {"path": "prod"})
    assert plaintext_path.is_file()
    assert project_secrets.secrets_form(phlo_dir) == "plaintext"

    # Full move plaintext -> provider -> update -> read -> move back to project file.
    good_backend = _InMemorySecretBackend()
    monkeypatch.setattr(
        project_secrets,
        "_provider",
        lambda _dir, name, settings: project_secrets.SecretsProvider(
            name,
            good_backend,
            SecretBackendContext(
                settings=dict(settings), project_root=tmp_path, project_name="demo"
            ),
        ),
    )
    provider = project_secrets.move_to_provider(phlo_dir, "vault", {"path": "prod"})
    assert provider.describe() == "vault: vault://prod"
    assert not plaintext_path.exists()
    assert project_secrets.secrets_form(phlo_dir) == "provider"
    assert project_secrets.read_project_secrets(phlo_dir) == {"DB_PASS": "s1", "API_KEY": "k1"}

    project_secrets.update_project_secrets(phlo_dir, {"API_KEY": "k2"})
    assert project_secrets.read_project_secrets(phlo_dir) == {"DB_PASS": "s1", "API_KEY": "k2"}

    restored_path = project_secrets.move_to_project(phlo_dir)
    assert restored_path == plaintext_path
    assert project_secrets.secrets_form(phlo_dir) == "plaintext"
    assert project_secrets.read_project_secrets(phlo_dir) == {"DB_PASS": "s1", "API_KEY": "k2"}
    assert good_backend.events == [
        "backend:read",
        "backend:write:API_KEY,DB_PASS",
        "backend:read",
        "backend:read",
        "backend:write:API_KEY,DB_PASS",
        "backend:read",
    ]

    # update_project_secrets returns the written path; decrypt refusal leaves plaintext untouched.
    written_path = project_secrets.update_project_secrets(phlo_dir, {"API_KEY": "k3"})
    assert written_path == plaintext_path
    assert project_secrets.read_project_secrets(phlo_dir)["API_KEY"] == "k3"
    with pytest.raises(project_secrets.ProjectSecretsError, match="not encrypted"):
        project_secrets.decrypt_project_secrets(phlo_dir)
    assert project_secrets.read_project_secrets(phlo_dir)["API_KEY"] == "k3"


def test_project_secrets_revision_check_and_restore_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(parents=True)
    (tmp_path / "phlo.yaml").write_text(
        "format_version: 2\nname: demo\nsecrets:\n  provider: vault\n  path: prod\n",
        encoding="utf-8",
    )
    backend = _InMemorySecretBackend(
        initial={"DB_PASS": "v2"},
        revisions={"rev-1": {"DB_PASS": "v1"}, "rev-2": {"DB_PASS": "v2"}},
    )
    monkeypatch.setattr(
        project_secrets,
        "_provider",
        lambda _dir, name, settings: project_secrets.SecretsProvider(
            name,
            backend,
            SecretBackendContext(
                settings=dict(settings), project_root=tmp_path, project_name="demo"
            ),
        ),
    )

    record_v1 = {"provider": "vault", "location": "vault: vault://prod", "revision": "rev-1"}
    record_v2 = {"provider": "vault", "location": "vault: vault://prod", "revision": "rev-2"}
    record_wrong_loc = {
        "provider": "vault",
        "location": "vault: vault://other",
        "revision": "rev-1",
    }

    assert project_secrets.check_secrets_revision(phlo_dir, record_v1) is None
    err = project_secrets.check_secrets_revision(phlo_dir, record_wrong_loc)
    assert err is not None and "vault://other" in err

    # Restoring the same revision is a no-op (False); restoring rev-1 updates backend (True).
    assert project_secrets.restore_secrets_revision(phlo_dir, record_v2) is False
    assert project_secrets.restore_secrets_revision(phlo_dir, record_v1) is True
    assert backend.store == {"DB_PASS": "v1"}
    assert (
        project_secrets.restore_secrets_revision(
            phlo_dir, {"provider": "vault", "location": "vault: vault://prod", "revision": None}
        )
        is False
    )


# ---------------------------------------------------------------------------
# 3. Authentication providers edge tables & registration flows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "expected_subject"),
    [
        ("good-tok", "alice"),
        ("wrong-tok", None),
        ("", None),
        ("   ", None),
    ],
)
def test_static_and_service_token_providers_edge_table(
    token: str, expected_subject: str | None
) -> None:
    static = authentication.StaticAuthenticationProvider(
        static_users={"good-tok": {"subject": "alice", "roles": ["analyst"]}}
    )
    req = RequestContext(headers={"authorization": f"Bearer {token}"})
    principal = static.current_principal(req)
    assert (principal.subject if principal else None) == expected_subject

    svc = authentication.ServiceTokenAuthenticationProvider(
        service_tokens={"good-tok": {"subject": "svc-alice", "roles": ["service"]}}
    )
    svc_result = svc.authenticate(req)
    assert svc_result.authenticated is (expected_subject is not None)
    assert (svc_result.principal.subject if svc_result.principal else None) == (
        "svc-alice" if expected_subject else None
    )


def test_proxy_provider_rejects_missing_remote_addr_and_invalid_identity_payload(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "proxy-shared-secret"
    provider = authentication.ProxyAuthenticationProvider(
        shared_secret=secret,
        trusted_proxies=["127.0.0.1"],
    )
    now_str = str(int(datetime.now(UTC).timestamp()))
    # Missing remote_addr is refused when trusted proxies are configured.
    no_addr = RequestContext(
        headers={
            provider._header_subject: "alice",
            provider._timestamp_header: now_str,
            provider._signature_header: "deadbeef",
        },
        remote_addr=None,
    )
    assert provider.authenticate(no_addr).authenticated is False

    # Empty subject header from trusted proxy with valid HMAC reaches missing_credentials refusal.
    empty_subject_sig = hmac.new(
        secret.encode(),
        f"{now_str}:127.0.0.1::::".encode(),
        hashlib.sha256,
    ).hexdigest()
    empty_subject = RequestContext(
        headers={
            provider._header_subject: "",
            provider._timestamp_header: now_str,
            provider._signature_header: empty_subject_sig,
        },
        remote_addr="127.0.0.1",
    )
    with caplog.at_level("WARNING"):
        res = provider.authenticate(empty_subject)
    assert res.authenticated is False
    assert res.reason_code == "missing_credentials"
    assert "missing_credentials" in caplog.text


@pytest.mark.parametrize(
    ("claims_delta", "audience", "expected_valid"),
    [
        ({"sub": "alice", "aud": "phlo", "exp_offset": 60}, "phlo", True),
        ({"sub": "alice", "aud": ["other", "phlo"], "exp_offset": 60}, "phlo", True),
        ({"sub": "alice", "aud": "wrong", "exp_offset": 60}, "phlo", False),
        ({"sub": "alice", "aud": "phlo", "exp_offset": -120}, "phlo", False),
        ({"sub": "alice", "aud": "phlo", "exp_offset": 60, "nbf_offset": 120}, "phlo", False),
        ({"sub": "alice", "aud": "phlo", "exp_offset": 60, "nbf_offset": 0}, "phlo", True),
    ],
)
def test_jwt_provider_audience_and_time_boundary_table(
    claims_delta: dict[str, Any], audience: str, expected_valid: bool
) -> None:
    secret = "jwt-test-secret-32-bytes-minimum!"
    provider = authentication.JWTAuthenticationProvider(
        secret=secret,
        audience=audience,
    )
    now = int(datetime.now(UTC).timestamp())
    claims: dict[str, Any] = {
        "sub": claims_delta["sub"],
        "aud": claims_delta["aud"],
        "exp": now + claims_delta["exp_offset"],
    }
    if "nbf_offset" in claims_delta:
        claims["nbf"] = now + claims_delta["nbf_offset"]
    token = _make_jwt(secret, claims)
    session = provider.validate_token(token)
    assert (session is not None) is expected_valid


def test_register_default_capability_providers_full_metadata_and_jwt_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_capabilities("authentication_provider")
    try:
        monkeypatch.setenv("PHLO_AUTH_STATIC_ENABLED", "true")
        monkeypatch.setenv("PHLO_AUTH_DEV_MODE", "true")
        monkeypatch.setenv("PHLO_AUTH_PROXY_ENABLED", "true")
        monkeypatch.setenv("PHLO_AUTH_PROXY_SHARED_SECRET", "proxy-secret-for-test")
        monkeypatch.setenv("PHLO_AUTH_SERVICE_ENABLED", "true")
        monkeypatch.setenv(
            "PHLO_AUTH_SERVICE_TOKENS",
            json.dumps({"svc-tok": {"subject": "worker", "roles": ["service"]}}),
        )
        monkeypatch.setenv("PHLO_AUTH_JWT_ENABLED", "true")
        monkeypatch.setenv("PHLO_AUTH_JWT_SECRET", "s-secret-32-bytes-minimum-length!")
        monkeypatch.setenv("PHLO_AUTH_JWT_JWKS_URL", "https://idp.example.com/jwks.json")
        monkeypatch.setenv("PHLO_AUTH_JWT_ISSUER", "https://idp.example.com")
        monkeypatch.setenv("PHLO_AUTH_JWT_AUDIENCE", "phlo")
        monkeypatch.setattr(authentication, "get_authentication_config", dict)
        monkeypatch.setattr(
            authentication.OIDCIdentityValidator,
            "_refresh_keys",
            lambda self, force=False: True,
        )
        authentication.register_default_capability_providers()

        static_spec = resolve_capability("authentication_provider", "static")
        proxy_spec = resolve_capability("authentication_provider", "proxy")
        service_spec = resolve_capability("authentication_provider", "service_token")
        jwt_spec = resolve_capability("authentication_provider", "jwt")
        assert static_spec is not None and static_spec.metadata == {
            "auth_method": "static",
            "supports_browser_login": False,
            "supports_proxy_auth": False,
            "supports_service_tokens": True,
            "dev_mode": True,
        }
        assert proxy_spec is not None and proxy_spec.metadata == {
            "auth_method": "proxy",
            "supports_browser_login": False,
            "supports_proxy_auth": True,
            "supports_service_tokens": False,
        }
        assert service_spec is not None and service_spec.metadata == {
            "auth_method": "bearer_token",
            "supports_browser_login": False,
            "supports_proxy_auth": False,
            "supports_service_tokens": True,
        }
        assert jwt_spec is not None and jwt_spec.metadata == {
            "auth_method": "bearer_token",
            "supports_browser_login": False,
            "supports_proxy_auth": False,
            "supports_service_tokens": False,
            "algorithm": "RS256",
        }
    finally:
        clear_capabilities("authentication_provider")


def test_jwt_current_principal_and_auth_events(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "x" * 32
    provider = authentication.JWTAuthenticationProvider(secret=secret)
    now = int(datetime.now(UTC).timestamp())
    good_token = _make_jwt(secret, {"sub": "alice", "exp": now + 60})

    with caplog.at_level("INFO"):
        principal = provider.current_principal(
            RequestContext(headers={"authorization": f"Bearer {good_token}"})
        )
        assert principal is not None and principal.subject == "alice"

        bad_result = provider.authenticate(
            RequestContext(headers={"authorization": "Bearer not.a.jwt"})
        )
        assert bad_result.authenticated is False

    log_text = caplog.text
    assert "authentication_success" in log_text
    assert "authentication_failure" in log_text


# ---------------------------------------------------------------------------
# 4. Production preflight whole-run reports
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("environment", "env_local_mode", "compose_ports", "expected_checks"),
    [
        (
            "dev",
            0o600,
            "127.0.0.1:5432:5432",
            {
                ProductionReadinessCheckId.ENV_PRODUCTION: (
                    ProductionReadinessState.FAILED,
                    ProductionReadinessReasonCode.NOT_PRODUCTION.value,
                ),
                ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600: (
                    ProductionReadinessState.PASSED,
                    ProductionReadinessReasonCode.OK.value,
                ),
            },
        ),
        (
            "production",
            0o644,
            "127.0.0.1:5432:5432",
            {
                ProductionReadinessCheckId.ENV_PRODUCTION: (
                    ProductionReadinessState.PASSED,
                    ProductionReadinessReasonCode.OK.value,
                ),
                ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600: (
                    ProductionReadinessState.FAILED,
                    ProductionReadinessReasonCode.SECRET_MODE_PERMISSIVE.value,
                ),
                ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS: (
                    ProductionReadinessState.PASSED,
                    ProductionReadinessReasonCode.OK.value,
                ),
            },
        ),
        (
            "production",
            0o600,
            "0.0.0.0:5432:5432",
            {
                ProductionReadinessCheckId.ENV_PRODUCTION: (
                    ProductionReadinessState.PASSED,
                    ProductionReadinessReasonCode.OK.value,
                ),
                ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600: (
                    ProductionReadinessState.PASSED,
                    ProductionReadinessReasonCode.OK.value,
                ),
                ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS: (
                    ProductionReadinessState.FAILED,
                    ProductionReadinessReasonCode.PROTECTED_PORTS_EXPOSED.value,
                ),
            },
        ),
    ],
)
def test_production_preflight_static_report_matrix_and_no_secret_leakage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
    env_local_mode: int,
    compose_ports: str,
    expected_checks: dict[ProductionReadinessCheckId, tuple[ProductionReadinessState, str]],
) -> None:
    secret_canary = "SUPER_SECRET_CANARY_VALUE_987654"
    compose_text = (
        "services:\n"
        "  postgres:\n"
        "    image: postgres:16\n"
        "    ports:\n"
        f'      - "{compose_ports}"\n'
        "    environment:\n"
        "      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-fallback_pass}\n"
        "      EXTRA_REF: ${UNBOUND_ONLY_VAR}\n"
    )
    phlo_dir = _write_minimal_project(
        tmp_path,
        env_local_text=f"PHLO_ENVIRONMENT={environment}\nPOSTGRES_PASSWORD={secret_canary}\n",
        env_local_mode=env_local_mode,
        compose_text=compose_text,
    )
    for var in (
        "PHLO_REGULATED",
        "PHLO_ENVIRONMENT",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "PHLO_TLS_ENABLED",
        "PHLO_ALLOW_DEFAULT_CREDENTIALS",
    ):
        monkeypatch.delenv(var, raising=False)

    plan = SimpleNamespace(
        phlo_dir=phlo_dir,
        compose_file=phlo_dir / "docker-compose.yml",
        services=[SimpleNamespace(name="postgres", profile=None)],
        service_names=("postgres",),
    )
    report = run_production_readiness(plan, tmp_path, environment=environment, live=False)
    by_id = {check.id: (check.state, check.reason_code) for check in report.checks}

    for check_id, expected in expected_checks.items():
        assert by_id[check_id] == expected

    # Report is deterministic, JSON-serializable, and never leaks secret values.
    serialized = json.dumps(report.to_dict(), sort_keys=True)
    assert secret_canary not in serialized
    assert report.stage == "static_preflight"
    assert production_preflight.ProductionReadinessCheckId.ENV_PRODUCTION.value in serialized


def test_production_preflight_shared_passwords_encrypted_secrets_tls_and_non_protected_services(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "PHLO_REGULATED",
        "PHLO_ENVIRONMENT",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "PHLO_TLS_ENABLED",
        "PHLO_ALLOW_DEFAULT_CREDENTIALS",
    ):
        monkeypatch.delenv(var, raising=False)

    # 1. Shared password across two services fails SECRETS_NO_BUNDLED_SHARED.
    shared_root = tmp_path / "shared"
    phlo_dir = _write_minimal_project(
        shared_root,
        env_local_text=(
            "PHLO_ENVIRONMENT=production\n"
            "POSTGRES_PASSWORD=same-strong-pass-123\n"
            "MINIO_ROOT_PASSWORD=same-strong-pass-123\n"
        ),
        compose_text=('services:\n  caddy:\n    image: caddy:2\n    ports:\n      - "443:443"\n'),
    )
    plan = SimpleNamespace(
        phlo_dir=phlo_dir,
        compose_file=phlo_dir / "docker-compose.yml",
        services=[SimpleNamespace(name="caddy", profile=None)],
        service_names=("caddy",),
    )
    report = run_production_readiness(plan, shared_root, environment="production", live=False)
    by_id = {c.id: (c.state, c.reason_code) for c in report.checks}
    assert by_id[ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED] == (
        ProductionReadinessState.FAILED,
        ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED.value,
    )
    assert by_id[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT] == (
        ProductionReadinessState.PASSED,
        ProductionReadinessReasonCode.OK.value,
    )
    assert by_id[ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS] == (
        ProductionReadinessState.NOT_APPLICABLE,
        ProductionReadinessReasonCode.NOT_APPLICABLE.value,
    )

    # 2. Encrypted secrets file with no .env.local passes SECRETS_ENV_LOCAL_0600.
    from phlo.config import sops_dotenv

    _, x25519 = sops_dotenv.age_modules()
    identity = x25519.Identity.generate()
    monkeypatch.setenv("SOPS_AGE_KEY", str(identity))
    enc_root = tmp_path / "encrypted"
    enc_phlo = enc_root / ".phlo"
    (enc_phlo / "secrets").mkdir(parents=True)
    enc_plain = enc_phlo / "secrets" / ".env"
    enc_plain.write_text("POSTGRES_PASSWORD=unique-strong-pass-1\n", encoding="utf-8")
    enc_plain.chmod(0o600)
    (enc_root / "phlo.yaml").write_text("format_version: 2\nname: demo\n", encoding="utf-8")
    project_secrets.encrypt_project_secrets(enc_phlo, recipients=[str(identity.to_public())])
    (enc_phlo / "docker-compose.yml").write_text(
        "services:\n  caddy:\n    image: caddy:2\n", encoding="utf-8"
    )
    enc_plan = SimpleNamespace(
        phlo_dir=enc_phlo,
        compose_file=enc_phlo / "docker-compose.yml",
        services=[SimpleNamespace(name="caddy", profile=None)],
        service_names=("caddy",),
    )
    enc_report = run_production_readiness(enc_plan, enc_root, environment="production", live=False)
    enc_by_id = {c.id: (c.state, c.reason_code) for c in enc_report.checks}
    assert enc_by_id[ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600] == (
        ProductionReadinessState.PASSED,
        ProductionReadinessReasonCode.OK.value,
    )


def _write_tls_certs(
    certs_dir: Path,
    *,
    service: str,
    ca_not_after: datetime,
    leaf_not_after: datetime,
) -> None:
    from datetime import timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "phlo-test-ca")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ca_not_after - timedelta(days=30))
        .not_valid_after(ca_not_after)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, service)])
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_name)
        .issuer_name(ca_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(leaf_not_after - timedelta(days=30))
        .not_valid_after(leaf_not_after)
        .sign(ca_key, hashes.SHA256())
    )
    certs_dir.mkdir(parents=True, exist_ok=True)
    (certs_dir / "ca.crt").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    svc_dir = certs_dir / service
    svc_dir.mkdir(parents=True, exist_ok=True)
    (svc_dir / "server.crt").write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))


@pytest.mark.parametrize(
    ("ca_offset_seconds", "leaf_offset_seconds", "expected_state", "expected_fragment"),
    [
        (3600, 3600, ProductionReadinessState.PASSED, "are issued by the stack CA and unexpired"),
        (-60, 3600, ProductionReadinessState.FAILED, "the stack CA has expired"),
        (0, 3600, ProductionReadinessState.FAILED, "the stack CA has expired"),
        (3600, -60, ProductionReadinessState.FAILED, "the postgres certificate has expired"),
        (3600, 0, ProductionReadinessState.FAILED, "the postgres certificate has expired"),
    ],
)
def test_production_preflight_internal_tls_ca_and_leaf_expiry_boundaries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ca_offset_seconds: int,
    leaf_offset_seconds: int,
    expected_state: ProductionReadinessState,
    expected_fragment: str,
) -> None:
    from datetime import timedelta

    for var in (
        "PHLO_REGULATED",
        "PHLO_ENVIRONMENT",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "PHLO_TLS_ENABLED",
        "PHLO_ALLOW_DEFAULT_CREDENTIALS",
    ):
        monkeypatch.delenv(var, raising=False)

    fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return fixed_now if tz is not None else fixed_now.replace(tzinfo=None)

    monkeypatch.setattr(production_preflight, "datetime", _FixedDatetime)

    phlo_dir = _write_minimal_project(
        tmp_path,
        env_local_text="PHLO_ENVIRONMENT=production\nPHLO_TLS_ENABLED=true\n",
    )
    _write_tls_certs(
        phlo_dir / "certs",
        service="postgres",
        ca_not_after=fixed_now + timedelta(seconds=ca_offset_seconds),
        leaf_not_after=fixed_now + timedelta(seconds=leaf_offset_seconds),
    )
    plan = SimpleNamespace(
        phlo_dir=phlo_dir,
        compose_file=phlo_dir / "docker-compose.yml",
        services=[SimpleNamespace(name="postgres", profile=None)],
        service_names=("postgres",),
    )
    report = run_production_readiness(plan, tmp_path, environment="production", live=False)
    tls_check = next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT
    )
    assert tls_check.state is expected_state
    assert expected_fragment in tls_check.message


def test_seen_sign_in_store_caps_size_and_evicts_oldest_first(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sign_ins = authentication._SignIns()
    sign_ins.most = 2
    monkeypatch.setattr(authentication, "_sign_ins", sign_ins)

    provider = authentication.StaticAuthenticationProvider(
        static_users={
            "tok-a": {"subject": "alice", "roles": ["analyst"]},
            "tok-b": {"subject": "bob", "roles": ["analyst"]},
            "tok-c": {"subject": "carol", "roles": ["analyst"]},
        }
    )

    def sign_in(token: str) -> list[str]:
        caplog.clear()
        with caplog.at_level("INFO"):
            res = provider.authenticate(
                RequestContext(headers={"authorization": f"Bearer {token}"})
            )
        assert res.authenticated is True
        return [r.getMessage() for r in caplog.records if r.levelname == "INFO"]

    # First sign-in for each of 3 users logs at INFO; capacity stays capped at 2.
    assert any("authentication_success" in m for m in sign_in("tok-a"))
    assert any("authentication_success" in m for m in sign_in("tok-b"))
    assert any("authentication_success" in m for m in sign_in("tok-c"))
    assert len(sign_ins._seen) == 2

    # Bob is still remembered (no INFO log), while Alice (seen longest ago) was evicted and logs INFO again.
    assert not any("authentication_success" in m for m in sign_in("tok-b"))
    assert any("authentication_success" in m for m in sign_in("tok-a"))
    assert len(sign_ins._seen) == 2
