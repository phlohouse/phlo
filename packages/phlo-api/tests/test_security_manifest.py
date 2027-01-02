"""Mechanical coverage and access-matrix tests for the mandatory API boundary.

Every registered route must appear in the security manifest with a canonical
action, and an unclassified route fails validation. Authorization cases pin the
failure semantics: anonymous requests are rejected before handlers reach the
application, unregulated surfaces pass through, and principals are checked
against the resolved resource identity with correlation context attached.
"""

from __future__ import annotations

import asyncio
import json
from fnmatch import fnmatchcase
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from phlo.capabilities.interfaces import AuthorizationDecision, AuthPrincipal, Principal
from phlo.rbac.models import CANONICAL_ACTIONS, ResourceType
from phlo.security.adapters import EnforcementResult
from phlo.security.reader import Reader
from starlette.requests import Request

from phlo_api.main import app
from phlo_api.route_table import app_routes
from phlo_api.security_manifest import (
    HTTP_ROUTE_DECLARATIONS,
    HTTP_ROUTE_MANIFEST,
    OperationSpec,
    _route_for_request,
    may_http_operation,
    resolve_resource,
    validate_manifest,
    validate_operation_registry,
)


class _Backend:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed
        self.calls: list[tuple[str, str, str]] = []
        self.contexts = []

    def explain_decision(self, principal, action, resource, context=None):
        self.calls.append((principal.subject, action, resource.resource_id))
        self.contexts.append(context)
        return AuthorizationDecision(
            allowed=self.allowed,
            reason_code="explicit_allow" if self.allowed else "default_deny",
            policy_id="test-policy" if self.allowed else None,
            explanation="test decision",
        )


@pytest.fixture(autouse=True)
def _regulated_manifest_boundary(monkeypatch):
    """Keep existing manifest authorization cases explicitly regulated."""
    from phlo_api import security_manifest

    monkeypatch.setattr(security_manifest, "is_regulated", lambda: True)

    def enforce_with_test_backend(*, principal, action, resource, context, **_kwargs):
        backend = security_manifest.get_authorization_backend()
        if backend is None:
            return EnforcementResult.error(reason_code="backend_unavailable")
        decision = backend.explain_decision(
            Principal(
                subject=principal.subject,
                principal_type=principal.principal_type,
                roles=principal.groups,
            ),
            action,
            resource,
            context,
        )
        if decision.allowed:
            return EnforcementResult.allow()
        return EnforcementResult.deny(reason_code=decision.reason_code)

    monkeypatch.setattr(security_manifest, "enforce", enforce_with_test_backend)


def _principal(subject: str = "viewer") -> tuple[AuthPrincipal, Principal]:
    auth = AuthPrincipal(subject=subject, principal_type="user", groups=())
    canonical = Principal(subject=subject, principal_type="user", roles=(subject,))
    return auth, canonical


def test_http_route_manifest_covers_every_registered_route() -> None:
    resolved = validate_manifest(app)
    actual_operations = {
        (method, entry.path)
        for entry in app_routes(app)
        if entry.methods
        for method in entry.methods
    }
    resolved_operations = {(method, spec.path) for spec in resolved for method in spec.methods}
    assert resolved_operations == actual_operations
    assert len(HTTP_ROUTE_MANIFEST) == len(
        {entry.name for entry in app_routes(app) if entry.methods}
    )


def test_non_http_registry_is_complete_and_unique() -> None:
    validate_operation_registry()
    assert all(spec.surface == "http" for spec in HTTP_ROUTE_MANIFEST.values())
    assert not any(
        name.startswith(("hasura.", "dagster.graphql", "hasura.websocket"))
        for name in HTTP_ROUTE_MANIFEST
    )


def test_regulated_surface_adapter_is_derived_from_http_manifest() -> None:
    from phlo_api.regulated_surface_adapter import PhloAPIRegulatedSurfaceAdapter

    manifest_pairs = {(spec.action, spec.resource_type) for spec in HTTP_ROUTE_MANIFEST.values()}
    operations = PhloAPIRegulatedSurfaceAdapter().list_operations()
    adapter_pairs = {(operation["action"], operation["resource_type"]) for operation in operations}

    assert adapter_pairs == manifest_pairs
    assert all(operation["operation_name"].startswith("http.") for operation in operations)


