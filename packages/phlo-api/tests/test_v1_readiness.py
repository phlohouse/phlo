"""Feature readiness is authenticated, redacted, read-only and refreshable."""

from __future__ import annotations

import json
from pathlib import Path

import psycopg2
import pytest
from security_test_support import authenticated_client
from testcontainers.community.postgres import PostgresContainer

from phlo_api.api import v1_readiness
from phlo_api.errors import BackendUnavailableError


@pytest.fixture
def readiness_client(monkeypatch):
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps(
            {
                "prod": {"dagster_location": "jobs", "nessie_ref": "main"},
                "staging": {"dagster_location": "other", "nessie_ref": "candidate"},
            }
        ),
    )
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    monkeypatch.delenv("PHLO_V1_PREVIEW_CATALOGS", raising=False)

    async def locations():
        return {"jobs"}

    monkeypatch.setattr(v1_readiness, "_locations", locations)
    return authenticated_client("viewer")


def test_readiness_distinguishes_missing_configuration_location_and_outage(
    readiness_client, monkeypatch
):
    client = readiness_client
    response = client.get("/api/v1/readiness?env=prod", headers={"x-request-id": "readiness-proof"})
    assert response.status_code == 200
    body = response.json()
    assert body["correlation_id"] == response.headers["x-request-id"] == "readiness-proof"
    checks = body["capabilities"]
    assert checks["orchestration"][0]["state"] == "ready"
    assert checks["problems"][0]["reason_code"] == "configuration_missing"
    assert checks["query_preview"][0]["reason_code"] == "intentionally_disabled"
    assert (
        client.get("/api/v1/readiness?env=staging").json()["capabilities"]["orchestration"][0][
            "reason_code"
        ]
        == "code_location_unavailable"
    )

    async def outage():
        raise BackendUnavailableError("password=private SELECT secret FROM internal")

    monkeypatch.setattr(v1_readiness, "_locations", outage)
    response = client.get(
        "/api/v1/readiness?env=prod", headers={"x-request-id": "password=private"}
    )
    assert response.status_code == 200
    assert (
        response.json()["capabilities"]["orchestration"][0]["reason_code"] == "backend_unavailable"
    )
    assert "private" not in response.text
    assert "SELECT" not in response.text
    assert client.get("/health").json() == {"status": "healthy"}
    assert (
        client.get("/api/v1/readiness?env=prod", headers={"x-test-principal": ""}).status_code
        == 401
    )
    assert client.get("/api/v1/readiness?env=removed").status_code == 422
    monkeypatch.setenv("PHLO_V1_ENVIRONMENTS", "not-json")
    invalid = client.get("/api/v1/readiness?env=prod")
    assert invalid.status_code == 200
    check = invalid.json()["capabilities"]["environment"][0]
    assert check["reason_code"] == "configuration_invalid"
    assert "phlo.yaml" in check["remediation"]
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"analytics": {"dagster_location": "jobs", "nessie_ref": "main"}}),
    )

    async def recovered_locations():
        return {"jobs"}

    monkeypatch.setattr(v1_readiness, "_locations", recovered_locations)
    recovered = client.get("/api/v1/readiness?env=analytics")
    assert recovered.status_code == 200
    assert recovered.json()["capabilities"]["orchestration"][0]["state"] == "ready"


class _Engine:
    """A read-only query path standing in for whichever engine the project selects."""

    sql_dialect = "ansi"
    display_name = "Example"

    def __init__(self, result=None, checks=None):
        self.result = result if result is not None else {"rows": []}
        self.checks = checks
        self.probed: list[str] = []

    def scope(self, env, ref):
        return "lake"

    def validate(self, sql, scope):
        return sql

    async def run(self, sql, *, scope, limit, budget, should_cancel=None, on_query_id=None):
        self.probed.append(sql)
        return self.result


class _PreflightEngine(_Engine):
    def preflight(self, env):
        return self.checks


def _select(monkeypatch, engine):
    monkeypatch.setattr(v1_readiness, "resolve_read_only_query", lambda: ("example", engine))


def test_preview_probe_never_promotes_configuration_to_ready(readiness_client, monkeypatch):
    engine = _PreflightEngine(
        checks=[
            {
                "state": "configured",
                "reason_code": "enforcement_unverified",
                "message": "Local configuration is not proof of enforcement.",
                "remediation": "Verify the deployment.",
            }
        ]
    )
    _select(monkeypatch, engine)
    path = "/api/v1/readiness?env=prod"
    unavailable = readiness_client.get(path).json()["capabilities"]["query_preview"]
    assert len(unavailable) == 1
    assert unavailable[-1]["reason_code"] == "backend_unavailable"
    engine.result["rows"] = [{"phlo_readiness": 1}]
    reachable = readiness_client.get(path).json()["capabilities"]["query_preview"]
    assert len(reachable) == 1
    assert reachable[-1]["reason_code"] == "backend_reachable"
    assert all(check["state"] == "configured" for check in reachable)
    assert reachable[0]["message"] == "Example read-only query connection verified."


