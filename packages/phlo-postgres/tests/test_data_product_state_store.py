"""Tests for the provider-owned durable data product state store.

The store under test is ``phlo.data_product_state
.SettingsDataProductStateStore``: the transactional, project-scoped
settings-backed store. Tests run it over a file-locked
settings double so the two-process proof drives real operating-system
processes through the same serialized ``mutate`` transaction the PostgreSQL
backend provides with advisory row locks.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from _data_product_test_backends import FileLockSettingsStore
from _data_product_worker import NoEvidence
from phlo.data_product import (
    CandidateRecord,
    DataProductPolicy,
    DataProductRecord,
    DataProductService,
    StaticPolicySource,
    TransitionRequest,
    TransitionStatus,
    state_store_namespace,
)
from phlo.data_product.models import PublicationState, ReviewState
from phlo.data_product.store import StoreWrite, StoreWriteStatus
from phlo.data_product_state import SettingsDataProductStateStore
from phlo.plugins.observatory_settings import SettingsScope, StorageCorruptionError

from phlo_postgres.data_product_state_store import (
    DataProductStateStoreProvider,
    get_data_product_state_stores,
)
from phlo_postgres.plugin import PostgresResourceProvider

WORKER = Path(__file__).parent / "_data_product_worker.py"


def make_store(path: Path, project_root: str = "/projects/demo") -> SettingsDataProductStateStore:
    return SettingsDataProductStateStore(
        settings_store=FileLockSettingsStore(path),
        namespace=state_store_namespace(project_root),
    )


def draft_record(product_id: str = "gold.demo") -> DataProductRecord:
    return DataProductRecord(product_id=product_id, table_id=product_id, publication_state="draft")


# ---------------------------------------------------------------------------
# Capability registration
# ---------------------------------------------------------------------------


def test_get_data_product_state_stores_returns_capability_spec() -> None:
    specs = get_data_product_state_stores()
    assert len(specs) == 1
    assert specs[0].name == "postgres"
    assert isinstance(specs[0].provider, DataProductStateStoreProvider)


def test_resource_provider_exposes_data_product_state_store() -> None:
    specs = PostgresResourceProvider().get_data_product_state_stores()
    assert len(specs) == 1
    assert isinstance(specs[0].provider, DataProductStateStoreProvider)


# ---------------------------------------------------------------------------
# Compare-and-set semantics
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("expected_states", [False, True])
def test_service_receipts_replay_after_restart(tmp_path: Path, expected_states: bool) -> None:
    from dataclasses import replace

    path = tmp_path / "state.json"
    store = make_store(path)
    service = DataProductService(
        store=store,
        evidence_source=NoEvidence(),
        policy_source=StaticPolicySource(DataProductPolicy(policy_version="test-policy")),
    )
    requests = [
        TransitionRequest(
            resource_id=resource_id,
            action=action,
            action_id=action,
            expected_state=state if expected_states else None,
        )
        for resource_id, action, state in (
            ("candidate:gold.demo", "claim", "open"),
            ("candidate:gold.demo", "review", "claimed"),
            ("candidate:gold.demo", "promote", "review"),
            ("gold.demo", "publish", "draft"),
            ("gold.demo", "retire", "published"),
        )
    ]
    for request in requests:
        first = service.transition(request)
        assert first.status is TransitionStatus.COMMITTED
        service = DataProductService(
            store=make_store(path),
            evidence_source=NoEvidence(),
            policy_source=StaticPolicySource(DataProductPolicy(policy_version="changed-policy")),
        )
        replay = service.transition(request)
        assert replay.status is TransitionStatus.REPLAYED
        assert replay.after_state == first.after_state
        assert replay.record == first.record
        conflict = service.transition(replace(request, expected_state="different-state"))
        assert conflict.status is TransitionStatus.CONFLICT
        assert "different request" in conflict.message
        assert service.record(first.record.product_id) == first.record

    assert store.committed_action("candidate:gold.demo", "promote") is not None
    assert store.committed_action("gold.demo", "promote") is None
    assert service.record("candidate:gold.demo").current_state == "promoted"
    assert service.record("gold.demo").current_state == "retired"
    assert [event.outcome for event in store.audit_events()] == [
        "committed",
        "replayed",
        "conflict",
    ] * 5


def test_compare_and_set_commits_and_replays(tmp_path: Path) -> None:
    store = make_store(tmp_path / "state.json")
    write = StoreWrite(record_id="gold.demo", expected_state="open", next_record=draft_record())
    first = store.compare_and_set(
        resource_id="gold.demo",
        writes=(write,),
        action_id="a1",
        action="promote",
        fingerprint="fp-1",
    )
    assert first.status is StoreWriteStatus.COMMITTED

    replay = store.compare_and_set(
        resource_id="gold.demo",
        writes=(write,),
        action_id="a1",
        action="promote",
        fingerprint="fp-1",
    )
    assert replay.status is StoreWriteStatus.REPLAYED
    assert replay.committed_fingerprint == "fp-1"

    conflict = store.compare_and_set(
        resource_id="gold.demo",
        writes=(write,),
        action_id="a1",
        action="promote",
        fingerprint="fp-2",
    )
    assert conflict.status is StoreWriteStatus.ACTION_CONFLICT

    assert store.committed_action("gold.demo", "a1").fingerprint == "fp-1"
    assert store.committed_action("gold.demo", "a2") is None


def test_compare_and_set_fails_on_precondition_mismatch(tmp_path: Path) -> None:
    store = make_store(tmp_path / "state.json")
    stale = StoreWrite(record_id="gold.demo", expected_state="open", next_record=draft_record())
    store.compare_and_set(
        resource_id="gold.demo", writes=(stale,), action_id="a1", action="promote", fingerprint="fp"
    )
    moved = StoreWrite(
        record_id="gold.demo",
        expected_state="open",
        next_record=DataProductRecord(
            product_id="gold.demo", table_id="gold.demo", publication_state="published"
        ),
    )
    result = store.compare_and_set(
        resource_id="gold.demo",
        writes=(moved,),
        action_id="a2",
        action="publish",
        fingerprint="fp2",
    )
    assert result.status is StoreWriteStatus.PRECONDITION_FAILED


def test_promote_writes_both_records_atomically(tmp_path: Path) -> None:
    store = make_store(tmp_path / "state.json")
    table_id = "gold.demo"
    # Seed the candidate in review, the promote pre-state.
    seed = CandidateRecord(product_id=f"candidate:{table_id}", table_id=table_id, state="review")
    store.compare_and_set(
        resource_id=f"candidate:{table_id}",
        writes=(
            StoreWrite(record_id=f"candidate:{table_id}", expected_state="open", next_record=seed),
        ),
        action_id="review-1",
        action="review",
        fingerprint="review-fp",
    )
    writes = (
        StoreWrite(
            record_id=f"candidate:{table_id}",
            expected_state="review",
            next_record=CandidateRecord(
                product_id=f"candidate:{table_id}",
                table_id=table_id,
                state=ReviewState.PROMOTED.value,
                promoted_product_id=table_id,
                publication_state="draft",
            ),
        ),
        StoreWrite(
            record_id=table_id,
            expected_state="open",
            next_record=DataProductRecord(
                product_id=table_id, table_id=table_id, publication_state="draft"
            ),
        ),
    )
    result = store.compare_and_set(
        resource_id=f"candidate:{table_id}",
        writes=writes,
        action_id="p1",
        action="promote",
        fingerprint="fp",
    )
    assert result.status is StoreWriteStatus.COMMITTED
    assert len(result.records) == 2
    assert store.load(f"candidate:{table_id}").state == ReviewState.PROMOTED.value
    assert store.load(table_id).current_state == "draft"


def test_append_audit_and_audit_events_are_durable(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = make_store(path)
    from phlo.data_product import TransitionAuditEvent

    store.append_audit(
        TransitionAuditEvent(
            actor="alice",
            scope="lakehouse:operate",
            action_id="a1",
            resource_id="gold.demo",
            action="publish",
            before_state="draft",
            after_state="published",
            outcome="committed",
        )
    )
    # A fresh instance over the same backend observes the same audit stream.
    reloaded = make_store(path)
    assert len(reloaded.audit_events()) == 1
    assert reloaded.audit_events()[0].actor == "alice"


def test_corrupt_payload_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    backend = FileLockSettingsStore(path)
    namespace = state_store_namespace("/projects/demo")
    backend.put(SettingsScope.GLOBAL, namespace, {"schema_version": 99, "records": {}})
    store = SettingsDataProductStateStore(settings_store=backend, namespace=namespace)
    with pytest.raises(StorageCorruptionError):
        store.load("gold.demo")


# ---------------------------------------------------------------------------
# Restart persistence
# ---------------------------------------------------------------------------


def test_state_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = make_store(path)
    store.compare_and_set(
        resource_id="gold.demo",
        writes=(
            StoreWrite(record_id="gold.demo", expected_state="open", next_record=draft_record()),
        ),
        action_id="a1",
        action="promote",
        fingerprint="fp",
    )
    reloaded = make_store(path)
    record = reloaded.load("gold.demo")
    assert record is not None
    assert record.current_state == "draft"
    assert reloaded.committed_action("gold.demo", "a1") is not None


# ---------------------------------------------------------------------------
# Two-process atomicity
# ---------------------------------------------------------------------------


def _run_worker(state_file: Path, project_root: str, action_id: str, expected: str) -> dict:
    result = subprocess.run(
        [
            sys.executable,
            str(WORKER),
            "--state-file",
            str(state_file),
            "--project-root",
            project_root,
            "--action-id",
            action_id,
            "--expected-state",
            expected,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_two_processes_race_one_publication_transition(tmp_path: Path) -> None:
    """Two workers race the same publish: one commit, one replay, one truth."""
    state_file = tmp_path / "shared-state.json"
    project_root = str(tmp_path / "project")

    # Seed the draft data product the way a first worker's promote would.
    seed = make_store(state_file, project_root)
    seed.compare_and_set(
        resource_id="gold.demo",
        writes=(
            StoreWrite(record_id="gold.demo", expected_state="open", next_record=draft_record()),
        ),
        action_id="promote-1",
        action="promote",
        fingerprint="promote-fp",
    )

    workers = [
        subprocess.Popen(
            [
                sys.executable,
                str(WORKER),
                "--state-file",
                str(state_file),
                "--project-root",
                project_root,
                "--action-id",
                "publish-1",
                "--expected-state",
                "",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    outputs = []
    for worker in workers:
        stdout, stderr = worker.communicate(timeout=60)
        assert worker.returncode == 0, stderr
        outputs.append(json.loads(stdout.strip().splitlines()[-1]))

    statuses = sorted(outcome["status"] for outcome in outputs)
    assert statuses == ["committed", "replayed"], outputs
    assert {outcome["observed_state"] for outcome in outputs} == {"published"}

    # One canonical state after restart: a fresh store instance reads the
    # durable record, not any worker's memory.
    final = make_store(state_file, project_root)
    record = final.load("gold.demo")
    assert record.current_state == PublicationState.PUBLISHED.value
    events = final.audit_events()
    outcomes = sorted(event.outcome for event in events if event.action == "publish")
    assert outcomes == ["committed", "replayed"]


def test_a_project_has_one_record_on_the_host_and_in_a_container(tmp_path: Path) -> None:
    """The folder has another path in a container, so the name says which project it is."""
    for folder in ("host", "app", "other"):
        (tmp_path / folder).mkdir()
        name = "other" if folder == "other" else "shop"
        (tmp_path / folder / "phlo.yaml").write_text(f"name: {name}\n", encoding="utf-8")

    provider = DataProductStateStoreProvider()
    host, app, other = (
        provider.store(str(tmp_path / folder))._namespace for folder in ("host", "app", "other")
    )

    assert host == app != other
