"""What an evidence pack takes out of the project's database, and how the host gets at it."""

from __future__ import annotations

import subprocess

import psycopg2
import pytest

from phlo.audit.events import CanonicalAuditEvent
from phlo.cli.commands import evidence_database
from phlo.cli.commands.evidence_database import DatabaseUnreadableError, read_project_database
from phlo.compliance.audit import store as audit_store
from phlo.compliance.audit.sealed import GENESIS_HASH, SealedAuditRecord, check_chain
from phlo.compliance.audit.store import PostgresAuditStore
from phlo.compliance.evidence import database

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


def _sealed(count: int) -> list[SealedAuditRecord]:
    records: list[SealedAuditRecord] = []
    for number in range(1, count + 1):
        previous = records[-1].record_hash if records else GENESIS_HASH
        records.append(SealedAuditRecord.seal(_event(number), number, previous, KEY.encode()))
    return records


def test_a_whole_log_is_checked_and_counted() -> None:
    whole = _sealed(4)
    checked = check_chain("phlo-api", whole, KEY.encode())
    assert (checked.valid, checked.total_records, len(checked.verified_hashes)) == (True, 4, 4)
    gap = check_chain("phlo-api", [whole[0], *whole[2:]], KEY.encode())
    assert (gap.valid, gap.total_records, gap.first_invalid_sequence) == (False, 3, 3)
    other_key = check_chain("phlo-api", whole, b"another")
    assert (other_key.valid, other_key.first_invalid_sequence) == (False, 1)


def test_the_store_looks_at_a_log_of_more_than_one_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """It used to stop after the first 100,000 records, and call the rest fine."""
    monkeypatch.setattr(audit_store, "_PAGE", 2)
    records = _sealed(5)
    records[4] = SealedAuditRecord(
        sequence_number=5,
        event=_event(99),
        previous_hash=records[4].previous_hash,
        record_hash=records[4].record_hash,
    )
    store = object.__new__(PostgresAuditStore)
    monkeypatch.setattr(
        store,
        "query",
        lambda surface, after=None, limit=0: [
            record for record in records if record.sequence_number > (after or 0)
        ][:limit],
        raising=False,
    )
    checked = store.verify_chain("phlo-api", KEY.encode())
    assert (checked.valid, checked.total_records, checked.first_invalid_sequence) == (False, 5, 5)


@pytest.fixture
def closed(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """A project whose database does not answer on the host, and a service that reaches it."""
    given: dict[str, object] = {"code": 0, "out": "", "err": ""}
    monkeypatch.delenv("PHLO_API_DB_URL", raising=False)
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    monkeypatch.setattr(evidence_database, "project_has_database", lambda: True)
    monkeypatch.setattr(evidence_database, "project_database_url", lambda: "postgresql://here")

    def refuse(dsn: str, project_id: str | None, runs_dsn: str | None) -> None:
        raise psycopg2.OperationalError("connection refused")

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        given["ran"] = command
        return subprocess.CompletedProcess(command, given["code"], given["out"], given["err"])

    monkeypatch.setattr(evidence_database, "read_database", refuse)
    monkeypatch.setattr(evidence_database, "_in_the_stack", lambda: ["in", "the", "stack"])
    monkeypatch.setattr(subprocess, "run", run)
    return given


def test_a_service_reads_a_database_that_is_closed_to_the_host(closed) -> None:
    closed["out"] = 'something it says first\n{"signatures": [{"signature_id": "s1"}]}\n'
    found = read_project_database("shop")
    assert found == {**database.nothing(), "signatures": [{"signature_id": "s1"}]}
    assert closed["ran"] == ["in", "the", "stack"]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ({"code": 1, "err": "Traceback\nBoom: it broke"}, "Boom: it broke"),
        ({"code": 1, "err": 'service "phlo-api" is not running'}, "phlo services start"),
        ({"code": 1}, "The service failed"),
        ({"out": ""}, "something else"),
        ({"out": "hello"}, "something else"),
    ],
)
def test_a_service_that_cannot_read_it_either(closed, answer: dict, said: str) -> None:
    closed.update(answer)
    with pytest.raises(DatabaseUnreadableError, match=said):
        read_project_database("shop")


def test_without_such_a_service_the_first_reason_counts(closed, monkeypatch) -> None:
    monkeypatch.setattr(evidence_database, "_in_the_stack", lambda: None)
    with pytest.raises(DatabaseUnreadableError, match="connection refused"):
        read_project_database("shop")


def test_a_database_that_somebody_names_is_not_looked_for_elsewhere(closed, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_API_DB_URL", "postgresql://named")
    with pytest.raises(DatabaseUnreadableError, match="connection refused"):
        read_project_database("shop")
    assert "ran" not in closed


def test_run_records_can_have_a_database_of_their_own(closed, monkeypatch, tmp_path) -> None:
    """Also when only the project's settings name it, as the guide does it."""
    asked = []
    monkeypatch.setattr(
        evidence_database,
        "read_database",
        lambda dsn, project, *, runs_dsn: asked.append((dsn, runs_dsn)) or database.nothing(),
    )
    monkeypatch.setattr(evidence_database, "project_has_database", lambda: False)
    (tmp_path / "phlo.yaml").write_text("env: {PHLO_RUN_EVIDENCE_DB_URL: postgresql://runs}\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    read_project_database("shop")
    monkeypatch.setenv("PHLO_API_DB_URL", "postgresql://api")
    read_project_database("shop")
    assert asked == [("postgresql://runs",) * 2, ("postgresql://api", "postgresql://runs")]


def test_a_project_without_a_database_lacks_nothing(closed, monkeypatch) -> None:
    monkeypatch.setattr(evidence_database, "project_has_database", lambda: False)
    assert read_project_database("shop") is None


def test_the_api_reads_it_and_else_the_orchestrator(monkeypatch, tmp_path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / ".phlo").mkdir()
    compose = tmp_path / ".phlo/docker-compose.yml"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr("phlo.cli.infrastructure.compose.compose_base_cmd", lambda **_: ["compose"])
    orchestrator = type("O", (), {"exec_service_name": staticmethod(lambda: "worker")})
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator", lambda: orchestrator
    )

    def service(names: str) -> str | None:
        compose.write_text(f"services: {{{names}}}\n")
        command = evidence_database._in_the_stack()
        return command and command[command.index("-T") + 1]

    def no_orchestrator() -> None:
        raise AssertionError("the API is there, so nobody asks for the orchestrator")

    with monkeypatch.context() as patch:
        patch.setattr("phlo.orchestrators.selection.get_active_orchestrator", no_orchestrator)
        assert service("phlo-api: {}, worker: {}") == "phlo-api"
    assert service("worker: {}") == "worker"
    assert service("postgres: {}") is None
