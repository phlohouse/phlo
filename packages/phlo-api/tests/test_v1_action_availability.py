"""Operation availability reflects manifest policy and local gates, never grants mutations."""

import json
from dataclasses import replace

import pytest
import security_test_support
from fastapi import HTTPException
from fastapi.testclient import TestClient
from made_up_branches import MadeUpBranches
from phlo.capabilities import AuthorizationDecision
from phlo.capabilities.interfaces import AuthenticatedSession, AuthPrincipal, AuthResult
from phlo.exceptions import PhloConfigError
from security_test_support import authenticated_client

from phlo_api import table_branches
from phlo_api.api import v1_action_availability as availability
from phlo_api.api import v1_query
from phlo_api.main import app
from phlo_api.observatory_api import observatory_pipeline_wizard
from phlo_api.trino_read_only import TrinoReadOnlyQuery


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps(
            {
                "prod": {"dagster_location": "prod", "nessie_ref": "release"},
                "staging": {"dagster_location": "staging", "nessie_ref": "review"},
            }
        ),
    )
    monkeypatch.setenv(
        "PHLO_V1_PREVIEW_CATALOGS",
        json.dumps(
            {
                "prod": {"catalog": "preview_prod", "nessie_ref": "release"},
                "staging": {"catalog": "preview_staging", "nessie_ref": "review"},
            }
        ),
    )
    for name in (
        "PHLO_V1_QUERY_SINGLE_REPLICA",
        "PHLO_V1_QUERY_SINGLE_PROCESS",
        "PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
        "PHLO_V1_ACTIONS_SINGLE_REPLICA",
        "PHLO_V1_ACTIONS_SINGLE_PROCESS",
        "PHLO_V1_ACTIONS_REF_TAG_CONTRACT",
    ):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD", "test-secret")
    monkeypatch.setenv("PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING", "other-secret")
    monkeypatch.setenv("PHLO_V1_PREVIEW_TRINO_URL", "https://preview:8443")
    # The selected engine is Trino, whatever other engine plugins this test run has installed.
    monkeypatch.setattr(
        v1_query, "resolve_read_only_query", lambda: ("trino", TrinoReadOnlyQuery())
    )


@pytest.mark.parametrize(
    "role,can_query,can_write",
    [("viewer", False, False), ("analyst", True, False), ("operator", True, True)],
)
def test_availability_distinguishes_read_query_and_write_policy(
    configured, role, can_query, can_write
):
    response = authenticated_client(role).get("/api/v1/action-availability?env=prod")
    assert response.status_code == 200, response.text
    actions = response.json()["actions"]
    assert actions["v1_query_submit"]["allowed"] is can_query
    assert actions["v1_saved_query_create"]["allowed"] is can_write
    assert actions["v1_metric_model_create"]["allowed"] is can_write
    assert actions["v1_data_product_create"]["allowed"] is can_write
    assert actions["v1_report_save"]["allowed"] is can_write
    for kind in ("metric_model", "data_product"):
        assert actions[f"v1_{kind}_export"]["allowed"] is True
        assert actions[f"v1_{kind}_archive"]["allowed"] is can_write
        assert actions[f"v1_{kind}_restore"]["allowed"] is can_write
        assert actions[f"v1_{kind}_reclaim"]["allowed"] is can_write
    assert actions["v1_branch_create"]["allowed"] is can_write
    assert actions["v1_job_launch"]["allowed"] is False
    assert all(item["reason"] for item in actions.values() if not item["allowed"])
    assert "test-secret" not in response.text