def test_preview_prerequisite_failure_does_not_probe_or_claim_connection(
    readiness_client, monkeypatch
):
    prerequisite = {
        "state": "unavailable",
        "reason_code": "configuration_invalid",
        "message": "Preview trusted CA is invalid or unavailable.",
        "remediation": "Review the trusted CA.",
    }
    engine = _PreflightEngine(checks=[prerequisite])
    _select(monkeypatch, engine)
    checks = readiness_client.get("/api/v1/readiness?env=prod").json()["capabilities"][
        "query_preview"
    ]
    assert checks == [prerequisite]
    assert engine.probed == []


def test_engine_without_preflight_needs_only_the_single_process_assertions(
    readiness_client, monkeypatch
):
    engine = _Engine(result={"rows": [{"phlo_readiness": 1}]})
    _select(monkeypatch, engine)
    path = "/api/v1/readiness?env=prod"
    monkeypatch.delenv("PHLO_V1_QUERY_SINGLE_REPLICA", raising=False)
    blocked = readiness_client.get(path).json()["capabilities"]["query_preview"]
    assert [check["reason_code"] for check in blocked] == ["enforcement_unverified"] * len(blocked)
    assert engine.probed == []
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    ready = readiness_client.get(path).json()["capabilities"]["query_preview"]
    assert [check["reason_code"] for check in ready] == ["backend_reachable"]
    assert engine.probed == ["SELECT 1 AS phlo_readiness"]


def test_the_page_shows_why_the_engine_failed(readiness_client, monkeypatch):
    from phlo.capabilities.read_only_query import (
        ReadOnlyQueryLimitExceeded,
        ReadOnlyQueryUnavailable,
    )

    engine = _PreflightEngine(checks=[])
    _select(monkeypatch, engine)

    def check(error):
        async def run(sql, **_):
            raise error

        engine.run = run
        path = "/api/v1/readiness?env=prod"
        [found] = readiness_client.get(path).json()["capabilities"]["query_preview"]
        assert found["state"] == "unavailable"
        return found["message"]

    assert "The disk is full." in check(ReadOnlyQueryUnavailable("The disk is full."))
    assert "20 seconds" in check(ReadOnlyQueryLimitExceeded("Too slow."))


def test_no_read_only_engine_disables_the_query_page(readiness_client, monkeypatch):
    from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable

    def missing():
        raise ReadOnlyQueryUnavailable("The query engine 'spark' has no read-only query path.")

    monkeypatch.setattr(v1_readiness, "resolve_read_only_query", missing)
    checks = readiness_client.get("/api/v1/readiness?env=prod").json()["capabilities"][
        "query_preview"
    ]
    assert [check["state"] for check in checks] == ["disabled"]
    assert "spark" in checks[0]["message"]


@pytest.mark.integration
def test_storage_schema_outage_and_recovery_without_api_restart(readiness_client, monkeypatch):
    client = readiness_client
    with PostgresContainer("postgres:16", password="test") as postgres:
        dsn = postgres.get_connection_url(driver=None)
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", dsn)
        path = "/api/v1/readiness?env=prod"
        missing = client.get(path)
        assert missing.status_code == 200
        assert missing.json()["capabilities"]["problems"][0]["reason_code"] == "schema_missing"
        connection = psycopg2.connect(dsn)
        try:
            with connection, connection.cursor() as cursor:
                sql_dir = Path(v1_readiness.__file__).parent.parent / "sql"
                for name in (
                    "001_incidents.sql",
                    "002_query_usage.sql",
                    "003_incident_query_parity.sql",
                    "006_people.sql",
                    "009_problems.sql",
                    "010_problems_by_itself.sql",
                ):
                    cursor.execute((sql_dir / name).read_text(encoding="utf-8"))
                cursor.execute(
                    "INSERT INTO phlo.problem (problem_id,env,kind,about,title,began_at,last_at) VALUES ('proof','prod','report','proof','Proof',now(),now())"
                )
            ready = client.get(path).json()["capabilities"]
            assert ready["problems"][0]["state"] == "ready"
            assert ready["query_usage"][0]["state"] == "ready"
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT problem_id, title FROM phlo.problem")
                assert cursor.fetchall() == [("proof", "Proof")]
                cursor.execute("DROP TABLE phlo.asset_query_usage")
            partial = client.get(path).json()["capabilities"]
            assert partial["problems"][0]["state"] == "ready"
            assert partial["query_usage"][0]["reason_code"] == "schema_missing"
            monkeypatch.setenv(
                "PHLO_RUN_EVIDENCE_DB_URL", "postgresql://private:secret@127.0.0.1:1/missing"
            )
            unavailable = client.get(path)
            problem_check = unavailable.json()["capabilities"]["problems"][0]
            assert problem_check["reason_code"] == "backend_unavailable"
            assert problem_check["remediation"]
            assert "secret" not in unavailable.text
            assert "postgresql" not in unavailable.text
            monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", dsn)
            assert client.get(path).json()["capabilities"]["problems"][0]["state"] == "ready"
        finally:
            connection.close()
