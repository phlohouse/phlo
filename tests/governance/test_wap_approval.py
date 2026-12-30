"""The approve= policy: declaration tags and write-once decisions on WAP candidates."""

from __future__ import annotations

import json
import threading
from typing import TYPE_CHECKING

import pytest

from phlo.exceptions import PhloConfigError
from phlo.wap_approval import (
    APPROVAL_TAG,
    ApprovalConflict,
    ApprovalError,
    WapApprovals,
    approval_tags,
    awaiting_candidate,
    decide,
    model_approval,
    pending_approvals,
    requires_approval,
)

if TYPE_CHECKING:
    from pathlib import Path


def _held_report(root: Path, run_id: str = "run-1", candidate: str = "hash-1", **overrides) -> None:
    reports = root / ".phlo" / "wap-reports"
    reports.mkdir(parents=True, exist_ok=True)
    report = {
        "run_id": run_id,
        "dagster_run_id": f"dagster-{run_id}",
        "branch": f"pipeline-run-{run_id}",
        "target_branch": "main",
        "status": "promotion_blocked",
        "failure_reason": "approval_required",
        "updated_at": "2026-12-08T06:00:00+00:00",
        "approval": {
            "required": True,
            "required_by": ["asset:dlt_orders"],
            "requested_at": "2026-12-08T06:00:00+00:00",
            "state": "awaiting",
            "candidate": candidate,
        },
        **overrides,
    }
    (reports / f"{run_id}.json").write_text(json.dumps(report))


def test_approval_tags_are_opt_in_and_strictly_boolean() -> None:
    assert approval_tags(False) == {}
    assert approval_tags(True) == {APPROVAL_TAG: "required"}
    assert requires_approval(approval_tags(True))
    assert not requires_approval({})
    assert not requires_approval(None)
    with pytest.raises(PhloConfigError, match="approve must be True or False"):
        # reason: deliberately passes a non-boolean to prove it is refused.
        approval_tags("yes")  # type: ignore[arg-type]


def test_sql_models_ask_for_approval_by_tag_or_meta() -> None:
    assert model_approval(tags=["phlo:approve"]) == {APPROVAL_TAG: "required"}
    assert model_approval(meta={"phlo": {"approve": True}}) == {APPROVAL_TAG: "required"}
    assert model_approval(tags=["nightly"], meta={"phlo": {"approve": False}}) == {}
    assert model_approval() == {}
    with pytest.raises(PhloConfigError):
        model_approval(meta={"phlo": {"approve": "true"}})


def test_decision_is_written_once_per_candidate(tmp_path: Path) -> None:
    approvals = WapApprovals(tmp_path)
    first = approvals.record(
        "run-1", candidate="hash-1", decision="approved", actor="alice", reason="looks right"
    )
    assert approvals.read("run-1", "hash-1") == first
    assert approvals.read("run-1", "hash-2") is None
    with pytest.raises(ApprovalConflict, match="already approved by alice") as conflict:
        approvals.record("run-1", candidate="hash-1", decision="rejected", actor="bob", reason="no")
    assert conflict.value.existing == first
    # A changed candidate needs its own decision.
    approvals.record("run-1", candidate="hash-2", decision="rejected", actor="bob", reason="no")


