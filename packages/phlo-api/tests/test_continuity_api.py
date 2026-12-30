"""Guarded continuity action API tests.

Proves the HTTP projection of the plan-first maintenance contract:
immutable target-bound dry-run plans, pre-invocation rejection of every
guard, exactly-once apply, restart-safe canonical verification, and
unreplayable unknown outcomes, without importing provider or CLI code in the
adapter.
"""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from phlo.capabilities.interfaces import Principal
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.operations.journal import OperationJournal
from phlo.operations.journal_store import FileOperationJournalStore
from phlo.operations.maintenance import maintenance_plan_digest
from security_test_support import authenticated_client

from phlo_api.api.continuity import JOURNAL_DIR_ENV

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


@pytest.fixture(name="regulated_api_boundary")
def _regulated_api_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run API authorization expectations through an explicit regulated boundary."""
    from phlo.security.adapters import EnforcementResult

    from phlo_api import security_manifest

    monkeypatch.setenv("PHLO_REGULATED", "true")
    monkeypatch.setattr(security_manifest, "is_regulated", lambda: True)

    def enforce_with_test_backend(*, principal, action, resource, context, **_kwargs):
        backend = security_manifest.get_authorization_backend()
        if backend is None:
            return EnforcementResult.error(reason_code="backend_unavailable")
        test_role = principal.attributes.get("test_principal")
        decision = backend.explain_decision(
            Principal(
                subject=principal.subject,
                principal_type=principal.principal_type,
                roles=(test_role,) if isinstance(test_role, str) else principal.groups,
                attributes=principal.attributes,
            ),
            action,
            resource,
            context,
        )
        if decision.allowed:
            return EnforcementResult.allow()
        return EnforcementResult.deny(reason_code=decision.reason_code)

    monkeypatch.setattr(security_manifest, "enforce", enforce_with_test_backend)


@pytest.fixture(autouse=True)
def journal_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "operation-journal"
    monkeypatch.setenv(JOURNAL_DIR_ENV, str(directory))
    return directory


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return authenticated_client("admin")


@pytest.fixture()
def maintenance_backend(monkeypatch):
    """Shipped Iceberg/Trino registration, with metadata and SQL transport controlled."""
    from phlo_iceberg.plugin import IcebergResourceProvider
    from phlo_iceberg.resource import IcebergResource
    from phlo_trino.plugin import TrinoResourceProvider
    from phlo_trino.resource import TrinoResource

    state = SimpleNamespace(revision=41, expired=False, failure=None, sql=[])
    store_spec = IcebergResourceProvider().get_table_stores()[0]
    engine_spec = TrinoResourceProvider().get_maintenance_executors()[0]
    clear_capabilities("table_store")
    clear_capabilities("maintenance_executor")
    register_capability("table_store", store_spec)
    register_capability("maintenance_executor", engine_spec)
    monkeypatch.setattr("phlo.operations.maintenance.discover_capabilities", lambda: None)

    def snapshots():
        ids = [state.revision] if state.expired else [1, 2, 3, 4, state.revision]
        return [
            SimpleNamespace(
                snapshot_id=value,
                timestamp_ms=int(datetime.now(UTC).timestamp() * 1000)
                if value == state.revision
                else 1,
                summary=SimpleNamespace(
                    operation=SimpleNamespace(value="append"), additional_properties={}
                ),
                manifests=lambda _io: [],
            )
            for value in ids
        ]

    table = SimpleNamespace(
        snapshots=snapshots,
        current_snapshot=lambda: snapshots()[-1],
        refs=lambda: {"main": SimpleNamespace(snapshot_id=state.revision)},
        io=None,
    )
    monkeypatch.setattr(
        IcebergResource,
        "get_catalog",
        lambda self, override_ref=None: SimpleNamespace(load_table=lambda _name: table),
    )

    def stats(**_):
        return {"current_snapshot_id": state.revision, "file_count": 4, "snapshot_count": 5}

    monkeypatch.setattr("phlo_iceberg.resource.get_table_stats", stats)
    monkeypatch.setattr(
        IcebergResource, "_compaction_metadata", lambda self, *_: (state.revision, stats())
    )

    def execute(self, sql, **_kwargs):
        state.sql.append((self._resolved_ref(), sql))
        if sql.startswith("SELECT"):
            if state.failure == "preflight":
                raise ConnectionError("preflight disconnected")
            return [(state.revision,)]
        if state.failure == "submission":
            raise ConnectionError("submission disconnected")
        if "EXECUTE optimize" in sql:
            state.revision += 1
        else:
            state.expired = True
        return []

    monkeypatch.setattr(TrinoResource, "execute", execute)
    yield state
    clear_capabilities("table_store")
    clear_capabilities("maintenance_executor")


# --- inventory --------------------------------------------------------------


def test_inventory_lists_every_supported_operation_and_family(client: TestClient) -> None:
    response = client.get("/api/v1/continuity/operations")

    assert response.status_code == 200
    payload = response.json()
    operations = payload["operations"]
    assert {entry["operation"] for entry in operations} == {
        "maintenance.plan",
        "maintenance.apply",
    }
    assert {entry["family"] for entry in operations} == {"maintenance"}
    assert payload["unsupported"] == []


# --- planning ---------------------------------------------------------------


def test_plan_rejects_unknown_and_orphan_operations(client) -> None:
    orphan = client.post(
        "/api/v1/continuity/plan", json={"operation": "orphan_delete", "table": "lake.t"}
    )
    unknown = client.post("/api/v1/continuity/plan", json={"operation": "catalog.rewind"})
    retired = client.post("/api/v1/continuity/plan", json={"operation": "restore.plan"})

    assert orphan.status_code == 400
    assert orphan.json()["error"]["code"] == "unsupported_operation"
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "unsupported_operation"
    assert retired.status_code == 400
    assert retired.json()["error"]["code"] == "unsupported_operation"


@pytest.mark.parametrize("operation", ["backup.create", "restore.apply", "upgrade.apply"])
def test_apply_refuses_retired_continuity_operations(client, operation) -> None:
    response = client.post(
        "/api/v1/continuity/apply", json={"operation": operation, "idempotency_key": "retired"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unsupported_operation"


# --- guarded apply ----------------------------------------------------------


def _maintenance_plan(client, operation="compact", **options):
    response = client.post(
        "/api/v1/continuity/plan",
        json={
            "operation": "maintenance.plan",
            "maintenance_operation": operation,
            "table": "raw.events",
            **options,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _maintenance_apply(client, plan, key="first", **options):
    return client.post(
        "/api/v1/continuity/apply",
        json={
            "operation": "maintenance.apply",
            "plan": plan["plan"],
            "confirmation_token": plan["plan_token"],
            "idempotency_key": key,
            **options,
        },
    )


def test_apply_rejects_missing_permission_before_provider_invocation(
    client, maintenance_backend, regulated_api_boundary
) -> None:
    planned = _maintenance_plan(client)
    viewer = authenticated_client("viewer")

    response = _maintenance_apply(viewer, planned, "denied")

    assert response.status_code == 403
    assert maintenance_backend.sql == []


def test_apply_fails_closed_without_durable_journal(
    client, maintenance_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    planned = _maintenance_plan(client)
    monkeypatch.delenv(JOURNAL_DIR_ENV, raising=False)

    response = _maintenance_apply(client, planned, "nojournal")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "journal_unconfigured"
    assert maintenance_backend.sql == []


@pytest.mark.parametrize(
    "state,error",
    [
        ("claimed", "conflicting_claim"),
        ("submitted", "conflicting_claim"),
        ("unknown", "conflicting_claim"),
    ],
)
def test_active_journal_blocks_new_key_replay(
    client, maintenance_backend, journal_dir: Path, state, error
) -> None:
    planned = _maintenance_plan(client)
    operation_id = planned["operation_id"]
    owner = OperationJournal(FileOperationJournalStore(journal_dir))
    owner.claim(
        operation_id=operation_id,
        subject="test:admin",
        action="compact",
        target="raw.events@main",
        plan_token=planned["plan_token"],
    )
    if state != "claimed":
        owner.submit(operation_id)
    if state == "unknown":
        owner.unknown(operation_id)

    verified = client.get(f"/api/v1/continuity/verifications/{operation_id}")
    assert verified.status_code == 200
    assert verified.json()["replay_blocked"] is True

    response = _maintenance_apply(client, planned, "new-key")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == error
    assert not [sql for _ref, sql in maintenance_backend.sql if "EXECUTE" in sql]


def test_verification_is_canonical_and_restart_safe(
    client, maintenance_backend, journal_dir: Path
) -> None:
    planned = _maintenance_plan(client)
    applied = _maintenance_apply(client, planned, "verify")
    assert applied.status_code == 200, applied.text
    operation_id = applied.json()["operation_id"]

    resolved = client.get(f"/api/v1/continuity/verifications/{operation_id}")
    assert resolved.status_code == 200
    payload = resolved.json()
    assert payload["operation_id"] == operation_id
    assert payload["state"] == "succeeded"

    # Restart safety: a brand-new durable store resolves the same evidence.
    reopened = FileOperationJournalStore(journal_dir).read(operation_id)
    assert reopened is not None
    assert reopened.state.value == "succeeded"
    assert json.dumps(reopened.result, sort_keys=True) == json.dumps(
        payload["result"], sort_keys=True
    )

    missing = client.get("/api/v1/continuity/verifications/compact:nowhere:main:0")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "unknown_operation"


@pytest.mark.parametrize("operation", ["compact", "snapshot_expiry"])
def test_maintenance_planning_rejects_bad_identifiers_before_metadata(
    client, maintenance_backend, journal_dir, monkeypatch, operation
):
    from phlo_iceberg.resource import IcebergResource

    monkeypatch.setattr(client._transport, "raise_server_exceptions", False)

    def unexpected_metadata(*_args, **_kwargs):
        raise AssertionError("Invalid planning input must not reach metadata")

    with monkeypatch.context() as guarded:
        guarded.setattr(IcebergResource, "_compaction_metadata", unexpected_metadata)
        guarded.setattr(IcebergResource, "get_catalog", unexpected_metadata)
        rejected = client.post(
            "/api/v1/continuity/plan",
            json={
                "operation": "maintenance.plan",
                "maintenance_operation": operation,
                "table": "raw.events.extra",
            },
        )
    assert rejected.status_code == 400, rejected.text
    assert rejected.json()["error"]["code"] == "invalid_maintenance_input"
    assert rejected.json()["error"]["details"]["identifiers"][0] == operation
    valid = _maintenance_plan(client, operation)
    assert valid["plan"]["accepted"] is True
    assert valid["plan"]["dry_run"] is True
    assert valid["plan"]["table_name"] == "raw.events"
    assert maintenance_backend.sql == []
    assert not journal_dir.exists()


@pytest.mark.parametrize(
    "failure,status",
    [("precondition", 400), ("provider_failure", 500), ("malformed_result", 500)],
)
def test_maintenance_planning_distinguishes_precondition_rejection_from_server_failure(
    client, maintenance_backend, journal_dir, monkeypatch, failure, status
):
    from phlo.capabilities.maintenance import MaintenancePreconditionError
    from phlo_iceberg.resource import IcebergResource

    monkeypatch.setattr(client._transport, "raise_server_exceptions", False)

    def broken_plan(self, **_kwargs):
        if failure == "precondition":
            raise MaintenancePreconditionError(
                "Catalogue cannot satisfy the requested precondition"
            )
        if failure == "provider_failure":
            raise RuntimeError("Unexpected backend failure")
        # Result normalization raises ValueError, not a provider input rejection.
        return [("malformed",)]

    monkeypatch.setattr(IcebergResource, "compact", broken_plan)
    response = client.post(
        "/api/v1/continuity/plan",
        json={
            "operation": "maintenance.plan",
            "maintenance_operation": "compact",
            "table": "raw.events",
        },
    )
    assert response.status_code == status, response.text
    if status == 400:
        assert response.json()["error"]["code"] == "invalid_maintenance_input"
    assert maintenance_backend.sql == []
    assert not journal_dir.exists()


def test_maintenance_compact_uses_shipped_providers_and_plan_owned_target(
    client, maintenance_backend, journal_dir
):
    backend = maintenance_backend
    backend.revision = 0
    planned = _maintenance_plan(client, ref="feature")
    assert planned["operation_id"] == f"compact:raw.events:feature:{planned['plan_token']}"
    assert planned["plan"]["provider_token"] == "0"
    assert planned["plan_token"] == maintenance_plan_digest(planned["plan"])
    assert backend.sql == []  # Planning never invokes the engine.
    for options, error in [
        ({"ref": "main"}, "ref_mismatch"),
        ({"table": "raw.other"}, "table_mismatch"),
        ({"confirmation_token": "wrong"}, "token_mismatch"),
    ]:
        refused = _maintenance_apply(client, planned, **options)
        assert refused.status_code == 400, refused.text
        assert refused.json()["error"]["code"] == error
    assert backend.sql == []

    applied = _maintenance_apply(client, planned)
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "succeeded"
    assert applied.json()["operation"] == "maintenance.apply"
    assert applied.json()["operation_id"] == planned["operation_id"]
    assert applied.json()["before_revision"] == 0
    assert backend.revision == 1
    assert {ref for ref, _sql in backend.sql} == {"feature"}
    assert backend.sql[-1][1] == 'ALTER TABLE "raw"."events" EXECUTE optimize'
    count = len(backend.sql)
    assert _maintenance_apply(client, planned).json() == applied.json()
    assert _maintenance_apply(client, planned, "another-key").status_code == 409
    assert len(backend.sql) == count
    fresh = _maintenance_plan(client, ref="feature")
    assert fresh["plan"]["provider_token"] == "1"
    assert fresh["operation_id"] == f"compact:raw.events:feature:{fresh['plan_token']}"
    assert _maintenance_apply(client, fresh, "fresh").status_code == 200
    assert backend.revision == 2


def test_maintenance_http_key_binds_equal_revisions_to_the_exact_ref(
    client, maintenance_backend, tmp_path
):
    backend = maintenance_backend
    backend.revision = 0
    branch_a = _maintenance_plan(client, ref="branch_a")
    branch_b = _maintenance_plan(client, ref="branch_b")
    assert branch_a["plan"]["provider_token"] == branch_b["plan"]["provider_token"] == "0"
    assert branch_a["operation_id"] != branch_b["operation_id"]
    applied = _maintenance_apply(client, branch_a, "shared-key")
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "succeeded"
    count = len(backend.sql)
    audit_path = tmp_path / ".phlo" / "audit" / "operations.jsonl"
    audit = audit_path.read_bytes()

    # A new client still sees the persisted identity, not just an in-memory cache.
    with closing(authenticated_client("admin")) as reopened:
        conflict = _maintenance_apply(reopened, branch_b, "shared-key")
        assert conflict.status_code == 409, conflict.text
        assert conflict.json()["error"]["code"] == "idempotency_key_conflict"
        assert _maintenance_apply(reopened, branch_a, "shared-key").json() == applied.json()
    assert len(backend.sql) == count
    assert audit_path.read_bytes() == audit
    with closing(sqlite3.connect(tmp_path / ".phlo" / "state" / "operations.sqlite")) as conn:
        rows = conn.execute("SELECT target, exclusion_target FROM operations").fetchall()
    assert rows == [(branch_a["operation_id"], branch_a["operation_id"])]

    # The other ref has not advanced. Its own key may execute its own plan.
    backend.revision = 0
    other = _maintenance_apply(client, branch_b, "branch-b-key")
    assert other.status_code == 200, other.text
    assert other.json()["operation_id"] == branch_b["operation_id"]
    assert other.json()["status"] == "succeeded"
    assert backend.sql[-1][0] == "branch_b"


@pytest.fixture(scope="module")
def maintenance_postgres_dsn():
    from testcontainers.community.postgres import PostgresContainer

    # In memory: these tests wait on short timeouts, which a slow disk would use up.
    with PostgresContainer("postgres:16", password="test").with_tmpfs_mount(
        "/var/lib/postgresql/data"
    ) as postgres:
        yield postgres.get_connection_url(driver=None)


@pytest.mark.parametrize(
    "storage", ["sqlite", pytest.param("postgres", marks=pytest.mark.integration)]
)
def test_maintenance_claim_refusal_keeps_bound_key_retryable(
    client, maintenance_backend, monkeypatch, request, storage
):
    from phlo_trino.resource import TrinoResource

    if storage == "postgres":
        monkeypatch.setenv(
            "PHLO_API_OPERATION_CONTROLS_DB_URL",
            request.getfixturevalue("maintenance_postgres_dsn"),
        )
        monkeypatch.setenv("PHLO_API_OPERATION_CONTROLS_NAMESPACE", str(uuid4()))
    backend = maintenance_backend
    backend.revision = 0
    first_plan = _maintenance_plan(client, ref="branch_a")
    second_plan = _maintenance_plan(client, ref="branch_b")
    assert first_plan["plan"]["provider_token"] == second_plan["plan"]["provider_token"] == "0"
    entered, release = Event(), Event()
    execute = TrinoResource.execute

    def held_execute(self, sql, **kwargs):
        if self._resolved_ref() == "branch_a":
            entered.set()
            assert release.wait(15), "First operation was not released"
        return execute(self, sql, **kwargs)

    monkeypatch.setattr(TrinoResource, "execute", held_execute)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(_maintenance_apply, client, first_plan, "branch-a-key")
        try:
            assert entered.wait(15), "First operation did not enter provider execution"
            refused = _maintenance_apply(client, second_plan, "branch-b-key")
            assert refused.status_code == 409, refused.text
            assert refused.json()["error"]["code"] == "conflicting_claim"
            assert backend.sql == []
            again = _maintenance_apply(client, second_plan, "branch-b-key")
            assert again.status_code == 409, again.text
            assert again.json()["error"]["code"] == "conflicting_claim"
        finally:
            release.set()
        applied = first.result()
        assert applied.status_code == 200, applied.text
        assert applied.json()["status"] == "succeeded"
    count = len(backend.sql)
    # The second ref has not advanced. The transport fixture models revisions
    # globally, so restore that ref's original revision before its first apply.
    backend.revision = 0
    with closing(authenticated_client("admin")) as reopened:
        rebound = _maintenance_apply(reopened, first_plan, "branch-b-key")
        assert rebound.status_code == 409, rebound.text
        assert rebound.json()["error"]["code"] == "idempotency_key_conflict"
        retried = _maintenance_apply(reopened, second_plan, "branch-b-key")
        assert retried.status_code == 200, retried.text
        assert retried.json()["status"] == "succeeded"
        assert retried.json()["operation_id"] == second_plan["operation_id"]
        after = len(backend.sql)
        assert after > count
        assert _maintenance_apply(reopened, second_plan, "branch-b-key").json() == retried.json()
        assert len(backend.sql) == after
    assert {ref for ref, _sql in backend.sql[count:]} == {"branch_b"}


@pytest.mark.parametrize("failure", ["provider", "audit"])
def test_maintenance_uncertain_failures_do_not_authorize_same_key_retry(
    client, maintenance_backend, monkeypatch, failure
):
    from phlo_iceberg.resource import IcebergResource

    from phlo_api.api import continuity

    planned = _maintenance_plan(client)

    def unavailable(*args, **kwargs):
        raise ConnectionError("Response lost")

    if failure == "provider":
        # Fail outside the executor's structured result handling, after the
        # core journal has marked submitted. This must never become retryable.
        monkeypatch.setattr(IcebergResource, "compact", unavailable)
    else:
        monkeypatch.setattr(continuity, "audit_operation", unavailable)
    first = _maintenance_apply(client, planned)
    assert first.status_code == (502 if failure == "provider" else 500), first.text
    assert first.json()["error"]["code"] == (
        "apply_outcome_unknown" if failure == "provider" else "mutation_succeeded_audit_failed"
    )
    count = len(maintenance_backend.sql)
    retried = _maintenance_apply(client, planned)
    assert retried.status_code == 409, retried.text
    assert retried.json()["error"]["code"] == "idempotency_outcome_unknown"
    assert len(maintenance_backend.sql) == count


@pytest.mark.parametrize("legacy_state", ["completed", "safe_to_retry"])
def test_maintenance_legacy_token_only_key_fails_closed_without_rebinding(
    client, maintenance_backend, tmp_path, legacy_state
):
    maintenance_backend.revision = 0
    planned = _maintenance_plan(client, ref="branch_a")
    applied = _maintenance_apply(client, planned, "legacy-key")
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "succeeded"
    database = tmp_path / ".phlo" / "state" / "operations.sqlite"
    # Preserve a real provider response, but restore the historical token-only
    # binding. Even a retry-authorized old key cannot establish the new identity.
    with closing(sqlite3.connect(database)) as conn:
        conn.execute(
            "UPDATE operations SET target=?, exclusion_target=?, state=? WHERE operation=?",
            (planned["plan_token"], planned["plan_token"], legacy_state, "maintenance.apply"),
        )
        conn.commit()
        before = conn.execute("SELECT target, state, response_json FROM operations").fetchall()
    count = len(maintenance_backend.sql)
    audit_path = tmp_path / ".phlo" / "audit" / "operations.jsonl"
    audit = audit_path.read_bytes()
    with closing(authenticated_client("admin")) as reopened:
        refused = _maintenance_apply(reopened, planned, "legacy-key")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "idempotency_key_conflict"
    assert len(maintenance_backend.sql) == count
    assert audit_path.read_bytes() == audit
    with closing(sqlite3.connect(database)) as conn:
        assert (
            conn.execute("SELECT target, state, response_json FROM operations").fetchall() == before
        )


@pytest.mark.parametrize("phase,state", [("preflight", "failed"), ("submission", "unknown")])
def test_maintenance_real_provider_failure_evidence_owns_replay_fence(
    client, maintenance_backend, journal_dir, phase, state
):
    backend = maintenance_backend
    planned = _maintenance_plan(client)
    backend.failure = phase
    first = _maintenance_apply(client, planned)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "failed"
    assert first.json()["failure"]["outcome"] == (
        "unknown" if state == "unknown" else "not_submitted"
    )
    entry = FileOperationJournalStore(journal_dir).read(planned["operation_id"])
    assert entry.state == state
    assert entry.result["failure"] == first.json()["failure"]
    verified = client.get(f"/api/v1/continuity/verifications/{planned['operation_id']}")
    assert verified.json()["replay_blocked"] is (state == "unknown")
    count = len(backend.sql)
    assert _maintenance_apply(client, planned).json() == first.json()
    assert _maintenance_apply(client, planned, "other-key").status_code == 409
    assert len(backend.sql) == count
    backend.revision += 1
    fresh = _maintenance_plan(client)
    result = _maintenance_apply(client, fresh, "fresh-key")
    assert result.status_code == (409 if state == "unknown" else 200), result.text
    if state == "unknown":
        assert len(backend.sql) == count


@pytest.mark.parametrize("custom", [False, True])
def test_maintenance_expiry_replays_real_plan_parameters(client, maintenance_backend, custom):
    options = (
        {
            "catalog": "iceberg_review",
            "retention_hours": 720,
            "retain_last": 2,
            "max_affected_objects": 17,
            "max_affected_bytes": 123456,
        }
        if custom
        else {}
    )
    planned = _maintenance_plan(client, "snapshot_expiry", ref="review", **options)
    assert planned["plan"]["operation"] == "expire_snapshots"
    assert planned["operation_id"].startswith("snapshot_expiry:raw.events:review:")
    parameters = planned["plan"]["planned"]
    assert parameters["retention_hours"] == (720 if custom else 168)
    assert parameters["retain_last"] == (2 if custom else 5)
    assert parameters["max_affected_objects"] == (17 if custom else 1000)
    assert parameters["max_affected_bytes"] == (123456 if custom else 1 << 30)
    assert maintenance_backend.sql == []
    applied = _maintenance_apply(client, planned)
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == ("succeeded" if custom else "noop"), applied.text
    assert applied.json()["operation_id"] == planned["operation_id"]
    assert applied.json()["planned"]["retention_hours"] == parameters["retention_hours"]
    assert applied.json()["planned"]["retain_last"] == parameters["retain_last"]
    if custom:
        assert maintenance_backend.sql[-1] == (
            "review",
            'ALTER TABLE "raw"."events" EXECUTE expire_snapshots(retention_threshold => \'720h\')',
        )
    else:
        assert maintenance_backend.sql == []


@pytest.mark.parametrize("hours", [0, -1])
def test_maintenance_real_provider_rejects_stale_revision_and_unsafe_retention(
    client, maintenance_backend, hours
):
    maintenance_backend.revision = 0
    stale = _maintenance_plan(client)
    maintenance_backend.revision += 1
    refused = _maintenance_apply(client, stale)
    assert refused.status_code == 200, refused.text
    assert refused.json()["status"] == "blocked"
    assert refused.json()["failure"]["code"] == "concurrent_change_detected"
    unsafe = _maintenance_plan(client, "snapshot_expiry", retention_hours=hours)
    assert unsafe["plan"]["accepted"] is False
    assert unsafe["plan"]["failure"]["code"] == "retention_floor_violation"
    applied = _maintenance_apply(client, unsafe, "unsafe")
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "blocked"
    assert applied.json()["planned"]["retention_hours"] == hours
    assert maintenance_backend.sql == []


def test_maintenance_plan_under_the_safe_floor_is_not_refused(client, maintenance_backend):
    short = _maintenance_plan(client, "snapshot_expiry", retention_hours=1)
    failure = short["plan"].get("failure") or {}
    assert failure.get("code") != "retention_floor_violation"


# --- canonical verification -------------------------------------------------


def test_verification_reports_expired_claim_receipt_as_replay_blocked(
    client, journal_dir: Path
) -> None:
    owner = OperationJournal(FileOperationJournalStore(journal_dir))
    binding = {
        "subject": "operator",
        "action": "restore.apply",
        "target": "expired-target",
        "plan_token": "plan",
    }
    owner.claim(operation_id="expired-claim", claim_expiry="2000-01-01T00:00:00+00:00", **binding)
    owner.claim(operation_id="replacement", **binding)

    response = client.get("/api/v1/continuity/verifications/expired-claim")

    assert response.status_code == 200
    assert response.json()["state"] == "failed"
    assert response.json()["result"]["failure"]["reason"] == "claim_expired"
    assert response.json()["replay_blocked"] is True


# --- adapter boundary -------------------------------------------------------


def test_adapter_has_no_provider_cli_or_subprocess_code() -> None:
    from phlo_api.api import continuity

    source = Path(continuity.__file__).read_text(encoding="utf-8")
    forbidden = (
        "phlo_postgres",
        "phlo_nessie",
        "phlo_iceberg",
        "phlo_minio",
        "phlo_trino",
        "phlo_dagster",
        "phlo.cli",
        "subprocess",
        "import click",
        "from click",
    )
    assert not [needle for needle in forbidden if needle in source]


def test_maintenance_apply_refuses_an_expired_plan(client, maintenance_backend, monkeypatch):
    from datetime import timedelta

    from phlo.operations import maintenance

    maintenance_backend.revision = 0
    monkeypatch.setattr(maintenance, "MAINTENANCE_PLAN_TTL", timedelta(seconds=-1))
    planned = _maintenance_plan(client)
    refused = _maintenance_apply(client, planned, "expired")
    assert refused.status_code == 400, refused.text
    assert refused.json()["error"]["code"] == "plan_expired"
    assert maintenance_backend.sql == []