def test_every_route_uses_words_that_regulated_mode_knows() -> None:
    """Else the API does not start in regulated mode."""
    actions = {spec.action for spec in HTTP_ROUTE_DECLARATIONS}
    kinds = {spec.resource_type for spec in HTTP_ROUTE_DECLARATIONS}
    assert actions - CANONICAL_ACTIONS == set()
    assert kinds - {kind.value for kind in ResourceType} == set()


def test_read_surfaces_use_their_specific_canonical_actions() -> None:
    assert HTTP_ROUTE_MANIFEST["v1_check_connection"].action == "observability.read"
    assert HTTP_ROUTE_MANIFEST["v1_run_report"].action == "run.read"
    assert HTTP_ROUTE_MANIFEST["v1_run_report"].resource_keys == (
        "project_id",
        "run_id",
        "attempt",
    )


def test_log_routes_keep_auth_and_the_store_choice_is_not_identity() -> None:
    """Log routes remain classified; the store parameter is not part of auth identity."""
    resolved = {spec.operation_name: spec for spec in validate_manifest(app)}
    for name in (
        "v1_check_connection",
        "v1_query_logs",
        "v1_query_run_logs",
        "v1_stream_run_logs",
        "v1_query_asset_logs",
        "v1_get_log_labels",
    ):
        spec = resolved[name]
        assert "store" not in spec.resource_keys
        assert spec.action in {"observability.read", "audit.read"}
        assert spec.path is not None
        assert spec.path.startswith("/api/v1/logs")


def test_authoring_writes_are_honestly_project_scoped() -> None:
    for name in (
        "v1_create_pipeline",
        "v1_validate_pipeline",
        "v1_validate_schema",
        "v1_lint_project",
    ):
        spec = HTTP_ROUTE_MANIFEST[name]
        assert spec.resource_type == "project"
        assert spec.resource_keys == ()


def test_path_resource_identity_includes_every_scoped_read_key() -> None:
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/observatory/row-journey/orders/row-7",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        },
        receive,
    )
    spec = OperationSpec(
        operation_name="row_journey",
        surface="http",
        action="table.read",
        resource_type="table",
        resource_keys=("table_id", "row_id"),
    )

    resource = asyncio.run(
        resolve_resource(request, spec, {"table_id": "orders", "row_id": "row-7"})
    )

    assert resource.resource_id == "table_id=orders|row_id=row-7"


def test_unclassified_route_fails_mechanical_validation() -> None:
    candidate = FastAPI()

    @candidate.get("/unclassified")
    def unclassified() -> dict[str, bool]:
        return {"ok": True}

    with pytest.raises(RuntimeError, match="unclassified"):
        validate_manifest(candidate)


def test_manifest_supports_fastapi_lazy_included_routers(monkeypatch) -> None:
    from phlo_api import security_manifest

    router = APIRouter()

    @router.get("/runs/{run_id}", name="included_run")
    def included_run(run_id: str) -> dict[str, str]:
        return {"run_id": run_id}

    included = SimpleNamespace(
        original_router=router,
        include_context=SimpleNamespace(prefix="/api"),
    )
    candidate = FastAPI()
    candidate.router.routes[:] = [included]
    spec = OperationSpec(
        operation_name="included_run",
        surface="http",
        action="run.read",
        resource_type="run",
    )
    original_manifest = security_manifest.HTTP_ROUTE_MANIFEST
    monkeypatch.setattr(security_manifest, "HTTP_ROUTE_MANIFEST", {"included_run": spec})
    try:
        resolved = validate_manifest(candidate)
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/runs/run-1",
                "headers": [],
                "query_string": b"",
                "server": ("testserver", 80),
                "client": ("127.0.0.1", 1234),
            }
        )

        assert {(method, route.path) for route in resolved for method in route.methods} == {
            ("GET", "/api/runs/{run_id}")
        }
        assert _route_for_request(candidate, request) == (
            resolved[0],
            {"run_id": "run-1"},
        )
    finally:
        monkeypatch.setattr(security_manifest, "HTTP_ROUTE_MANIFEST", original_manifest)
        validate_manifest(app)


