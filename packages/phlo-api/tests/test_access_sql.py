"""SQL that changes who may do what, on the Query page, in notebooks and for the People page."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities.authorization import ProjectAuthorizationPolicyBackend
from phlo.capabilities.interfaces import AuthenticatedSession, AuthPrincipal, AuthResult
from phlo.capabilities.read_only_query import ReadOnlyQueryRejected
from phlo.identity.authority import IdentityAuthority
from phlo.identity.bridge import ROLE_IN_USE
from phlo.plugins.observatory_settings import InMemorySettingsService
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.files import AccessRefused, plan_access, write_access
from phlo.rbac.statements import read_statements

from phlo_api import access_sql, query_history, sql_access
from phlo_api.api import (
    authentication,
    authorization,
    operation_controls,
    v1_admin_identity,
    v1_notebooks,
    v1_query,
)
from phlo_api.errors import PhloApiError, error_envelope

_ROLES = """\
version: 1
roles: {}
subjects:
  users:
    dev_user: [admin]
    anna: [admin]
    ben: [analyst]
"""
_POLICIES = """\
version: 1
policies:
- {policy_id: admins, effect: allow, principal: {roles: [admin]}, action: '*', resource: {type: '*', id_pattern: '*'}}
- {policy_id: analysts, effect: allow, principal: {roles: [analyst]}, action: table.query, resource: {type: '*', id_pattern: '*'}}
"""


class _Engine:
    sql_dialect = "duckdb"
    display_name = "Example"

    def scope(self, _env, _ref):
        return "lake"


@pytest.fixture
def lake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A project with access files, and a host that writes them as ``phlo authz sql`` does."""
    (tmp_path / "access").mkdir()
    (tmp_path / "access/roles.yaml").write_text(_ROLES)
    (tmp_path / "access/policies.yaml").write_text(_POLICIES)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    backend = ProjectAuthorizationPolicyBackend(RBACConfigLoader(tmp_path))
    backend._rbac = RBACConfigLoader(tmp_path).load()
    backend._stamps = ()
    backend.refresh()
    state = SimpleNamespace(root=tmp_path, backend=backend, jobs=[], who="anna", role=None, why="")

    def actor(_request=None) -> AuthPrincipal:
        attributes = {ROLE_IN_USE: state.role} if state.role else {}
        return AuthPrincipal(
            subject=state.who, principal_type="user", groups=(), attributes=attributes
        )

    def signed_in(_request) -> AuthResult:
        session = AuthenticatedSession(
            principal=actor(), auth_method="bearer_token", provider_name="jwt"
        )
        return AuthResult(authenticated=True, principal=actor(), session=session)

    for module in (authorization, sql_access, v1_query, v1_notebooks, v1_admin_identity):
        monkeypatch.setattr(module, "get_request_principal", actor)
    monkeypatch.setattr(operation_controls, "get_request_principal", actor)
    for module in (access_sql, authorization, sql_access, v1_admin_identity):
        monkeypatch.setattr(module, "get_authorization_backend", lambda: backend)
    monkeypatch.setattr(access_sql, "authenticate_request", signed_in)

    async def ask(auth, kind, details, *, seal):
        assert not seal  # The SQL is in the audit log already.
        assert kind == "access.change"
        state.jobs.append({**details, "asked_by": auth["subject"]})
        return {"id": "1"}

    async def finished(_job_id, **_words):
        try:
            write_access(tmp_path, plan_access(tmp_path, read_statements(state.jobs[-1]["sql"])))
        except AccessRefused as exc:
            return SimpleNamespace(state="failed", said=str(exc))
        return SimpleNamespace(state="done", said=None)

    monkeypatch.setattr(access_sql, "ask_host", ask)
    monkeypatch.setattr(access_sql, "finished_on_host", finished)
    state.request = Request(
        {"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}
    )
    return state


@pytest.fixture
def client(lake, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        v1_query,
        "_workspace",
        lambda *_a, **_k: v1_query.Workspace("example", _Engine(), "lake", "main"),
    )
    monkeypatch.setattr(query_history, "persist_query_execution", lambda _record: None)
    app = FastAPI()
    app.include_router(v1_query.router, prefix="/api/v1")
    app.include_router(v1_admin_identity.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def handle(_request: Request, exc: PhloApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_envelope(exc))

    with TestClient(app) as ready:
        yield ready


def _run(client: TestClient, sql: str, **more) -> dict:
    asked = client.post("/api/v1/queries?env=prod", json={"sql": sql, **more})
    if asked.status_code != 202:
        return {"refused": asked.json()}
    for _ in range(100):
        seen = client.get(f"/api/v1/queries/{asked.json()['id']}?env=prod").json()
        if seen["status"] not in {"queued", "running"}:
            return seen
        time.sleep(0.01)
    raise AssertionError("still running")


def _users(lake) -> dict:
    return RBACConfigLoader(lake.root).load().roles.subjects.users


def test_an_administrator_changes_access_on_the_query_page(client, lake) -> None:
    made = _run(
        client,
        "CREATE ROLE finance; GRANT SELECT ON SCHEMA gold TO ROLE finance;"
        "GRANT ROLE finance TO USER carla",
    )

    assert made["status"] == "completed", made
    assert made["said"].endswith("carla has the role finance now.")
    assert "only that file counts" in made["warning"]
    assert [one["path"] for one in made["access"]["files"]] == [
        "access/roles.yaml",
        "access/policies.yaml",
    ]
    assert lake.jobs[0]["by"] == lake.jobs[0]["asked_by"] == "anna"
    # The rules hold from now on, without a restart.
    assert lake.backend.rbac.assigned_roles("carla", "user") == {"finance"}

    shown = _run(client, "SHOW GRANTS OF ROLE finance")
    assert shown["result"]["rows"] == [{"name": "carla", "kind": "user", "through": "finance"}]
    assert shown["access"] is None


def test_a_column_is_hidden_once_the_engine_can_show_the_mask(client, lake, monkeypatch) -> None:
    (lake.root / "phlo.yaml").write_text("name: shop\n")
    tried = []

    async def run(_self, sql, **_more):
        tried.append(sql)
        if "emial" in sql:
            raise ReadOnlyQueryRejected("There is no column emial.")
        return {"columns": [], "rows": [], "has_more": False}

    monkeypatch.setattr(_Engine, "validate", lambda _self, sql, _scope: sql, raising=False)
    monkeypatch.setattr(_Engine, "run", run, raising=False)
    monkeypatch.setattr(v1_admin_identity, "_first_engine", lambda: (_Engine(), "lake"))
    hide = "ALTER TABLE gold.customers ALTER COLUMN {} SET MASK '***' FOR ROLE analyst"

    refused = _run(client, hide.format("emial"))["refused"]
    assert "There is no column emial." in str(refused)
    assert lake.jobs == []

    made = _run(client, hide.format("email"))
    assert made["said"] == "Role analyst sees '***' for email in gold.customers now."
    assert tried[-1] == (
        "SELECT \"email\" AS as_it_is, ('***') AS as_shown FROM gold.customers LIMIT 1"
    )
    assert _run(client, "SHOW MASKS")["result"]["rows"] == [
        {"table": "gold.customers", "hides": "email", "shows": "'***'", "from": "role analyst"}
    ]

    label = "ALTER TABLE gold.customers ALTER COLUMN {} SET LABEL personal"
    assert "There is no column emial." in str(_run(client, label.format("emial"))["refused"])
    made = _run(client, f"{label.format('phone')}; ALTER LABEL personal HIDE EXCEPT ROLE admin")
    assert made["said"].startswith("phone in gold.customers has the label personal now.")
    assert tried[-1] == 'SELECT "phone" AS as_it_is FROM gold.customers LIMIT 1'
    assert _run(client, "SHOW LABELS")["result"]["rows"] == [
        {
            "table": "gold.customers",
            "column": "phone",
            "label": "personal",
            "made_from": None,
            "hidden_from": "everyone except role admin",
        }
    ]

    def broken() -> None:
        raise ValueError("0: set column_masks and/or row_filter")

    with monkeypatch.context() as patch:
        patch.setattr(access_sql, "project_policies", broken)
        assert "access_policies are invalid: 0: set" in str(_run(client, "SHOW MASKS")["refused"])
    body = {"sql": hide.format("emial"), "check": True}
    assert "no column emial" in client.post("/api/v1/admin/access", json=body).text
    lake.who = "ben"
    assert "Only an administrator" in str(_run(client, "SHOW MASKS")["refused"])
    denied = str(_run(client, "SHOW PERSONAL DATA")["refused"])
    assert "Only someone who may see who has access" in denied


def test_others_see_only_their_own_access_and_change_none(client, lake) -> None:
    lake.who = "ben"
    mine = _run(client, "SHOW GRANTS")
    assert mine["result"]["rows"] == [
        {"privilege": "SELECT", "on": "*", "role": "analyst", "rule": "analysts"}
    ]
    assert _run(client, "SHOW GRANTS TO USER ben")["result"]["rows"] == mine["result"]["rows"]
    assert [row["name"] for row in _run(client, "SHOW ROLES")["result"]["rows"]] == ["analyst"]
    for sql in ("SHOW USERS", "SHOW GRANTS TO USER anna", "GRANT ROLE admin TO USER ben"):
        assert "administrator" in str(_run(client, sql)["refused"]), sql
    assert lake.jobs == []


def test_an_administrator_who_works_in_another_role_changes_nothing(client, lake) -> None:
    lake.role = "analyst"
    assert "USE ROLE ALL ends that" in str(_run(client, "DROP USER ben")["refused"])


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("REVOKE ROLE admin FROM USER anna", "You would not be an administrator"),
        ("GRANT ROLE nothing TO USER ben", "There is no role nothing"),
        ("GRANT INSERT ON a.b TO ROLE analyst", "Write WRITE"),
        ("SHOW USERS; DROP USER ben", "Run SHOW by itself"),
        ("USE ROLE analyst; DROP USER ben", "Run USE ROLE by itself"),
    ],
)
def test_what_cannot_be_is_said_before_the_host_is_asked(client, lake, sql, said) -> None:
    assert said in str(_run(client, sql)["refused"])
    assert lake.jobs == []