def test_concurrent_decisions_in_one_process_leave_one_whole_record(tmp_path: Path) -> None:
    approvals = WapApprovals(tmp_path)
    barrier = threading.Barrier(8)
    outcomes: list[str] = []

    def decide_once(index: int) -> None:
        barrier.wait()
        try:
            approvals.record(
                "run-1",
                candidate="hash-1",
                decision="approved" if index % 2 else "rejected",
                actor=f"user-{index}",
                reason="x" * (index * 200 + 1),
            )
            outcomes.append("won")
        except ApprovalConflict:
            outcomes.append("conflict")

    threads = [threading.Thread(target=decide_once, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert outcomes.count("won") == 1
    record = approvals.read("run-1", "hash-1")
    assert record is not None
    assert record.reason == "x" * (int(record.actor.split("-")[1]) * 200 + 1)
    assert [p.name for p in approvals.path("run-1", "hash-1").parent.iterdir()] == [
        approvals.path("run-1", "hash-1").name
    ]


def test_rejection_needs_a_reason_and_identity(tmp_path: Path) -> None:
    approvals = WapApprovals(tmp_path)
    with pytest.raises(ApprovalError, match="reason"):
        approvals.record("run-1", candidate="c", decision="rejected", actor="bob")
    with pytest.raises(ApprovalError, match="identity"):
        approvals.record("run-1", candidate="c", decision="approved", actor=" ")
    with pytest.raises(ApprovalError, match="Invalid WAP run ID"):
        approvals.record("../escape", candidate="c", decision="approved", actor="bob")


def test_damaged_decision_is_refused_not_read_as_absent(tmp_path: Path) -> None:
    approvals = WapApprovals(tmp_path)
    approvals.record("run-1", candidate="hash-1", decision="approved", actor="alice")
    path = approvals.path("run-1", "hash-1")
    payload = json.loads(path.read_text())
    path.write_text(json.dumps({**payload, "candidate": "other"}))
    with pytest.raises(ApprovalError, match="does not match"):
        approvals.read("run-1", "hash-1")
    path.write_text("{not json")
    with pytest.raises(ApprovalError, match="damaged"):
        approvals.read("run-1", "hash-1")


def test_decide_binds_to_the_candidate_the_run_waits_on(tmp_path: Path) -> None:
    _held_report(tmp_path)
    with pytest.raises(ApprovalError, match="changed since it was reviewed"):
        decide(tmp_path, "run-1", decision="approved", actor="alice", expected_candidate="hash-0")
    decision = decide(
        tmp_path, "run-1", decision="approved", actor="alice", expected_candidate="hash-1"
    )
    assert decision.candidate == "hash-1"
    assert WapApprovals(tmp_path).read("run-1", "hash-1") == decision


def test_decide_refuses_runs_that_are_not_held(tmp_path: Path) -> None:
    with pytest.raises(ApprovalError, match="No WAP run"):
        decide(tmp_path, "missing", decision="approved", actor="alice")
    _held_report(tmp_path, status="promoted", failure_reason=None)
    with pytest.raises(ApprovalError, match="not waiting for approval"):
        decide(tmp_path, "run-1", decision="approved", actor="alice")


def test_pending_lists_only_held_runs(tmp_path: Path) -> None:
    _held_report(tmp_path, "run-1")
    _held_report(tmp_path, "run-2", failure_reason="approval_stale")
    _held_report(tmp_path, "run-3", status="promoted")
    items = pending_approvals(tmp_path)
    assert {item["run_id"]: item["stale"] for item in items} == {"run-1": False, "run-2": True}
    assert items[0]["required_by"] == ["asset:dlt_orders"]


def test_awaiting_candidate_needs_a_held_awaiting_report() -> None:
    assert awaiting_candidate(None) is None
    held = {
        "status": "promotion_blocked",
        "failure_reason": "approval_required",
        "approval": {"state": "awaiting", "candidate": "c"},
    }
    assert awaiting_candidate(held) == "c"
    assert awaiting_candidate({**held, "failure_reason": "asset_checks_failed"}) is None
    assert awaiting_candidate({**held, "approval": {"state": "approved", "candidate": "c"}}) is None


def test_publish_declarations_carry_the_policy() -> None:
    from phlo.flow import clear_publish_assets, get_publish_assets, publish

    clear_publish_assets()

    @publish(table="gold.revenue", approve=True)
    def revenue() -> None:
        """Revenue for finance."""

    @publish(table="gold.visits")
    def visits() -> None:
        """Visits."""

    tags = {spec.metadata["table"]: spec.tags.get(APPROVAL_TAG) for spec in get_publish_assets()}
    clear_publish_assets()
    assert tags == {"gold.revenue": "required", "gold.visits": None}