def test_anonymous_protected_request_is_401_before_handler(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    monkeypatch.setattr("phlo_api.security_manifest.is_regulated", lambda: True)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    called = False

    def load_config() -> dict[str, str]:
        nonlocal called
        called = True
        return {"name": "should-not-run"}

    monkeypatch.setattr(main, "load_phlo_config", load_config)
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: None)

    response = TestClient(app).get("/api/v1/config")

    assert response.status_code == 401
    assert called is False


def test_detailed_health_summary_is_protected(monkeypatch) -> None:
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: None)

    response = TestClient(app).get("/api/v1/observability/health")

    assert response.status_code == 401


def test_unknown_path_remains_a_safe_404() -> None:
    response = TestClient(app).get("/api/does-not-exist")

    assert response.status_code == 404


def test_authenticated_principal_without_permission_is_403(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    backend = _Backend(allowed=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "should-not-run"})

    response = TestClient(app).get("/api/v1/config", headers={"Authorization": "Bearer viewer"})

    assert response.status_code == 403
    assert response.json()["error"] == {"code": "forbidden", "message": "access_denied"}
    assert backend.calls and backend.calls[0][1] == "platform_metadata.read"


@pytest.mark.parametrize("authenticated", [False, True])
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/admin/roles"),
        (
            "GET",
            "/api/v1/admin/permissions?action=table.query&resource_type=data product&resource_id=orders",
        ),
        ("POST", "/api/v1/admin/access"),
    ],
)
def test_role_setup_is_admin_authorized_before_storage(
    monkeypatch, authenticated, method, path
) -> None:
    auth, _canonical = _principal("viewer")
    backend = _Backend(allowed=False)
    monkeypatch.setattr(
        "phlo_api.security_manifest.get_request_principal",
        lambda _request: auth if authenticated else None,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)
    response = TestClient(app).request(
        method, path, json={"sql": "DROP USER alice"} if method == "POST" else None
    )
    assert response.status_code == (403 if authenticated else 401)
    if authenticated:
        assert backend.calls[0][1] == ("admin.manage" if method == "POST" else "admin.read")


def test_scoped_principal_is_allowed_and_resource_is_checked(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal("operator")
    backend = _Backend(allowed=True)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: allowed\n")
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "allowed"})

    response = TestClient(app).get("/api/v1/config", headers={"Authorization": "Bearer operator"})

    assert response.status_code == 200
    assert response.json() == {"name": "allowed"}
    assert backend.calls[0] == ("operator", "platform_metadata.read", "project")


def test_authorization_receives_request_correlation_before_handler(monkeypatch, tmp_path) -> None:
    auth, canonical = _principal("operator")
    backend = _Backend(allowed=True)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: allowed\n")
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)

    response = TestClient(app).get(
        "/api/v1/config",
        headers={"Authorization": "Bearer operator", "X-Request-Id": "corr-123"},
    )

    assert response.status_code == 200
    assert response.headers["x-request-id"] == "corr-123"
    assert backend.contexts[0].request_id == "corr-123"