def test_a_caller_that_only_reads_cannot_change_access(client, lake) -> None:
    assert "only to read" in str(_run(client, "DROP USER ben", read_only=True)["refused"])
    assert _run(client, "SHOW USERS", read_only=True)["status"] == "completed"


def test_the_host_has_the_last_word(client, lake, monkeypatch) -> None:
    async def busy(_job_id, **_words):
        return SimpleNamespace(state="failed", said="access/roles.yaml was edited in the meantime")

    monkeypatch.setattr(access_sql, "finished_on_host", busy)
    made = _run(client, "DROP USER ben")
    assert (made["status"], made["error"]) == (
        "failed",
        "access/roles.yaml was edited in the meantime",
    )


def test_without_sign_in_whoever_is_there_may_change_access(client, lake, monkeypatch) -> None:
    lake.who = "dev_user"
    assert _run(client, "DROP USER ben")["status"] == "completed"
    assert "ben" not in _users(lake)
    monkeypatch.setattr(access_sql, "needs_second_factor", lambda: True)
    assert "second factor" in str(_run(client, "DROP USER anna")["refused"])


def test_regulated_mode_keeps_a_signature_with_the_reason(client, lake, monkeypatch) -> None:
    authority = IdentityAuthority(InMemorySettingsService())
    monkeypatch.setattr("phlo.identity.authority.IdentityAuthority", lambda: authority)
    monkeypatch.setattr(access_sql, "is_regulated", lambda: True)
    assert "-- why:" in str(_run(client, "DROP USER ben")["refused"])

    assert _run(client, "-- why: he left\nDROP USER ben")["status"] == "completed"

    [signature] = authority.signatures("anna")
    assert signature.record.justification == lake.jobs[0]["why"] == "he left"
    assert signature.consumed_at is not None