def test_who_may_only_query_saves_for_themselves_and_not_for_the_workspace(configured, monkeypatch):
    client = authenticated_client("analyst")

    def save(scope):
        return client.post(
            "/api/v1/queries/saved?env=prod",
            headers={"Idempotency-Key": scope},
            json={"env": "prod", "name": "Orders", "sql": "SELECT 1", "scope": scope},
        )

    # The token of this client names its scopes, and writing is not one of them.
    assert save("user").status_code == 403
    # Who signs in on the page has a session without scopes.
    monkeypatch.setattr("phlo_api.security_manifest.token_withholds", lambda *_: False)
    own = save("user")
    assert own.status_code == 201, own.text
    assert save("workspace").status_code == 403
    page = client.get("/api/v1/queries/saved?env=prod").json()
    assert (page["can_share"], [item["scope"] for item in page["items"]]) == (False, ["user"])
    gone = client.request(
        "DELETE",
        f"/api/v1/queries/saved/{own.json()['id']}?env=prod",
        headers={"Idempotency-Key": "gone"},
        json={"env": "prod", "expected_version": 1},
    )
    assert gone.status_code == 204


@pytest.mark.parametrize(
    ("asks", "who", "allowed", "says"),
    [
        (True, "user", False, "second factor"),
        (False, "user", True, None),
        (False, "service", False, "Only a person"),
    ],
)
def test_signing_says_what_someone_needs(configured, monkeypatch, asks, who, allowed, says):
    monkeypatch.setattr("phlo.compliance.signatures.step_up.needs_second_factor", lambda: asks)
    person = AuthPrincipal(subject="maya", principal_type=who)
    session = AuthenticatedSession(
        principal=person, auth_method="bearer_token", provider_name="jwt"
    )
    monkeypatch.setattr(
        availability,
        "authenticate_request",
        lambda _request: AuthResult(authenticated=True, principal=person, session=session),
    )
    response = authenticated_client("admin").get("/api/v1/action-availability?env=prod")
    signing = response.json()["actions"]["v1_signature_create"]
    assert signing["allowed"] is allowed
    assert says is None or says in signing["reason"]


def test_staging_actions_follow_the_role(configured, monkeypatch):
    able = replace(MadeUpBranches(), actions=frozenset({"move"}))
    monkeypatch.setattr(table_branches, "project_branches", lambda: able)
    for role, allowed in (("viewer", False), ("operator", True)):
        response = authenticated_client(role).get("/api/v1/action-availability?env=staging")
        actions = response.json()["actions"]
        assert actions["v1_staging_checks"]["allowed"] is allowed
        assert actions["v1_staging_resync"]["allowed"] is allowed


def _no_orchestrator_launcher(*_args, **_kwargs):
    raise PhloConfigError("no orchestrator_launcher provider; install phlo-api[dagster]")


def test_branch_actions_follow_what_keeps_the_branches(configured, monkeypatch):
    def actions():
        response = authenticated_client("operator").get("/api/v1/action-availability?env=prod")
        return response.json()["actions"]

    monkeypatch.setattr(table_branches, "project_branches", MadeUpBranches)
    offered = actions()
    assert offered["v1_branch_create"]["allowed"] is True
    assert offered["v1_branch_rebase"]["allowed"] is False
    assert offered["v1_branch_rebase"]["reason"] == "Orchard cannot do this with a branch."
    assert offered["v1_staging_checks"]["allowed"] is True
    assert offered["v1_staging_resync"]["reason"] == "Orchard cannot do this with a branch."

    monkeypatch.setattr(table_branches, "project_branches", lambda: None)
    for name in ("v1_branch_create", "v1_staging_checks"):
        refused = actions()[name]
        assert refused["allowed"] is False
        assert "no branches" in refused["reason"]