def test_authenticated_request_without_backend_is_503(monkeypatch) -> None:
    auth, canonical = _principal("operator")
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: None)

    response = TestClient(app).get("/api/v1/config", headers={"Authorization": "Bearer operator"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
    assert response.json()["error"]["message"] == "authorization_unavailable"


@pytest.mark.parametrize(
    ("decision", "expected_status"),
    [("allow", 200), ("deny", 403), ("canonicalization_failed", 503)],
)
def test_regulated_route_uses_auth_principal_and_actual_policy_target(
    monkeypatch, tmp_path, decision: str, expected_status: int
) -> None:
    from phlo_api import main

    auth, _canonical = _principal("operator")
    calls: list[tuple[object, str, str, str]] = []

    def enforce_call(*, principal, action, resource, **_kwargs):
        calls.append((principal, action, resource.resource_type, resource.resource_id))
        assert isinstance(principal, AuthPrincipal)
        if decision == "allow":
            return EnforcementResult.allow()
        if decision == "deny":
            return EnforcementResult.deny(reason_code="default_deny")
        return EnforcementResult.error(reason_code="canonicalization_failed")

    monkeypatch.setattr("phlo_api.security_manifest.is_regulated", lambda: True)
    monkeypatch.setattr("phlo_api.security_manifest.enforce", enforce_call)
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda *_args, **_kwargs: pytest.fail("regulated path must pass AuthPrincipal to core"),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "regulated"})

    response = TestClient(app).get("/api/v1/config", headers={"Authorization": "Bearer operator"})

    assert response.status_code == expected_status
    assert calls == [(auth, "platform_metadata.read", "platform_metadata", "project")]
    if expected_status == 200:
        assert response.json() == {"name": "regulated"}


def test_regulated_anonymous_route_is_401_before_policy(monkeypatch) -> None:
    monkeypatch.setattr("phlo_api.security_manifest.is_regulated", lambda: True)
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: None)

    response = TestClient(app).get("/api/v1/config")

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("path", "action", "resource_type"),
    [
        ("/api/v1/service-definitions?name=allowed", "service.read", "service"),
        ("/api/v1/config?name=allowed", "platform_metadata.read", "platform_metadata"),
    ],
)
def test_collection_query_keys_cannot_shrink_authorization_scope(
    monkeypatch, path: str, action: str, resource_type: str
) -> None:
    auth, canonical = _principal("viewer")
    backend = _Backend(allowed=False)
    monkeypatch.setattr("phlo_api.security_manifest.get_request_principal", lambda _request: auth)
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)

    response = TestClient(app).get(path, headers={"Authorization": "Bearer viewer"})

    assert response.status_code == 403
    assert backend.calls == [("viewer", action, "project")]


def test_path_body_identity_mismatch_is_rejected_before_authorization() -> None:
    from phlo_api.security_manifest import OperationSpec, resolve_resource

    async def receive():
        return {
            "type": "http.request",
            "body": json.dumps({"product_id": "payments"}).encode(),
            "more_body": False,
        }

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/tables/orders",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", b"25"),
            ],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        },
        receive,
    )
    spec = OperationSpec(
        operation_name="test",
        surface="http",
        action="table.read",
        resource_type="table",
        resource_keys=("product_id",),
        resource_sources=(("product_id", "path_body"),),
    )

    with pytest.raises(Exception, match="ambiguous_resource"):
        asyncio.run(resolve_resource(request, spec, {"product_id": "orders"}))


def _production_enforcement(
    monkeypatch,
    *,
    principal=None,
    canonical=None,
    backend=None,
):
    """Switch the boundary to non-regulated production HTTP enforcement."""
    monkeypatch.setattr("phlo_api.security_manifest.is_regulated", lambda: False)
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.setattr(
        "phlo_api.security_manifest.get_request_principal", lambda _request: principal
    )
    # The non-regulated enforcement path resolves the canonical principal via
    # phlo_api.api.authorization.resolve_request_principal; pin that seam too.
    monkeypatch.setattr(
        "phlo_api.security_manifest.resolve_request_principal",
        lambda _request, require_auth=True: canonical,
    )
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)


def test_production_health_remains_public(monkeypatch) -> None:
    _production_enforcement(monkeypatch, principal=None)
    response = TestClient(app).get("/health", headers={})
    assert response.status_code == 200


def test_production_anonymous_non_public_request_is_401_before_handler(
    monkeypatch, tmp_path
) -> None:
    from phlo_api import main

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    called = False

    def load_config() -> dict[str, str]:
        nonlocal called
        called = True
        return {"name": "should-not-run"}

    monkeypatch.setattr(main, "load_phlo_config", load_config)
    _production_enforcement(monkeypatch, principal=None)

    response = TestClient(app).get("/api/v1/config")
    assert response.status_code == 401
    assert called is False


