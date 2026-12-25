"""Which tables SQL may read, and working in one role."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid
from phlo.identity.bridge import RoleNotHeldError
from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig
from phlo.sql_changes import tables_read

from phlo_api import security_manifest, sql_access
from phlo_api.api import authentication, authorization, v1
from phlo_api.main import app
from phlo_api.sql_access import QueryDeniedError
from phlo_api.sql_statements import StatementInvalid, UseRole, use_role

QUERY = "dataset.query"


def _tables(sql: str, dialect: str = "duckdb") -> set[str]:
    return tables_read(sql, dialect=dialect, catalog="lake")


@pytest.mark.parametrize(
    ("sql", "tables"),
    [
        ("SELECT 1", set()),
        ("SELECT * FROM orders", {"main.orders"}),
        ("SELECT * FROM Gold.Orders", {"gold.orders"}),
        ("SELECT * FROM lake.gold.orders", {"gold.orders"}),
        ("SELECT * FROM lake.orders", {"main.orders"}),
        (
            "SELECT * FROM a.b JOIN c.d USING (x) WHERE x IN (SELECT x FROM e.f)",
            {"a.b", "c.d", "e.f"},
        ),
        ("WITH t AS (SELECT * FROM gold.orders) SELECT * FROM t", {"gold.orders"}),
        # A table behind a WITH of the same name is still the table.
        ("WITH pay AS (SELECT * FROM pay) SELECT * FROM pay", {"main.pay"}),
        ("WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a, b", {"main.b"}),
        ("WITH a AS (SELECT 1), b AS (SELECT * FROM a) SELECT * FROM b", set()),
        ("WITH RECURSIVE n AS (SELECT 1 x UNION ALL SELECT x + 1 FROM n) SELECT * FROM n", set()),
        ("SELECT * FROM (WITH t AS (SELECT 1) SELECT * FROM t) q, t", {"main.t"}),
    ],
)
def test_tables_that_a_query_reads(sql, tables):
    assert _tables(sql) == tables


def test_trino_names_need_a_schema_and_show_the_table_behind_its_history():
    assert _tables('SELECT * FROM lake.gold."orders$snapshots"', "trino") == {"gold.orders"}
    assert _tables("SELECT * FROM orders", "trino") == {".orders"}


def test_a_table_function_is_not_a_table():
    with pytest.raises(ReadOnlyQueryInvalid):
        _tables("SELECT * FROM read_text('/etc/passwd')")


@pytest.mark.parametrize(
    ("dialect", "sql"),
    [
        ("duckdb", "SELECT * FROM raw.a, LATERAL query('SELECT * FROM hr.pay') t"),
        (
            "duckdb",
            "WITH x AS (SELECT * FROM raw.a, LATERAL query_table('hr.pay')) SELECT 1 FROM x",
        ),
        ("duckdb", "WITH query AS (SELECT 1) SELECT * FROM query('SELECT * FROM hr.pay')"),
        ("trino", "SELECT * FROM TABLE(system.query(query => 'SELECT * FROM hr.pay'))"),
        ("clickhouse", "SELECT * FROM raw.a WHERE id IN (SELECT id FROM merge('hr', '.*'))"),
        ("clickhouse", "SELECT dictGet(name, 'pay', 1) FROM raw.a"),
        ("snowflake", "SELECT * FROM TABLE(RESULT_SCAN('x'))"),
        ("snowflake", "SELECT * FROM IDENTIFIER('hr.pay')"),
        ("bigquery", "SELECT * FROM EXTERNAL_QUERY('c', 'SELECT 1')"),
        ("databricks", "SELECT * FROM IDENTIFIER('hr.pay')"),
    ],
)
def test_a_function_that_could_read_any_table_is_refused(dialect, sql):
    with pytest.raises(ReadOnlyQueryInvalid):
        _tables(sql, dialect)


@pytest.mark.parametrize(
    ("sql", "tables"),
    [
        ("SELECT * FROM raw.a WHERE id IN hr.pay", {"raw.a", "hr.pay"}),
        ("SELECT * FROM raw.a WHERE id NOT IN (hr.pay)", {"raw.a", "hr.pay"}),
        ("WITH s AS (SELECT 1) SELECT * FROM raw.a WHERE id IN s", {"raw.a"}),
        ("SELECT joinGet('hr.pay', 'x', id) FROM raw.a", {"raw.a", "hr.pay"}),
        ("SELECT * FROM raw.a FINAL ARRAY JOIN tags", {"raw.a"}),
        # ClickHouse tells V from v.
        ("WITH V AS (SELECT 1) SELECT * FROM v", {"lake.v"}),
        # A bare name is in the project's database, and `default` is another one.
        ("SELECT * FROM orders JOIN lake.pay USING (id)", {"lake.orders", "lake.pay"}),
        ("SELECT * FROM default.orders", {"default.orders"}),
    ],
)
def test_clickhouse_names_tables_in_other_places_too(sql, tables):
    assert _tables(sql, "clickhouse") == tables


@pytest.mark.parametrize(
    ("sql", "tables"),
    [
        ("WITH v AS (SELECT * FROM v) SELECT * FROM v", {"main.v"}),
        ("WITH RECURSIVE v AS (SELECT * FROM v) SELECT * FROM v", {"main.v"}),
        (
            "WITH RECURSIVE v AS (SELECT * FROM v UNION ALL SELECT * FROM v) SELECT * FROM v",
            {"main.v"},
        ),
        ("WITH RECURSIVE v AS (SELECT 1 UNION ALL SELECT * FROM v) SELECT * FROM v", set()),
        ("WITH RECURSIVE a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a", {"main.b"}),
    ],
)
def test_a_cte_hides_a_table_only_where_the_engine_says_so(sql, tables):
    assert _tables(sql) == tables


def test_rules_for_one_schema_allow_that_schema_only(data_access):
    access = data_access(("analyst", QUERY, "sales.*"))
    access.require_read({"sales.orders"})
    with pytest.raises(QueryDeniedError, match=r"hr\.pay as analyst"):
        access.require_read({"sales.orders", "hr.pay"})
    assert access.may_query_something()
    assert not access.may_everywhere(QUERY)
    assert not data_access(("viewer", QUERY, "sales.*")).may_query_something()


def test_rules_for_an_environment_allow_every_table_in_it(data_access):
    rules = (("analyst", QUERY, "env=prod"), ("analyst", QUERY, "env=prod|*"))
    assert data_access(*rules).may_everywhere(QUERY)
    data_access(*rules).require_read({"hr.pay"})
    with pytest.raises(QueryDeniedError):
        data_access(*rules, env="staging").require_read({"hr.pay"})


def test_a_deny_rule_wins_however_the_table_is_named(data_access):
    access = data_access(("*", "*", "*"), ("analyst", f"!{QUERY}", "hr.*"))
    access.require_read({"sales.orders"})
    with pytest.raises(QueryDeniedError):
        access.require_read({"hr.pay"})
    assert not access.may_everywhere(QUERY)


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT 1", None),
        ("USE ROLE analyst", UseRole("analyst")),
        ("use role Analyst;", UseRole("analyst")),
        ('-- as sales\nUSE ROLE "Sales Team" ;', UseRole("Sales Team")),
        ("USE ROLE ALL", UseRole(None)),
    ],
)
def test_use_role_is_read(sql, expected):
    assert use_role(sql) == expected


@pytest.mark.parametrize(
    "sql", ["USE ROLE", "USE ROLE a b", "USE ROLE a; SELECT 1", "USE SECONDARY ROLES ALL"]
)
def test_use_role_is_a_statement_of_its_own(sql):
    with pytest.raises(StatementInvalid, match="by itself"):
        use_role(sql)


# -- through the API ------------------------------------------------------------


def _rule(role: str, action: str, resource_type: str, pattern: str) -> dict:
    return {
        "policy_id": f"{role}-{action}-{pattern}",
        "effect": "allow",
        "principal": {"roles": [role]},
        "action": action,
        "resource": {"type": resource_type, "id_pattern": pattern},
    }


@pytest.fixture
def signed_in(monkeypatch):
    """The whole API with rules of its own. Set ``groups`` to change who asks."""
    rbac = CanonicalRBAC.from_configs(
        RolesConfig.from_dict(
            {
                "roles": {"sales": {}, "sales_lead": {"inherits": ["sales"]}, "hr": {}},
                "subjects": {"users": {"lee": ["analyst", "sales_lead"]}},
            }
        ),
        PoliciesConfig.from_dict(
            {
                "policies": [
                    _rule("sales", QUERY, "dataset", "sales.*"),
                    _rule("analyst", QUERY, "*", "env=prod*"),
                    _rule("analyst", "object.write", "*", "env=prod*"),
                    _rule("admin", "*", "*", "*"),
                ]
            }
        ),
    )
    backend = DefaultAuthorizationPolicyBackend(rbac=rbac)
    for module in (security_manifest, v1, sql_access, authorization):
        monkeypatch.setattr(module, "get_authorization_backend", lambda: backend)
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    who = {"subject": "lee", "groups": ()}
    monkeypatch.setattr(
        authentication,
        "get_authentication_provider",
        lambda: type(
            "Provider",
            (),
            {
                "current_principal": lambda _self, _context: AuthPrincipal(
                    subject=who["subject"],
                    principal_type="user",
                    groups=who["groups"],
                    # A sign-in service cannot choose the role for someone.
                    attributes={"phlo_role_in_use": "hr"},
                )
            },
        )(),
    )
    with TestClient(app) as client:
        yield client, who


def _me(client, role: str | None = None) -> dict:
    response = client.get("/api/v1/me", headers={"X-Phlo-Role": role} if role else {})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_request_may_work_in_one_role(signed_in):
    client, _ = signed_in
    everything = _me(client)
    assert everything["role"] is None
    assert set(everything["roles"]) == {"analyst", "sales", "sales_lead"}
    assert everything["usable_roles"] == ["analyst", "sales", "sales_lead"]
    lead = _me(client, "sales_lead")
    assert lead["role"] == "sales_lead"
    assert set(lead["roles"]) == {"sales", "sales_lead"}
    # The choice stays the same, so that a picker can go back.
    assert lead["usable_roles"] == everything["usable_roles"]
    assert _me(client, "sales")["roles"] == ["sales"]


def test_a_role_that_you_do_not_have_is_refused(signed_in):
    client, who = signed_in
    refused = client.get("/api/v1/me", headers={"X-Phlo-Role": "hr"})
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "role_not_held"
    # An administrator may see what any role sees.
    who.update(subject="root", groups=("admin",))
    assert _me(client, "hr")["roles"] == ["hr"]
    assert {"admin", "analyst", "hr", "sales"} <= set(_me(client, "hr")["usable_roles"])


def test_use_role_is_checked_before_a_page_follows_it(signed_in):
    client, _ = signed_in

    def use(sql: str, role: str | None = None):
        headers = {"X-Phlo-Role": role} if role else {}
        return client.post("/api/v1/me/role", json={"sql": sql}, headers=headers)

    assert use("USE ROLE sales_lead").json() == {
        "role": "sales_lead",
        "roles": ["sales", "sales_lead"],
    }
    # From one role you can go to another of yours, or back to all.
    assert use("USE ROLE analyst", "sales").json()["roles"] == ["analyst"]
    assert use("USE ROLE ALL", "sales").json()["role"] is None
    assert use("USE ROLE hr").status_code == 403
    assert use("SELECT 1").status_code == 422
    assert use("USE ROLE a b").status_code == 422


def test_the_role_in_use_decides_who_gets_as_far_as_a_query(signed_in):
    client, who = signed_in

    def ask(role: str | None = None) -> int:
        headers = {"X-Phlo-Role": role} if role else {}
        return client.post(
            "/api/v1/queries?env=prod", json={"sql": "SELECT 1"}, headers=headers
        ).status_code

    # Past the rules, the engine is not set up here. A refusal is a 403.
    assert ask() == ask("sales") == ask("analyst") == 503
    who.update(subject="root", groups=("admin",))
    assert ask() == 503
    assert ask("hr") == 403


def test_a_role_with_one_schema_can_open_the_pages_that_query_it(signed_in):
    client, who = signed_in
    who.update(subject="root", groups=("admin",))
    for path in ("environments", "queries/saved?env=prod"):
        for role, refused in (("sales", False), ("hr", True)):
            got = client.get(f"/api/v1/{path}", headers={"X-Phlo-Role": role})
            assert (got.status_code == 403) == refused, (path, role, got.text)


def test_narrowing_never_adds_a_role(signed_in, data_access, monkeypatch):
    access = data_access(roles=("analyst", "sales", "sales_lead"))
    assert access.working_as("sales").principal.roles == ("sales",)
    assert access.working_as("sales").working_as("analyst").principal.roles == ("analyst",)
    assert access.working_as("sales").working_as(None).principal.roles == access.held
    with pytest.raises(RoleNotHeldError):
        access.working_as("hr")


def test_the_audit_record_names_the_role_in_use(signed_in, monkeypatch, tmp_path):
    client, _ = signed_in
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for role in ("analyst", None):
        client.put(
            "/api/v1/notebooks/content?env=prod&path=a.ipynb",
            json={"cells": [], "expected_digest": "0" * 64},
            headers={"X-Phlo-Role": role} if role else {},
        )
    records = (tmp_path / ".phlo" / "audit" / "operations.jsonl").read_text().splitlines()
    assert [json.loads(line)["role"] for line in records] == ["analyst", None]