def test_availability_rechecks_configuration_and_never_overrides_mutation_policy(
    configured, monkeypatch
):
    client = authenticated_client("operator")
    path = "/api/v1/action-availability?env=prod&job_id=ingest&run_id=run-1&branch_name=prod-review"
    first = client.get(path)
    assert first.status_code == 200, first.text
    assert first.json()["actions"]["v1_job_launch"]["allowed"] is True
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "0")
    monkeypatch.setenv("PHLO_V1_ACTIONS_REF_TAG_CONTRACT", "0")
    actions = client.get(path).json()["actions"]
    assert actions["v1_query_submit"]["allowed"] is False
    assert "one explicitly asserted API process" in actions["v1_query_submit"]["reason"]
    assert actions["v1_job_launch"]["allowed"] is False
    assert actions["v1_branch_create"]["allowed"] is False
    assert actions["v1_metric_model_create"]["allowed"] is True
    viewer = authenticated_client("viewer")
    assert viewer.post("/api/v1/metric-models?env=prod", json={}).status_code == 403
    assert TestClient(app).get("/api/v1/action-availability?env=prod").status_code == 401
    assert client.get("/api/v1/action-availability?env=unknown").status_code == 422
    assert client.get("/api/v1/action-availability?env=prod&env=staging").status_code == 422


def test_contextual_availability_uses_exact_manifest_resource_and_environment(
    configured, monkeypatch
):
    default_backend = security_test_support._backend

    class ScopedPolicy:
        def explain_decision(self, principal, action, resource, context=None):
            if action == "run.manage" and resource.resource_id != "env=prod|job_id=permitted":
                return AuthorizationDecision(allowed=False, reason_code="denied")
            return default_backend().explain_decision(principal, action, resource, context)

    monkeypatch.setattr(security_test_support, "_backend", ScopedPolicy)
    client = authenticated_client("operator")
    allowed = client.get("/api/v1/action-availability?env=prod&job_id=permitted").json()["actions"]
    denied = client.get("/api/v1/action-availability?env=prod&job_id=other").json()["actions"]
    other_env = client.get("/api/v1/action-availability?env=staging&job_id=permitted").json()[
        "actions"
    ]
    assert allowed["v1_job_launch"]["allowed"] is True
    assert denied["v1_job_launch"]["allowed"] is False
    assert other_env["v1_job_launch"]["allowed"] is False


def test_availability_fails_closed_without_exposing_backend_errors(configured, monkeypatch):
    async def unavailable(*args):
        raise HTTPException(503, "private backend detail")

    monkeypatch.setattr(availability, "may_http_operation", unavailable)
    response = authenticated_client("operator").get("/api/v1/action-availability?env=prod")
    assert response.status_code == 200
    assert all(not item["allowed"] for item in response.json()["actions"].values())
    assert "private backend detail" not in response.text