@pytest.mark.parametrize(("allowed", "status"), [(None, 401), (False, 403)])
def test_head_is_held_to_the_rules_of_the_get_that_answers_it(
    monkeypatch, tmp_path, allowed: bool | None, status: int
) -> None:
    from phlo_api import main

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    called = False

    def load_config() -> dict[str, str]:
        nonlocal called
        called = True
        return {"name": "should-not-run"}

    monkeypatch.setattr(main, "load_phlo_config", load_config)
    auth, canonical = _principal()
    _production_enforcement(
        monkeypatch,
        principal=None if allowed is None else auth,
        canonical=canonical,
        backend=_Backend(allowed=False),
    )

    response = TestClient(app).head("/api/v1/config")

    assert response.status_code == status
    assert called is False


def test_production_authenticated_without_backend_is_503(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "development"})
    _production_enforcement(monkeypatch, principal=auth, canonical=canonical, backend=None)

    response = TestClient(app).get("/api/v1/config", headers={})
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "authorization_unavailable"


def test_production_denied_principal_is_403(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "development"})
    _production_enforcement(
        monkeypatch, principal=auth, canonical=canonical, backend=_Backend(allowed=False)
    )

    response = TestClient(app).get("/api/v1/config", headers={})
    assert response.status_code == 403


def test_production_allowed_principal_reaches_handler(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "development"})
    _production_enforcement(
        monkeypatch, principal=auth, canonical=canonical, backend=_Backend(allowed=True)
    )

    response = TestClient(app).get("/api/v1/config", headers={})
    assert response.status_code == 200
    assert response.json() == {"name": "development"}


@pytest.mark.parametrize("part", ["page", "words", "pdf"])
def test_a_report_is_opened_by_whoever_it_is_shared_with_and_no_role_is_needed(
    monkeypatch, tmp_path, part
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nenvironments: {prod: {dagster_location: prod, nessie_ref: main}}\n",
        encoding="utf-8",
    )

    def ask(**claims) -> int:
        nobody = AuthPrincipal("bo", "user", claims=claims)
        _production_enforcement(monkeypatch, principal=nobody, backend=_Backend(allowed=False))
        for module in ("api.operation_controls", "api.v1_reports"):
            monkeypatch.setattr(f"phlo_api.{module}.get_request_principal", lambda _: nobody)
        reader = Reader(frozenset({"bo"}), frozenset(), frozenset())
        access = SimpleNamespace(may_give_access=lambda: False)
        monkeypatch.setattr("phlo_api.api.v1_reports.reader_of", lambda _: reader)
        monkeypatch.setattr("phlo_api.api.v1_reports.access_of", lambda *_: access)
        return TestClient(app).get(f"/api/v1/reports/sales/{part}?env=prod").status_code

    # The report's own list answers, and there is no such report.
    assert ask() == 404
    assert ask(scope="project:write") == 403


def test_production_explicit_optional_authorization_starts_with_a_warning(monkeypatch) -> None:
    from phlo.security import mode as security_mode

    from phlo_api import security_manifest

    warnings: list[str] = []
    monkeypatch.setattr(
        security_mode.logger, "warning", lambda event, **fields: warnings.append(event)
    )
    monkeypatch.setattr(security_mode, "_OPT_OUT_WARNED", False)
    monkeypatch.setenv("PHLO_REGULATED", "false")
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "optional")

    assert security_manifest._warn_explicit_optional_in_production() is None
    assert warnings == ["production_authorization_opted_out"]
    assert security_manifest.requires_http_authorization() is False


def test_production_unset_mode_still_requires_authorization(monkeypatch) -> None:
    from phlo_api import security_manifest

    monkeypatch.setenv("PHLO_REGULATED", "false")
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)

    assert security_manifest._warn_explicit_optional_in_production() is None
    assert security_manifest.requires_http_authorization() is True