def test_the_people_page_looks_first_and_then_changes(client, lake) -> None:
    body = {"sql": "GRANT ROLE viewer TO USER ben", "reason": "Asked", "check": True}
    seen = client.post("/api/v1/admin/access", json=body).json()
    assert seen["did"] == ["ben has the role viewer now."]
    assert "viewer" in seen["files"][0]["after"]
    assert _users(lake)["ben"] == ["analyst"]

    assert client.post("/api/v1/admin/access", json={**body, "check": False}).status_code == 200
    assert _users(lake)["ben"] == ["analyst", "viewer"]
    assert lake.jobs[0]["why"] == "Asked"
    assert client.post("/api/v1/admin/access", json={"sql": "SHOW USERS"}).status_code == 422
    assert client.post("/api/v1/admin/access", json={"sql": "SELECT 1"}).status_code == 422


def test_a_program_gets_a_token_and_its_roles_are_in_the_file(client, lake, monkeypatch) -> None:
    authority = IdentityAuthority(InMemorySettingsService())
    monkeypatch.setattr(v1_admin_identity, "_authority", lambda: authority)
    asked = {"name": "report", "roles": ["viewer"]}
    keyed = {"Idempotency-Key": "one"}
    made = client.post("/api/v1/admin/service-accounts", json=asked, headers=keyed)
    assert made.status_code == 201, made.text
    account = made.json()["account"]
    assert account["roles"] == ["viewer"]
    services = RBACConfigLoader(lake.root).load().roles.subjects.services
    assert services == {account["subject"]: ["viewer"]}
    assert authority.authenticate_service_token(made.json()["token"])

    refused = client.post(
        "/api/v1/admin/service-accounts",
        json={**asked, "roles": ["nothing"]},
        headers={"Idempotency-Key": "two"},
    )
    assert refused.status_code == 422
    assert len(authority.service_accounts()) == 1

    async def fails(_work: object) -> None:
        raise OSError("The disk is full.")

    with monkeypatch.context() as broken:
        broken.setattr(v1_admin_identity, "make_access_change", fails)
        again = {"json": asked, "headers": {"Idempotency-Key": "three"}}
        with pytest.raises(OSError):
            client.post("/api/v1/admin/service-accounts", **again)
    assert len(authority.service_accounts()) == 1
    assert client.post("/api/v1/admin/service-accounts", **again).status_code == 201

    gone = client.delete(
        f"/api/v1/admin/service-accounts/{account['subject']}", headers={"Expected-Version": "1"}
    )
    assert gone.status_code == 200, gone.text
    assert account["subject"] not in RBACConfigLoader(lake.root).load().roles.subjects.services
    assert authority.authenticate_service_token(made.json()["token"]) is None


