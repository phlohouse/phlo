"""An evidence pack's records out of a real PostgreSQL server."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import psycopg2
import pytest
from testcontainers.community.postgres import PostgresContainer

from phlo.audit.events import CanonicalAuditEvent
from phlo.compliance.audit.store import PostgresAuditStore
from phlo.compliance.evidence import database
from phlo.run_evidence import PipelineRun, PostgresRunEvidenceStore

pytestmark = pytest.mark.integration

KEY = "a" * 40


def _event(number: int, surface: str = "phlo-api") -> CanonicalAuditEvent:
    return CanonicalAuditEvent(
        event_type="authorization",
        surface=surface,
        actor_subject="ana",
        action="table.read",
        resource_id=f"table-{number}",
        decision="allow",
    )


def test_reading_the_database_changes_nothing_and_finds_everything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHLO_AUDIT_HMAC_KEY", KEY)
    monkeypatch.setattr(database, "_signatures", lambda: [{"signature_id": "s1"}])
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        _read_it(postgres.get_connection_url(driver=None), monkeypatch)


def _read_it(dsn: str, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = {**database.nothing(), "signatures": [{"signature_id": "s1"}]}
    assert database.read_database(dsn, "shop") == empty
    connection = psycopg2.connect(dsn)
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_tables WHERE schemaname IN ('public', 'phlo')")
        assert cursor.fetchone() == (0,)
    connection.rollback()

    monkeypatch.setattr(database, "_PAGE", 2)
    log = PostgresAuditStore(connection)
    for number in range(5):
        log.append_event(_event(number), KEY.encode())
    log.append_event(_event(1, surface="core"), KEY.encode())
    runs = PostgresRunEvidenceStore(dsn)
    for project in ("shop", "other"):
        runs.append_pipeline_run(
            PipelineRun(
                project_id=project, run_id="r1", started_at=datetime(2027, 1, 2, tzinfo=UTC)
            )
        )
    runs.close()

    found = json.loads(json.dumps(database.read_database(dsn, "shop")))
    assert [(chain["surface"], chain["records"], chain["intact"]) for chain in found["chains"]] == [
        ("core", 1, True),
        ("phlo-api", 5, True),
    ]
    assert [record["sequence_number"] for record in found["signed_audit"]] == [1, 1, 2, 3, 4, 5]
    assert [run["project_id"] for run in found["runs"]["pipeline_run"]] == ["shop"]
    assert len(database.read_database(dsn, None)["runs"]["pipeline_run"]) == 2

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE compliance_audit_log SET event_data = jsonb_set(event_data, '{decision}', "
            "'\"deny\"') WHERE surface = 'phlo-api' AND sequence_number = 4"
        )
        cursor.execute(
            "UPDATE compliance_audit_log SET event_data = '{\"odd\": 1}' WHERE surface = 'core'"
        )
    connection.commit()
    core, api = database.read_database(dsn, "shop")["chains"]
    assert api["intact"] is False and "sequence 4" in api["problem"]
    assert core["intact"] is False and "no longer an audit event" in core["problem"]

    for odd in ("[1]", '"text"', "7", "null"):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE compliance_audit_log SET event_data = %s WHERE surface = 'core'", (odd,)
            )
        connection.commit()
        found = database.read_database(dsn, "shop")
        assert found["chains"][0]["intact"] is False
        assert found["signed_audit"][0]["event"] == json.loads(odd)

    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute("CREATE DATABASE elsewhere")
    elsewhere = psycopg2.extensions.make_dsn(dsn, dbname="elsewhere")
    apart = database.read_database(elsewhere, "shop", runs_dsn=dsn)
    assert apart["signed_audit"] == [] and len(apart["runs"]["pipeline_run"]) == 1
    apart = database.read_database(dsn, "shop", runs_dsn=elsewhere)
    assert len(apart["signed_audit"]) == 6 and apart["runs"] == {}

    monkeypatch.setenv("PHLO_AUDIT_HMAC_KEY", "")
    assert {chain["intact"] for chain in database.read_database(dsn, "shop")["chains"]} == {None}
    connection.close()