class _RecordingEmitter:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.events: list[dict] = []

    def emit_authorization(self, **event):  # reason: records whatever the emitter is given
        if self.fail:
            raise RuntimeError("audit store unavailable")
        self.events.append(event)


def _audited(monkeypatch, emitter: _RecordingEmitter) -> None:
    monkeypatch.setattr("phlo_api.security_manifest.audit_enabled", lambda: True)
    monkeypatch.setattr(
        "phlo.security.enforcement.EnforcementContext.get_instance",
        classmethod(lambda cls: SimpleNamespace(audit_emitter=emitter)),
    )


def test_opt_in_audit_records_denials_without_regulated_mode(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "development"})
    _production_enforcement(
        monkeypatch, principal=auth, canonical=canonical, backend=_Backend(allowed=False)
    )
    emitter = _RecordingEmitter()
    _audited(monkeypatch, emitter)

    response = TestClient(app).get("/api/v1/config", headers={"Authorization": "Bearer viewer"})

    assert response.status_code == 403
    assert [(e["decision"], e["action"], e["require_durable"]) for e in emitter.events] == [
        ("deny", "platform_metadata.read", False)
    ]
    assert emitter.events[0]["actor_subject"] == "viewer"


def test_opt_in_audit_skips_permitted_reads(monkeypatch, tmp_path) -> None:
    from phlo_api import main

    auth, canonical = _principal()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(main, "load_phlo_config", lambda: {"name": "development"})
    _production_enforcement(
        monkeypatch, principal=auth, canonical=canonical, backend=_Backend(allowed=True)
    )
    emitter = _RecordingEmitter()
    _audited(monkeypatch, emitter)

    assert (
        TestClient(app)
        .get("/api/v1/config", headers={"Authorization": "Bearer viewer"})
        .status_code
        == 200
    )
    assert emitter.events == []


@pytest.mark.parametrize("fail", [False, True])
def test_opt_in_audit_must_persist_a_permitted_change_before_it_runs(
    monkeypatch, tmp_path, fail
) -> None:
    from phlo_api.access_sql import AccessView
    from phlo_api.api import v1_admin_identity

    auth, canonical = _principal("admin")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _production_enforcement(
        monkeypatch, principal=auth, canonical=canonical, backend=_Backend(allowed=True)
    )
    emitter = _RecordingEmitter(fail=fail)
    _audited(monkeypatch, emitter)
    reached = []
    monkeypatch.setattr(
        v1_admin_identity,
        "_planned",
        lambda *_args: (
            reached.append(True)
            or SimpleNamespace(hides=[], view=AccessView(did=[], notes=[], files=[]))
        ),
    )

    response = TestClient(app).post(
        "/api/v1/admin/access",
        json={"sql": "DROP USER alice", "check": True},
        headers={"Authorization": "Bearer admin"},
    )

    if fail:
        assert response.status_code == 503, response.text
        assert response.json()["error"]["message"] == "audit_unavailable"
        assert reached == []
    else:
        assert [(e["decision"], e["require_durable"]) for e in emitter.events] == [("allow", True)]


def test_a_page_that_asks_what_is_allowed_leaves_no_trace(monkeypatch, tmp_path) -> None:
    auth, canonical = _principal("admin")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    backend = _Backend(allowed=True)
    _production_enforcement(monkeypatch, principal=auth, canonical=canonical, backend=backend)
    emitter = _RecordingEmitter()
    _audited(monkeypatch, emitter)

    response = TestClient(app).get(
        "/api/v1/action-availability?env=prod", headers={"Authorization": "Bearer admin"}
    )

    assert response.status_code == 200, response.text
    assert len(backend.calls) > 10
    assert emitter.events == []


def test_asking_cannot_stand_in_for_the_check_of_a_change() -> None:
    request = Request({"type": "http", "method": "POST", "headers": []})

    with pytest.raises(RuntimeError, match="enforce it instead"):
        asyncio.run(may_http_operation(request, HTTP_ROUTE_MANIFEST["v1_host_job_ask"], {}))