def test_csv_preflights_require_the_candidate_runtime(configured, monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_CATALOG", "iceberg")
    client = authenticated_client("operator")
    path = "/api/v1/action-availability?env=prod"
    actions = client.get(path).json()["actions"]
    assert actions["v1_csv_candidate_load"]["allowed"] is False
    assert actions["v1_csv_upload"]["allowed"] is True
    # Whoever may upload a file may also put it away. Loading it takes asset.manage.
    assert actions["v1_csv_upload_archive"]["allowed"] is True
    assert actions["v1_csv_upload_reclaim"]["allowed"] is True
    assert actions["v1_csv_candidate_reconcile"]["allowed"] is False
    catalog = tmp_path / ".phlo/trino/catalog/iceberg.properties"
    catalog.parent.mkdir(parents=True)
    catalog.write_text("connector.name=iceberg\niceberg.catalog.type=rest\n")
    actions = client.get(path).json()["actions"]
    assert actions["v1_csv_candidate_load"]["allowed"] is True
    assert actions["v1_csv_candidate_reconcile"]["allowed"] is False
    with monkeypatch.context() as multiple_processes:
        multiple_processes.setenv("PHLO_V1_ACTIONS_SINGLE_PROCESS", "0")
        actions = client.get(path).json()["actions"]
    with monkeypatch.context() as asset_manager:
        asset_manager.setitem(
            security_test_support._ACTIONS_BY_PRINCIPAL,
            "operator",
            security_test_support._ACTIONS_BY_PRINCIPAL["operator"] | {"asset.manage"},
        )
        actions = client.get(path).json()["actions"]
        assert actions["v1_csv_upload_archive"]["allowed"] is True
        assert actions["v1_csv_upload_reclaim"]["allowed"] is True
        assert actions["v1_csv_candidate_reconcile"]["allowed"] is True
    with monkeypatch.context() as missing_dagster:
        missing_dagster.setattr(
            "phlo_api.observatory_api.dagster.require_capability",
            _no_orchestrator_launcher,
        )
        actions = client.get(path).json()["actions"]
        assert actions["v1_csv_candidate_load"]["allowed"] is False
        assert "phlo-api[dagster]" in actions["v1_csv_candidate_load"]["reason"]
        assert actions["v1_csv_destination"]["allowed"] is True
    actions = client.get(path).json()["actions"]
    assert actions["v1_csv_candidate_load"]["allowed"] is True
    catalog.write_text(catalog.read_text() + "iceberg.security=READ_ONLY\n")
    assert client.get(path).json()["actions"]["v1_csv_candidate_load"]["allowed"] is False


def test_csv_actions_need_an_installed_upload_source_not_a_named_package(configured, monkeypatch):
    path = "/api/v1/action-availability?env=prod"
    client = authenticated_client("operator")
    assert client.get(path).json()["actions"]["v1_csv_upload"]["allowed"] is True

    monkeypatch.setattr(observatory_pipeline_wizard, "list_pipeline_wizard_contributions", list)
    action = client.get(path).json()["actions"]["v1_csv_upload"]

    assert action["allowed"] is False
    assert "No installed ingestion package can load CSV uploads" in action["reason"]


def test_one_page_looks_up_the_upload_source_once(configured, monkeypatch):
    # Each lookup rediscovers every capability provider; one page asks it for
    # every CSV operation.
    path = "/api/v1/action-availability?env=prod"
    client = authenticated_client("operator")
    calls: list[int] = []

    def counted():
        calls.append(1)
        return {"id": "csv", "flow": "file-upload", "provider": "dlt"}

    monkeypatch.setattr(availability, "file_upload_source_kind", counted)
    actions = client.get(path).json()["actions"]

    assert calls == [1]
    assert actions["v1_csv_upload"]["allowed"] is True


def test_a_failed_upload_source_lookup_is_replayed_to_every_csv_action(configured, monkeypatch):
    path = "/api/v1/action-availability?env=prod"
    client = authenticated_client("operator")
    calls: list[int] = []

    def broken():
        calls.append(1)
        raise ImportError("upload package missing")

    monkeypatch.setattr(availability, "file_upload_source_kind", broken)
    actions = client.get(path).json()["actions"]

    assert calls == [1]
    csv_actions = sorted(availability._CSV)
    assert len(csv_actions) > 1
    assert all(actions[name]["allowed"] is False for name in csv_actions)


def test_the_query_settings_are_checked_once_for_all_operations(configured, monkeypatch):
    checked = []
    check = availability._workspace
    monkeypatch.setattr(
        availability, "_workspace", lambda *args: (checked.append(1), check(*args))[1]
    )
    response = authenticated_client("operator").get("/api/v1/action-availability?env=prod")
    assert response.status_code == 200, response.text
    assert list(response.json()["actions"]) == sorted(response.json()["actions"])
    assert len(checked) == 1


@pytest.mark.parametrize("role,can_pause", [("viewer", False), ("operator", True)])
def test_whoever_sees_a_problem_may_help_with_it(configured, role, can_pause):
    actions = (
        authenticated_client(role).get("/api/v1/action-availability?env=prod").json()["actions"]
    )
    for what in ("take", "note", "check", "solve", "reopen", "report"):
        assert actions[f"v1_problem_{what}"] == {"allowed": True, "reason": None}
    for what in ("pause", "start"):
        assert actions[f"v1_problem_{what}"]["allowed"] is can_pause
