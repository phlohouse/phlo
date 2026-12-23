"""Tests for the agent-facing authoring API routes.

Exercises template creation, listing, validation scoping, and project-write
authorization against fake workflow scaffolds.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from phlo.workflow_authoring import WorkflowAuthoringError
from phlo.workflow_validation import WorkflowCheck
from security_test_support import authenticated_client

from phlo_api.main import app


@dataclass(frozen=True)
class _FakeWorkflowResult:
    workflow_type: str
    provider: str
    domain: str
    table: str
    files: list[str]
    next_steps: list[str]
    metadata: dict[str, object] | None = None


def test_authoring_routes_create_and_list_templates(monkeypatch, tmp_path) -> None:
    from phlo_api.api import authoring

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )

    def fake_create_workflow_with_provider(**kwargs):  # noqa: ANN003, ANN202
        return _FakeWorkflowResult(
            workflow_type=kwargs["workflow_type"],
            provider=kwargs["provider"] or "fake",
            domain=kwargs["domain"],
            table=kwargs["table"],
            files=["workflows/ingestion/demo/orders.py"],
            next_steps=["phlo materialize dlt_orders"],
            metadata={},
        )

    monkeypatch.setattr(
        authoring, "create_workflow_with_provider", fake_create_workflow_with_provider
    )

    client = authenticated_client("operator")
    headers = {"Authorization": "Bearer project-token"}
    created = client.post(
        "/api/v1/authoring/workflows",
        json={"domain": "demo", "table": "orders", "unique_key": "id"},
        headers=headers,
    )
    templates = client.get("/api/v1/authoring/templates")

    assert created.status_code == 200
    assert created.json()["provider"] == "fake"
    assert created.json()["files"] == ["workflows/ingestion/demo/orders.py"]
    assert templates.status_code == 200
    assert any(item["name"] == "csv-batch" for item in templates.json()["items"])


@pytest.mark.parametrize("authoring_base", ["/api/v1/authoring"])
def test_authoring_create_workflow_returns_conflict_for_existing_files(
    monkeypatch, tmp_path, authoring_base
) -> None:
    from phlo_api.api import authoring

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )

    def fake_create_workflow_with_provider(**kwargs):  # noqa: ANN003, ANN202
        raise FileExistsError("Files already exist:\n  - workflows/ingestion/demo/orders.py")

    monkeypatch.setattr(
        authoring, "create_workflow_with_provider", fake_create_workflow_with_provider
    )

    response = authenticated_client("operator").post(
        f"{authoring_base}/workflows",
        json={"domain": "demo", "table": "orders", "unique_key": "id"},
        headers={"Authorization": "Bearer project-token"},
    )

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "workflow_already_exists",
        "message": "Files already exist:\n  - workflows/ingestion/demo/orders.py",
        "details": {"target": "demo/orders"},
    }
    audit_path = tmp_path / ".phlo" / "audit" / "operations.jsonl"
    assert "workflow_already_exists" in audit_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("refusal", "status"),
    [
        (FileExistsError("Files already exist"), 409),
        (WorkflowAuthoringError("Choose one with --provider"), 422),
    ],
)
def test_a_refused_workflow_can_be_created_by_the_next_attempt(
    monkeypatch, tmp_path, refusal, status
) -> None:
    from phlo_api.api import authoring

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )
    outcomes: list[object] = [
        refusal,
        _FakeWorkflowResult("ingestion", "dlt", "demo", "orders", ["orders.py"], []),
    ]

    def provider(**_kwargs):  # noqa: ANN003, ANN202
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(authoring, "create_workflow_with_provider", provider)
    client = authenticated_client("operator")

    def create():  # noqa: ANN202
        return client.post(
            "/api/v1/authoring/workflows",
            json={"domain": "demo", "table": "orders", "unique_key": "id"},
            headers={"Authorization": "Bearer project-token"},
        )

    assert create().status_code == status
    assert create().json()["files"] == ["orders.py"]


def test_authoring_create_workflow_uses_project_root_and_provider(monkeypatch, tmp_path) -> None:
    from phlo_api.api import authoring

    service_cwd = tmp_path / "service-cwd"
    service_cwd.mkdir()
    monkeypatch.chdir(service_cwd)
    project_root = tmp_path / "project"
    project_root.mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_root))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )
    captured: dict[str, object] = {}

    def fake_create_workflow_with_provider(**kwargs):  # noqa: ANN003, ANN202
        captured.update(kwargs)
        return _FakeWorkflowResult(
            workflow_type=kwargs["workflow_type"],
            provider=kwargs["provider"],
            domain=kwargs["domain"],
            table=kwargs["table"],
            files=["workflows/ingestion/demo/orders.py"],
            next_steps=[],
            metadata={},
        )

    monkeypatch.setattr(
        authoring, "create_workflow_with_provider", fake_create_workflow_with_provider
    )

    response = authenticated_client("operator").post(
        "/api/v1/authoring/workflows",
        json={"provider": "sling", "domain": "demo", "table": "orders", "unique_key": "id"},
        headers={"Authorization": "Bearer project-token"},
    )

    assert response.status_code == 200
    assert captured["project_root"] == project_root
    assert captured["provider"] == "sling"
    assert response.json()["provider"] == "sling"


@pytest.mark.parametrize("authoring_base", ["/api/v1/authoring"])
def test_authoring_unknown_effect_blocks_unkeyed_retry(
    monkeypatch, tmp_path, authoring_base
) -> None:
    from phlo_api.api import authoring

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    effect = tmp_path / "provider-effects.txt"

    def lose_response(**kwargs: object) -> None:
        with effect.open("a", encoding="utf-8") as handle:
            handle.write("created\n")
        raise HTTPException(504, "Provider response lost after creating files")

    monkeypatch.setattr(authoring, "create_workflow_with_provider", lose_response)
    client = authenticated_client("operator")
    payload = {"domain": "demo", "table": "orders", "unique_key": "id"}
    assert client.post(f"{authoring_base}/workflows", json=payload).status_code == 504
    retry = client.post(f"{authoring_base}/workflows", json=payload)
    assert retry.status_code == 409
    assert retry.json()["error"]["code"] == "operation_unknown"
    assert effect.read_text(encoding="utf-8") == "created\n"


@pytest.mark.parametrize("authoring_base", ["/api/v1/authoring"])
def test_authoring_write_routes_require_project_write_scope(
    monkeypatch, tmp_path, authoring_base
) -> None:
    from phlo_api.api import authoring

    monkeypatch.setattr("phlo_api.api.operation_controls.requires_http_authorization", lambda: True)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"read-token":{"subject":"reader","scopes":["lakehouse:read"]},'
        '"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )
    workflow_file = tmp_path / "workflow.py"
    workflow_file.write_text("# workflow\n", encoding="utf-8")
    monkeypatch.setattr(authoring, "check_workflow_file", lambda path: WorkflowCheck(path, (), ()))

    client = authenticated_client("operator")
    missing = TestClient(app).post(
        f"{authoring_base}/workflows/validate", json={"workflow_path": str(workflow_file)}
    )
    forbidden = client.post(
        f"{authoring_base}/workflows/validate",
        json={"workflow_path": str(workflow_file)},
        headers={
            "Authorization": "Bearer read-token",
            "X-Test-Principal": "viewer",
        },
    )
    allowed = client.post(
        f"{authoring_base}/workflows/validate",
        json={"workflow_path": str(workflow_file)},
        headers={"Authorization": "Bearer project-token"},
    )

    assert missing.status_code == 401
    assert forbidden.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json()["valid"] is True
    audit_path = tmp_path / ".phlo" / "audit" / "operations.jsonl"
    assert "validate_workflow" in audit_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("authoring_base", ["/api/v1/authoring"])
def test_authoring_validation_rejects_paths_outside_project(
    monkeypatch, tmp_path, authoring_base
) -> None:
    from phlo_api.api import authoring

    project_root = tmp_path / "project"
    outside_file = tmp_path / "outside.py"
    project_root.mkdir()
    outside_file.write_text("# not in project\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_root))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"agent","scopes":["project:write"]}}',
    )
    monkeypatch.setattr(authoring, "check_workflow_file", lambda path: WorkflowCheck(path, (), ()))

    response = authenticated_client("operator").post(
        f"{authoring_base}/workflows/validate",
        json={"workflow_path": str(outside_file)},
        headers={"Authorization": "Bearer project-token"},
    )

    assert response.status_code == 200
    assert response.json()["valid"] is False
    assert "path_outside_project" in response.json()["errors"][0]


def test_authoring_doctor_route_returns_json(monkeypatch) -> None:
    from phlo_api.api import authoring

    monkeypatch.setattr(authoring, "_run_diagnostics_quietly", lambda verbose=False: [])

    response = authenticated_client("operator").get("/api/v1/authoring/doctor")

    assert response.status_code == 200
    assert response.json() == {"checks": [], "summary": {"fail": 0, "ok": 0, "skip": 0, "warn": 0}}


def test_authoring_doctor_uses_configured_project_root(monkeypatch, tmp_path) -> None:
    from phlo.cli.commands.doctor import DiagnosticResult, DiagnosticStatus

    from phlo_api.api import authoring

    service_cwd = tmp_path / "service-cwd"
    project_root = tmp_path / "project"
    service_cwd.mkdir()
    project_root.mkdir()
    monkeypatch.chdir(service_cwd)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_root))
    captured: dict[str, object] = {}

    def fake_run_diagnostics_quietly(verbose=False):  # noqa: ANN001, ANN202
        captured["cwd"] = Path.cwd()
        captured["verbose"] = verbose
        return [
            DiagnosticResult(
                "project.config",
                "Project",
                DiagnosticStatus.OK,
                "phlo.yaml parsed",
            )
        ]

    monkeypatch.setattr(authoring, "_run_diagnostics_quietly", fake_run_diagnostics_quietly)

    response = authenticated_client("operator").get("/api/v1/authoring/doctor?verbose=true")

    assert response.status_code == 200
    assert captured == {"cwd": project_root, "verbose": True}
    assert Path.cwd() == service_cwd
    assert response.json()["checks"][0]["message"] == "phlo.yaml parsed"


def test_source_kinds_route_lists_installed_ingestion_packages() -> None:
    """The workspace installs phlo-dlt and phlo-sling, so both declare their kinds."""
    response = authenticated_client("operator").get("/api/v1/authoring/source-kinds")

    assert response.status_code == 200, response.text
    kinds = {item["id"]: item for item in response.json()["items"]}
    assert kinds["dlt.reviewed-csv-upload"]["flow"] == "file-upload"
    assert kinds["dlt.rest-api-source"]["provider"] == "dlt"
    assert kinds["sling.replication-source"]["provider"] == "sling"