def test_audit_is_off_unless_turned_on(monkeypatch, tmp_path) -> None:
    from phlo.config.project import clear_config_cache
    from phlo.security.mode import audit_enabled

    monkeypatch.delenv("PHLO_REGULATED", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    clear_config_cache()
    assert audit_enabled() is False
    (tmp_path / "phlo.yaml").write_text("name: demo\napi:\n  audit: true\n")
    clear_config_cache()
    try:
        assert audit_enabled() is True
    finally:
        clear_config_cache()


def test_the_local_development_admin_can_open_every_page():
    """Each read route is covered by what `phlo init` grants, so no link ends in a refusal."""
    from phlo.cli.commands.services.utils import DEV_PLATFORM_READS

    grants = [
        ("platform_metadata.read", "platform_metadata", ("*",)),
        ("admin.read", "admin", ("*",)),
        ("settings.read", "settings", ("*",)),
        ("*.read", "*", ("env=*",)),
        *DEV_PLATFORM_READS,
    ]

    def covered(spec: OperationSpec) -> bool:
        resource = "|".join(f"{key}=x" for key in spec.resource_keys) or "project"
        return any(
            fnmatchcase(spec.action, action)
            and kind in ("*", spec.resource_type)
            and any(fnmatchcase(resource, pattern) for pattern in patterns)
            for action, kind, patterns in grants
        )

    reads = [
        spec
        for spec in HTTP_ROUTE_DECLARATIONS
        if not spec.public and spec.action.endswith(".read")
    ]
    assert reads
    assert [spec.operation_name for spec in reads if not covered(spec)] == []


def _allowed(role: str, spec: OperationSpec) -> bool:
    from phlo.rbac.starting_rules import starting_rules

    resource = "|".join(f"{key}=x" for key in spec.resource_keys) or "project"
    return any(
        fnmatchcase(spec.action, rule["action"])
        and rule["resource"]["type"] in ("*", spec.resource_type)
        and fnmatchcase(resource, rule["resource"]["id_pattern"])
        for rule in starting_rules(["x"])
        if rule["principal"]["roles"] == [role]
    )


def test_a_viewer_changes_nothing_and_no_role_but_admin_reaches_the_host():
    """What phlo lets the other roles do from the start, against every route there is."""
    protected = [
        spec for spec in HTTP_ROUTE_DECLARATIONS if not spec.public and not spec.any_signed_in
    ]
    assert {
        spec.operation_name
        for spec in protected
        if not spec.action.endswith(".read") and _allowed("viewer", spec)
    } == set()
    for role in ("viewer", "analyst", "developer", "operator"):
        may = {spec.action for spec in protected if _allowed(role, spec)}
        assert not may & {"admin.manage", "settings.manage", "service.manage"}, role
    assert {spec.action for spec in protected if _allowed("operator", spec)} >= {
        "asset.manage",
        "run.manage",
    }
    # A try runs SQL that nobody read yet, with the rights of the pipelines.
    [trying] = [spec for spec in protected if spec.operation_name == "v1_change_try"]
    [writing] = [spec for spec in protected if spec.operation_name == "v1_change_create"]
    assert _allowed("analyst", writing) and not _allowed("analyst", trying)
    assert _allowed("developer", trying)
    # The same action on the project puts changes live and deletes tables.
    whole = [
        spec
        for spec in protected
        if (spec.action, spec.resource_type) == ("asset.manage", "project")
    ]
    assert whole
    assert not any(_allowed("operator", spec) for spec in whole)


def test_a_route_added_after_the_first_request_is_found() -> None:
    late = FastAPI()
    router = APIRouter()
    late.include_router(router)
    request = Request(
        {"type": "http", "method": "GET", "path": "/api/v1/runs", "headers": [], "app": late}
    )
    assert _route_for_request(late, request) is None

    late.add_api_route("/api/v1/runs", lambda: None, name="v1_runs", methods=["GET"])
    found = _route_for_request(late, request)
    assert found is not None
    assert found[0].operation_name == "v1_runs"