@pytest.mark.parametrize(
    ("who", "asks", "expected"),
    [
        ("anna", False, "possible"),
        ("anna", True, "second_factor"),
        ("ben", False, "not_allowed"),
        ("dev_user", False, "no_sign_in"),
    ],
)
def test_the_roles_say_whether_access_can_be_changed(
    client, lake, monkeypatch, who, asks, expected
) -> None:
    monkeypatch.setattr("phlo.compliance.signatures.step_up.needs_second_factor", lambda: asks)
    monkeypatch.setattr(access_sql, "needs_second_factor", lambda: asks)
    lake.who = who
    catalog = client.get("/api/v1/admin/roles").json()
    assert catalog["changes"] == expected
    assert catalog["programs"] is False
    assert catalog["sign_in_page"] is True


def test_notebook_sql_changes_access_too_but_not_on_a_schedule(lake, monkeypatch) -> None:
    monkeypatch.setattr(v1_notebooks, "notebook_budget", lambda _deployment: None)

    def run(sql: str, request: Request | None) -> dict:
        async def go() -> dict:
            rows = v1_notebooks.sql_rows(None, sql_access.access_of(lake.request, "prod"), request)
            return await rows("prod", sql, lambda: False)

        return asyncio.run(go())

    assert run("DROP USER ben", lake.request)["said"] == "Removed ben."
    assert run("SHOW USERS", lake.request)["rows"][0]["name"] == "anna"
    with pytest.raises(ValueError, match="scheduled run"):
        run("DROP USER anna", None)


def test_real_routes_use_the_same_principal() -> None:
    # The fixture replaces these names one by one, so they have to be the ones in use.
    assert authentication.get_request_principal is authorization.get_request_principal
