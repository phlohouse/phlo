"""Stateful Hypothesis machine for the durable WAP launch and promotion report lifecycle."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING, Any

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from phlo.orchestrators.wap import launch as wap_launch
from phlo.orchestrators.wap.launch import WapStatus, write_wap_report
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_TERMINAL = {
    WapStatus.PROMOTED.value,
    WapStatus.FAILED.value,
    WapStatus.CANCELLED.value,
    WapStatus.REJECTED.value,
}
_LAUNCH_ORDER = (
    WapStatus.PREPARED,
    WapStatus.SUBMITTING,
    WapStatus.LAUNCH_UNKNOWN,
    WapStatus.REJECTED,
    WapStatus.LAUNCHED,
)
_ALLOWED_LAUNCH_NEXT: dict[str | None, frozenset[str]] = {
    None: frozenset(s.value for s in _LAUNCH_ORDER),
    "branch_created": frozenset(
        {"branch_created", "launch_submitting", "launch_ambiguous", "launch_rejected", "launched"}
    ),
    "launch_submitting": frozenset(
        {"launch_submitting", "launch_ambiguous", "launch_rejected", "launched"}
    ),
    "launch_ambiguous": frozenset({"launch_ambiguous", "launch_rejected", "launched"}),
    "launch_rejected": frozenset({"launch_rejected"}),
    "launched": frozenset({"launched"}),
}


class WapReportLifecycleMachine(RuleBasedStateMachine):
    """Drive real ``write_wap_report`` transitions on disk against the WAP safety invariants."""

    def __init__(self, evidence_dir: Path) -> None:
        super().__init__()
        self.evidence = WapEvidence(evidence_dir)
        self.run_id = "wap-run-001"
        self.branch = "pipeline-run-abc123"
        # Model state
        self.version = 0
        self.status: str | None = None
        self.launch_state: str | None = None
        self.publication_state: str | None = None
        self.merge_state: str | None = None
        self.source_deleted: bool | None = None
        self.delivery_complete = False

    def _read_report(self) -> dict[str, Any] | None:
        try:
            snapshot = self.evidence.read_report_snapshot(self.run_id, strict=True)
        except FileNotFoundError:
            return None
        return None if snapshot is None else snapshot[1]

    @precondition(lambda self: self.version == 0)
    @rule()
    def prepare_launch(self) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=0,
            status=WapStatus.PREPARED,
            branch=self.branch,
            strategy="branch",
            launch_manifest_checksum="sha256:manifest1",
        )
        assert ok is True
        self.version = 1
        self.status = WapStatus.PREPARED.value
        self.launch_state = WapStatus.PREPARED.value

    @precondition(lambda self: self.version > 0)
    @rule(next_status=st.sampled_from(_LAUNCH_ORDER))
    def try_launch_transition(self, next_status: WapStatus) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            status=next_status,
        )
        expected = (
            (self.status not in _TERMINAL or next_status.value == self.status)
            and self.publication_state is None
            and not (self.status == WapStatus.LAUNCHED.value and next_status != WapStatus.LAUNCHED)
            and next_status.value in _ALLOWED_LAUNCH_NEXT[self.launch_state]
            and not (self.merge_state == "merged" and next_status == WapStatus.REJECTED)
        )
        assert ok is expected, (
            f"launch transition {self.launch_state} -> {next_status.value} "
            f"(status={self.status}, pub={self.publication_state}, merge={self.merge_state}): "
            f"got {ok}, expected {expected}"
        )
        if expected:
            if next_status.value != self.status or self.launch_state != next_status.value:
                self.version += 1
            self.status = next_status.value
            self.launch_state = next_status.value

    @precondition(lambda self: self.version > 0)
    @rule(
        pub_status=st.sampled_from(
            [WapStatus.PENDING, WapStatus.BLOCKED, WapStatus.PUBLICATION_FAILED]
        )
    )
    def try_publication_progress(self, pub_status: WapStatus) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            status=pub_status,
        )
        blocked_after_merge = self.merge_state == "merged" and pub_status in {
            WapStatus.BLOCKED,
            WapStatus.PUBLICATION_FAILED,
        }
        expected = self.status not in _TERMINAL and not blocked_after_merge
        assert ok is expected, (
            f"publication transition {self.publication_state} -> {pub_status.value} "
            f"(status={self.status}, merge={self.merge_state}): got {ok}, expected {expected}"
        )
        if expected:
            if pub_status.value != self.status or self.publication_state != pub_status.value:
                self.version += 1
            self.status = pub_status.value
            self.publication_state = pub_status.value

    @precondition(lambda self: self.version > 0)
    @rule()
    def record_merge_receipt(self) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            merge_state="merged",
            source_hash="h_src_1",
            target_branch="main",
            target_hash_before="h_tgt_0",
            target_hash_after="h_tgt_1",
        )
        if ok and self.merge_state != "merged":
            self.version += 1
            self.merge_state = "merged"

    @precondition(lambda self: self.version > 0)
    @rule(deleted=st.booleans())
    def record_cleanup(self, deleted: bool) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            source_deleted=deleted,
            status=WapStatus.CLEANED if deleted else WapStatus.CLEANUP_PENDING,
        )
        # Cleanup cannot regress from True -> False once cleanup_complete.
        if self.source_deleted is True and not deleted:
            assert ok is False
            return
        if ok:
            if self.source_deleted != deleted:
                self.version += 1
            self.source_deleted = deleted

    @precondition(lambda self: self.version > 0)
    @rule()
    def try_promote(self) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            status=WapStatus.PROMOTED,
        )
        can_promote = (
            self.merge_state == "merged"
            and self.source_deleted is True
            and (self.status not in _TERMINAL or self.status == WapStatus.PROMOTED.value)
        )
        assert ok is can_promote
        if ok and self.status != WapStatus.PROMOTED.value:
            self.version += 1
            self.status = WapStatus.PROMOTED.value
            self.publication_state = WapStatus.PROMOTED.value

    @precondition(lambda self: self.version > 0)
    @rule(terminal=st.sampled_from([WapStatus.FAILED, WapStatus.CANCELLED]))
    def try_fail_or_cancel(self, terminal: WapStatus) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            status=terminal,
        )
        if self.status in _TERMINAL and self.status != terminal.value:
            assert ok is False
            return
        if self.merge_state == "merged":
            assert ok is False
            return
        assert ok is True
        if self.status != terminal.value:
            self.version += 1
            self.status = terminal.value

    @precondition(lambda self: self.version > 0)
    @rule()
    def try_delivery_complete(self) -> None:
        ok = write_wap_report(
            self.run_id,
            expected_version=self.version,
            delivery_complete=True,
        )
        # Evidence delivery can NEVER complete before status == promoted.
        if self.status != WapStatus.PROMOTED.value:
            assert ok is False
            return
        assert ok is True
        if not self.delivery_complete:
            self.version += 1
            self.delivery_complete = True

    @precondition(lambda self: self.version > 0)
    @rule()
    def stale_expected_version_is_rejected(self) -> None:
        assert (
            write_wap_report(
                self.run_id,
                expected_version=self.version - 1,
                status=WapStatus.PENDING,
            )
            is False
        )

    @precondition(lambda self: self.version > 0)
    @rule()
    def mutating_immutable_identity_is_rejected(self) -> None:
        assert (
            write_wap_report(
                self.run_id,
                expected_version=self.version,
                branch="pipeline-run-hijacked",
            )
            is False
        )

    @invariant()
    def durable_report_matches_model(self) -> None:
        report = self._read_report()
        if self.version == 0:
            assert report is None
            return
        assert report is not None
        assert report["version"] == self.version
        assert report["status"] == self.status
        assert report["branch"] == self.branch
        if self.delivery_complete:
            assert report["status"] == WapStatus.PROMOTED.value
            assert report.get("delivery_complete") is True


def test_wap_report_lifecycle_stateful_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise arbitrary valid and invalid WAP lifecycle commands on real disk reports."""
    run_number = 0

    def factory() -> WapReportLifecycleMachine:
        nonlocal run_number
        run_number += 1
        root = tmp_path / f"wap-{run_number}"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        machine = WapReportLifecycleMachine(root)
        monkeypatch.setattr(wap_launch, "_evidence", lambda: machine.evidence)
        return machine

    examples = 30 if settings.default.max_examples <= 100 else settings.default.max_examples
    run_state_machine_as_test(
        factory,
        settings=settings(max_examples=examples, stateful_step_count=18),
    )
