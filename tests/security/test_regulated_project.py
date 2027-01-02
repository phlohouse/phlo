"""The startup check of regulated mode: a project that has everything, and one thing wrong at a time."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from phlo.capabilities import clear_all_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.infrastructure import clear_config_cache
from phlo.security import validation
from phlo.security.validation import (
    RegulatedValidationError,
    RegulatedValidationReport,
    require_regulated_validation,
    run_regulated_validation,
)

ROLES = {"version": 1, "roles": {"analyst": {"inherits": []}}}
RULE = {
    "policy_id": "read",
    "effect": "allow",
    "principal": {"roles": ["analyst"]},
    "action": "table.read",
    "resource": {"type": "table", "id_pattern": "sales.*"},
}
SETTINGS = {
    "PHLO_REGULATED": "true",
    "PHLO_AUTHENTICATION_PROVIDER": "jwt",
    "PHLO_AUTH_JWT_JWKS_URL": "https://id.test/keys",
    "PHLO_AUTH_JWT_ISSUER": "https://id.test",
    "PHLO_AUTH_JWT_AUDIENCE": "phlo",
    "PHLO_AUTHORIZATION_BACKEND": "rbac",
    "PHLO_AUTHORIZATION_MODE": "required",
    "PHLO_AUDIT_HMAC_KEY": "a",
    "PHLO_SIGNATURE_HMAC_KEY": "b",
    "PHLO_OBSERVATORY_SETTINGS_BACKEND": "postgres",
}


class Surface:
    """phlo-api, as regulated mode sees it."""

    framework_type = "fastapi"

    def __init__(self, active: object = True, action: str = "table.read", kind: str = "table"):
        self.active, self.operations = active, [{"action": action, "resource_type": kind}]

    def is_active(self, runtime: object) -> bool:
        if isinstance(self.active, Exception):
            raise self.active
        return bool(self.active) and runtime == "app"

    def list_operations(self) -> list[dict[str, str]]:
        return self.operations


class Project:
    def __init__(self, root: Path, patch: pytest.MonkeyPatch) -> None:
        self.root, self.patch, self.surface = root, patch, Surface()
        self.registered = {
            "authentication_provider": {"jwt"},
            "authorization_policy_backend": {"rbac"},
        }
        for name, value in SETTINGS.items():
            patch.setenv(name, value)
        patch.setenv("PHLO_PROJECT_PATH", str(root))
        self.write("phlo.yaml", {"name": "shop"})
        self.write("access/roles.yaml", ROLES)
        self.write("access/policies.yaml", {"version": 1, "policies": [RULE]})
        self.write(
            ".phlo/docker-compose.yml",
            {"services": {"postgres": {"labels": {"phlo.regulated": "yes: It is internal."}}}},
        )

    def write(self, name: str, content: Any) -> None:
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(content if isinstance(content, str) else yaml.safe_dump(content))

    def check(self, **arguments: Any) -> RegulatedValidationReport:
        clear_config_cache()
        clear_all_capabilities()
        registry = get_capability_registry()
        ordinary = registry.list

        def listed(kind: str) -> list[Any]:
            if kind == "regulated_surface":
                return (
                    [SimpleNamespace(name="phlo-api", provider=self.surface)]
                    if self.surface
                    else []
                )
            return ordinary(kind)

        self.patch.setattr(registry, "list", listed)
        self.patch.setattr(
            "phlo.capabilities.resolver.list_capabilities",
            lambda kind: sorted(self.registered.get(kind, ())),
        )
        self.patch.setattr(
            "phlo.capabilities.resolver.resolve_capability",
            lambda kind, name: object() if name in self.registered.get(kind, ()) else None,
        )
        return run_regulated_validation(runtime="app", **arguments)

    def wrong(self, **arguments: Any) -> dict[str, str]:
        """What fails, by the name of the check."""
        report = self.check(**arguments)
        assert report.passed is (not report.errors)
        wrong = {check.name: check.message for check in report.checks if not check.passed}
        assert report.errors == [f"{name}: {message}" for name, message in wrong.items()]
        return wrong


@pytest.fixture
def project(tmp_path, monkeypatch):
    yield Project(tmp_path, monkeypatch)
    clear_all_capabilities()
    clear_config_cache()


def test_a_project_that_has_everything_starts(project):
    report = project.check()
    assert report.errors == []
    assert report.passed and report.regulated_enabled
    said = {check.name: check.message for check in report.checks}
    assert said.pop("canonical_rbac_configured").startswith(
        "Canonical RBAC configured and valid (version hash: "
    )
    assert said == {
        "identity_provider_configured": "Configured regulated identity provider: jwt",
        "authorization_backend_configured": "Authorization backend 'rbac' is configured and registered",
        "fail_closed_mode": "Fail-closed mode enabled via environment (required)",
        "compliance_hmac_keys_configured": "Regulated audit and signature HMAC keys are configured",
        "canonical_taxonomy_supported": (
            "All surface operations use canonical actions and resource types"
        ),
        "backend_sync_status": "Backend compilers are available and cover all configured actions",
        "internal_backend_boundary": (
            "Generated regulated Compose keeps backend services internal: postgres"
        ),
        "settings_backend_durable": "Settings backend 'postgres' is durable",
        "phlo_api_adapter_registered": "phlo-api regulated surface adapter is registered and active",
        "regulated_surfaces_registered": "Registered: phlo-api; not yet integrated: cli",
    }
    require_regulated_validation(runtime="app")


def test_outside_regulated_mode_nothing_is_asked(project):
    project.patch.setenv("PHLO_REGULATED", "false")
    project.write("access/roles.yaml", "{")
    report = project.check()
    assert report.passed and not report.regulated_enabled
    assert [(check.name, check.passed, check.required) for check in report.checks] == [
        ("regulated_enabled", True, False)
    ]


@pytest.mark.parametrize(
    ("name", "value", "check", "words"),
    [
        (
            "PHLO_AUTH_JWT_JWKS_URL",
            "",
            "identity_provider_configured",
            "is missing PHLO_AUTH_JWT_JWKS_URL",
        ),
        (
            "PHLO_AUTH_JWT_ISSUER",
            " ",
            "identity_provider_configured",
            "requires PHLO_AUTH_JWT_ISSUER",
        ),
        (
            "PHLO_AUTH_JWT_AUDIENCE",
            " ",
            "identity_provider_configured",
            "requires PHLO_AUTH_JWT_AUDIENCE",
        ),
        ("PHLO_AUTHENTICATION_PROVIDER", "static", "identity_provider_configured", "Unsupported"),
        (
            "PHLO_AUTHORIZATION_BACKEND",
            "opa",
            "authorization_backend_configured",
            "'opa' is not registered",
        ),
        ("PHLO_AUTHORIZATION_MODE", "sometimes", "fail_closed_mode", "'sometimes'"),
        ("PHLO_AUDIT_HMAC_KEY", " ", "compliance_hmac_keys_configured", "PHLO_AUDIT_HMAC_KEY"),
        (
            "PHLO_SIGNATURE_HMAC_KEY",
            " ",
            "compliance_hmac_keys_configured",
            "PHLO_SIGNATURE_HMAC_KEY",
        ),
        (
            "PHLO_OBSERVATORY_SETTINGS_BACKEND",
            "memory",
            "settings_backend_durable",
            "memory backend",
        ),
        ("PHLO_OBSERVATORY_SETTINGS_BACKEND", "paper", "settings_backend_durable", "is invalid"),
    ],
)
def test_one_wrong_setting_stops_the_start_and_is_named(project, name, value, check, words):
    project.patch.setenv(name, value)
    wrong = project.wrong()
    assert list(wrong) == [check]
    assert words in wrong[check]
    with pytest.raises(
        RegulatedValidationError, match=f"Regulated mode validation failed.*{check}"
    ):
        require_regulated_validation(runtime="app")


def test_the_settings_can_be_in_phlo_yaml(project):
    for name in ("PHLO_AUTH_JWT_JWKS_URL", "PHLO_AUTH_JWT_ISSUER", "PHLO_AUTH_JWT_AUDIENCE"):
        project.patch.delenv(name)
    project.patch.delenv("PHLO_AUTHORIZATION_MODE")
    jwt = {"jwks_url": "https://id.test/keys", "issuer": "https://id.test", "audience": "phlo"}
    project.write(
        "phlo.yaml",
        {
            "name": "shop",
            "authentication": {"jwt": jwt},
            "api": {"authorization": {"mode": "required"}},
        },
    )
    report = project.check()
    assert report.errors == []
    assert "Fail-closed mode enabled via config (required)" in {c.message for c in report.checks}


@pytest.mark.parametrize(
    ("file", "content", "checks"),
    [
        ("access/roles.yaml", "roles: [", {"canonical_rbac_configured", "backend_sync_status"}),
        (
            "access/policies.yaml",
            {"version": 1, "policies": [{**RULE, "principal": {"roles": ["nobody"]}}]},
            {"canonical_rbac_configured"},
        ),
        (".phlo/docker-compose.yml", "[]", {"internal_backend_boundary"}),
        (".phlo/docker-compose.yml", "services: [", {"internal_backend_boundary"}),
        (
            ".phlo/docker-compose.yml",
            {"services": {"postgres": "x"}},
            {"internal_backend_boundary", "unsupported_surfaces_disabled"},
        ),
    ],
)
def test_one_wrong_file_stops_the_start(project, file, content, checks):
    project.write(file, content)
    assert set(project.wrong()) == checks


def test_missing_access_files_are_named(project):
    (project.root / "access/policies.yaml").unlink()
    wrong = project.wrong()
    assert "not found" in wrong["canonical_rbac_configured"]
    assert "policies.yaml" in wrong["canonical_rbac_configured"]


def test_a_rule_that_no_service_can_keep_stops_the_start(project):
    """Else the rule would look as if it held while nothing keeps it."""

    class Never:
        def __init__(self, backend: object) -> None:
            pass

        def applicability_of(self, policy: object) -> str:
            return "unsupported"

        def compile(self, rbac: object, context: object) -> None:
            raise AssertionError("not reached by the check of coverage")

    project.patch.setattr(validation, "COMPILER_REGISTRY", {"a": Never, "b": Never})
    assert project.wrong() == {
        "backend_sync_status": "Actions without compiler support: table.read"
    }


@pytest.mark.parametrize(
    ("surface", "check"),
    [
        (None, "phlo_api_adapter_registered"),
        (Surface(active=False), "phlo_api_adapter_active"),
        (Surface(active=RuntimeError("broken")), "phlo_api_adapter_active"),
        (Surface(action="table.guess"), "canonical_taxonomy_supported"),
        (Surface(kind="cupboard"), "canonical_taxonomy_supported"),
    ],
)
def test_the_api_must_be_there_and_speak_the_known_words(project, surface, check):
    project.surface = surface
    assert set(project.wrong()) == {check}


def test_the_words_of_the_caller_come_before_those_of_the_api(project):
    project.surface = Surface(action="table.guess", kind="cupboard")
    assert project.wrong(surface_actions=["table.read"], surface_resource_types=["run"]) == {}
    both = project.wrong(surface_actions=["b.x", "a.x"], surface_resource_types=["shelf"])
    assert both == {
        "canonical_taxonomy_supported": (
            "Non-canonical actions: a.x, b.x; Non-canonical resource types: shelf"
        )
    }


def test_a_service_outside_regulated_mode_stops_the_start(project):
    project.patch.setenv("PHLO_ENABLED_SERVICES", "pgweb")
    wrong = project.wrong()
    assert set(wrong) == {"unsupported_surfaces_disabled"}
    assert wrong["unsupported_surfaces_disabled"].startswith(
        "Refused services: pgweb (It opens PostgreSQL around phlo's permissions and audit)."
    )


@pytest.mark.parametrize(
    ("action", "kind", "pattern", "fine"),
    [
        ("*", "*", "*:*", True),
        ("infrastructure.start", "infrastructure", "cli:services.start", True),
        ("storage.manage", "storage", "minio:minio", True),
        ("secrets.write", "secrets", "*", True),
        ("*", "*", "*", False),
        ("infrastructure.start", "infrastructure", "*", False),
    ],
)
def test_a_rule_about_commands_does_not_stop_the_start(project, action, kind, pattern, fine):
    about = {"type": kind, "id_pattern": pattern}
    rule = {**RULE, "action": action, "resource": about}
    project.write("access/policies.yaml", {"version": 1, "policies": [rule]})
    assert set(project.wrong()) == (set() if fine else {"backend_sync_status"})
