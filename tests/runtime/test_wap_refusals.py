"""A staged run is published only when everything about it is known; else it waits, and says why."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from phlo.orchestrators.wap import promotion
from phlo.orchestrators.wap.promotion import write_wap_report
from phlo.plugins.observatory_settings import OperationalSettings, StorageUnavailableError
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from pathlib import Path

BRANCH = "pipeline-run-r1"
OLD = datetime.now(UTC) - timedelta(days=3)


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return tmp_path


class Wap:
    """One staged run that would be published, until a test takes something away."""

    def __init__(self, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.project, self.patch = project, monkeypatch
        self.catalog, self.engine = MagicMock(), MagicMock()
        self.catalog.get_branch_hash.side_effect = {"main": "old", BRANCH: "new"}.get
        self.run = SimpleNamespace(
            run_id="d1", status="SUCCESS", tags={"phlo/run_id": "r1", "phlo/wap_branch": BRANCH}
        )
        self.seen: list[dict[str, Any]] = []
        self.published: list[str] = []
        self.checks_passed, self.decision, self.governance = True, "q1", OperationalSettings()
        write_wap_report("r1", status="branch_created", branch=BRANCH, strategy="branch")
        for name, value in {
            "_migrate_launch_hashes": lambda _run: SimpleNamespace(report=self.report()),
            "_check_wap_run_context": lambda *_a: True,
            "_publication_target": lambda _run: "main",
            "_all_checks_passed": lambda *_a: self.checks_passed,
            "_quality_evidence": lambda *_a, **_k: (self.decision, {}),
            "_emit_wap_observation": lambda **said: self.seen.append(said),
            "get_operational_settings": self._settings,
            "_promote_branch": self._publish,
        }.items():
            monkeypatch.setattr(promotion, name, value)

    def _settings(self) -> OperationalSettings:
        if isinstance(self.governance, Exception):
            raise self.governance
        return self.governance

    def _publish(self, _run: Any, *_args: Any, **_kwargs: Any) -> tuple[int, int]:
        self.published.append(BRANCH)
        return 1, 0

    def report(self) -> dict[str, Any]:
        report = WapEvidence(self.project).read_report("r1")
        assert report is not None
        return report

    def set(self, **values: Any) -> None:
        path = self.project / ".phlo/wap-reports/r1.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **values}))

    def promote(self, strategy: str = "branch") -> tuple[int, int]:
        store = SimpleNamespace(orchestrator="dbos")
        return promotion._promote_terminal_run(self.run, store, strategy, self.catalog, self.engine)


@pytest.fixture
def wap(project: Path, monkeypatch: pytest.MonkeyPatch) -> Wap:
    return Wap(project, monkeypatch)


# -- before anything is published -------------------------------------------------------------------


def test_a_good_run_is_published(wap: Wap) -> None:
    assert wap.promote() == (1, 0)
    assert wap.published == [BRANCH]


@pytest.mark.parametrize("branch", [None, "someones-work"])
def test_a_run_without_a_branch_of_phlos_is_nothing_to_publish(wap: Wap, branch: Any) -> None:
    wap.run.tags = {"phlo/run_id": "r1"} | ({"phlo/wap_branch": branch} if branch else {})
    before = wap.report()
    assert wap.promote() == (0, 0)
    assert (wap.published, wap.report()) == ([], before)


def test_a_run_whose_launch_is_not_proven_is_blocked(wap: Wap) -> None:
    wap.patch.setattr(promotion, "_migrate_launch_hashes", lambda _run: None)
    assert wap.promote() == (0, 1)
    assert wap.published == []
    assert wap.report()["failure_reason"] == "launch_manifest_or_immutable_tags_invalid"
    # A run that no report belongs to is blocked too, and gets none.
    wap.run.run_id = ""
    assert wap.promote() == (0, 1)


@pytest.mark.parametrize(
    "ended",
    [
        {"status": "promoted", "delivery_complete": True},
        {"cleanup_state": "cleanup_complete"},
        {"cleanup_state": "cleanup_complete", "merge_state": "merge_failed"},
    ],
)
def test_a_run_that_has_ended_is_left_as_it_is(wap: Wap, ended: dict[str, Any]) -> None:
    wap.set(**ended)
    before = wap.report()
    assert wap.promote() == (0, 0)
    assert (wap.published, wap.report()) == ([], before)


def test_a_run_of_another_project_is_blocked(wap: Wap) -> None:
    wap.patch.setattr(promotion, "_check_wap_run_context", lambda *_a: False)
    assert (wap.promote(), wap.published) == ((0, 1), [])


def test_a_run_of_another_strategy_is_not_published_with_the_wrong_catalogue(wap: Wap) -> None:
    assert wap.promote("snapshot") == (0, 1)
    assert wap.published == []
    assert (wap.report()["status"], wap.report()["failure_reason"]) == (
        "promotion_blocked",
        "wap_strategy_mismatch",
    )
    assert wap.catalog.mock_calls == []


@pytest.mark.parametrize(("status", "said"), [("FAILURE", "failed"), ("CANCELED", "cancelled")])
def test_a_run_that_failed_keeps_its_branch(wap: Wap, status: str, said: str) -> None:
    wap.run.status = status
    assert wap.promote() == (0, 1)
    assert (wap.report()["status"], wap.report()["failure_reason"]) == (said, f"dbos_run_{said}")
    wap.catalog.delete_branch.assert_not_called()
    wap.engine.drop_ref_query_catalog.assert_called_once_with(BRANCH)


def test_a_failure_that_could_not_be_written_down_is_looked_at_again(wap: Wap) -> None:
    wap.run.status = "FAILURE"
    wap.patch.setattr(promotion, "write_wap_report", lambda *_a, **_k: False)
    assert wap.promote() == (0, 0)


# -- checks ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("passed", [True, False])
def test_checks_without_evidence_publish_nothing(wap: Wap, passed: bool) -> None:
    wap.checks_passed, wap.decision = passed, None
    assert wap.promote() == (0, 1)
    assert wap.published == []
    assert (wap.report()["status"], wap.report()["failure_reason"]) == (
        "promotion_blocked",
        "quality_evidence_unavailable",
    )
    [seen] = wap.seen
    assert (seen["status"], seen["merge_outcome"]) == (
        "incomplete",
        "skipped_quality_evidence_unavailable",
    )
    assert (seen["source_hash"], seen["target_hash"]) == ("new", "old")


def test_failed_checks_block_a_run_and_drop_its_query_catalogue_once(wap: Wap) -> None:
    wap.checks_passed = False
    assert [wap.promote(), wap.promote()] == [(0, 1), (0, 1)]
    assert wap.published == []
    report = wap.report()
    assert (report["failure_reason"], report["source_hash"]) == ("asset_checks_failed", "new")
    assert report["target_hash_before"] == "old"
    assert wap.seen[0]["merge_outcome"] == "rejected_quality"
    assert wap.seen[0]["quality_decision_id"] == "q1"
    wap.catalog.delete_branch.assert_not_called()
    wap.engine.drop_ref_query_catalog.assert_called_once_with(BRANCH)


# -- the project's own rules --------------------------------------------------------------------------


def test_rules_that_cannot_be_read_are_not_taken_for_none(wap: Wap) -> None:
    wap.governance = StorageUnavailableError("gone")
    assert wap.promote() == (0, 1)
    assert wap.published == []
    assert wap.report()["failure_reason"] == "governance_settings_unavailable"
    # When they can be read again the run goes on.
    wap.governance = OperationalSettings()
    assert wap.promote() == (1, 0)


def test_a_second_reviewer_is_waited_for(wap: Wap) -> None:
    wap.governance = OperationalSettings(second_gold_reviewer=True)
    assert wap.promote() == (0, 1)
    assert wap.published == []
    report = wap.report()
    assert report["review_required"] is True
    assert report["failure_reason"] == "independent_gold_review_required"
    assert not report.get("merge_state")


def test_a_publication_that_was_made_is_finished_whatever_the_rules_say_now(wap: Wap) -> None:
    wap.set(merge_state="merged")
    wap.governance = StorageUnavailableError("gone")
    assert wap.promote() == (1, 0)


# -- the snapshot strategy ------------------------------------------------------------------------------


@pytest.fixture
def snapshots(wap: Wap) -> Any:
    """Publish a staged set of snapshots, at release revision 7, as its report stands."""
    catalog = MagicMock()
    catalog.promote_candidates.return_value = ["orders"]
    rows = [{"table_name": "orders", "snapshot_id": "2"}, {"table_name": "a", "snapshot_id": "1"}]
    revision = SimpleNamespace(now=7, resolved=False)
    wap.patch.setattr(promotion, "_release_revision", lambda _catalog: revision.now)
    wap.patch.setattr(promotion, "_candidate_rows", lambda *_a: rows)
    wap.patch.setattr(promotion, "_release_resolved_for_run", lambda *_a: revision.resolved)
    wap.set(launch_target_hash_before="7")

    def advance(approved: str | None = None) -> dict[str, Any] | None:
        return promotion._advance_snapshot_promotion(
            catalog=catalog,
            run=wap.run,
            branch_name=BRANCH,
            logical_run_id="r1",
            prior_report=wap.report(),
            quality_decision_id="q1",
            quality_metadata={},
            approved_candidate=approved,
        )

    advance.catalog, advance.revision = catalog, revision
    return advance


def test_snapshots_are_published_at_the_revision_that_they_were_made_on(snapshots: Any) -> None:
    done = snapshots("1,2")
    assert (done["source_hash"], done["target_hash_before"]) == ("1,2", "7")
    snapshots.catalog.promote_candidates.assert_called_once_with(
        namespace=BRANCH, release_id="r1", expected_revision=7
    )


def test_snapshots_other_than_the_approved_ones_are_not_published(wap: Wap, snapshots: Any) -> None:
    before = wap.report()
    assert snapshots("1,3") is None
    assert wap.report() == before
    snapshots.catalog.promote_candidates.assert_not_called()


@pytest.mark.parametrize("launched", ["6", "8", None, "main"])
def test_snapshots_made_on_another_release_conflict(
    wap: Wap, snapshots: Any, launched: Any
) -> None:
    wap.set(launch_target_hash_before=launched)
    assert snapshots() is None
    assert (wap.report()["status"], wap.report()["failure_reason"]) == (
        "promotion_failed",
        "release_pointer_conflict",
    )
    snapshots.catalog.promote_candidates.assert_not_called()


def test_a_catalogue_that_does_not_answer_is_asked_again(wap: Wap, snapshots: Any) -> None:
    snapshots.revision.now = -1
    assert snapshots() is None
    assert (wap.report()["status"], wap.report()["failure_reason"]) == (
        "promotion_pending",
        "catalog_hash_unavailable",
    )


def test_a_cut_off_publication_is_not_guessed_when_someone_else_published(
    wap: Wap, snapshots: Any
) -> None:
    wap.set(merge_state="merge_started", target_hash_before="7")
    snapshots.revision.now = 8
    assert snapshots() is None
    report = wap.report()
    assert (report["status"], report["failure_reason"]) == (
        "promotion_failed",
        "release_pointer_conflict",
    )
    assert report["target_hash_before"] == "7"
    assert wap.seen[0]["merge_outcome"] == "failed"
    snapshots.catalog.promote_candidates.assert_not_called()


def test_a_cut_off_publication_that_went_through_is_not_made_twice(
    wap: Wap, snapshots: Any
) -> None:
    wap.set(merge_state="merge_started", target_hash_before="7")
    snapshots.revision.now, snapshots.revision.resolved = 8, True
    assert snapshots() is not None
    snapshots.catalog.promote_candidates.assert_not_called()


@pytest.mark.parametrize(
    ("answer", "status", "merge_state", "reason"),
    [
        ([], "promotion_failed", "merge_failed", "release_promotion_failed"),
        (
            promotion.IndependentReviewRequired("gold"),
            "promotion_blocked",
            "review_required",
            "independent_gold_review_required",
        ),
        (ConnectionError("cut"), "promotion_pending", "merge_started", "release_outcome_unknown"),
    ],
)
def test_a_publication_that_is_not_made_says_what_is_known(
    wap: Wap, snapshots: Any, answer: Any, status: str, merge_state: str, reason: str
) -> None:
    snapshots.catalog.promote_candidates.side_effect = [answer]
    assert snapshots() is None
    report = wap.report()
    assert (report["status"], report["merge_state"], report["failure_reason"]) == (
        status,
        merge_state,
        reason,
    )
    assert bool(report.get("review_required")) is (merge_state == "review_required")


def test_nothing_is_published_before_the_intent_is_written_down(wap: Wap, snapshots: Any) -> None:
    wap.patch.setattr(promotion, "write_wap_report", lambda *_a, **_k: False)
    assert snapshots() is None
    snapshots.catalog.promote_candidates.assert_not_called()


# -- old branches -----------------------------------------------------------------------------------------


@pytest.fixture
def old_branch(wap: Wap) -> Any:
    """Clean up after a run that ended three days ago, as its report stands."""
    wap.catalog.list_branches.return_value = [
        SimpleNamespace(name=BRANCH, created_at=OLD, hash="new"),
        SimpleNamespace(name="main", created_at=OLD, hash="old"),
    ]
    cleaned = MagicMock(return_value=True)
    gaps: list[dict[str, Any]] = []
    for name, value in {
        "_wap_disabled_skip": lambda *_a: None,
        "_load_versioned_catalog": lambda: wap.catalog,
        "_load_ref_query_catalog_manager": lambda: wap.engine,
        "_run_of_branch": lambda *_a: wap.run,
        "_project_id_for_run": lambda _run: "p",
        "_attempt_for_run": lambda _run: 1,
        "_cleanup_owned_wap_branch": cleaned,
        "_record_uncorrelated_gap": lambda run, **said: gaps.append(said),
    }.items():
        wap.patch.setattr(promotion, name, value)
    wap.run.status = "FAILURE"

    def clean() -> bool:
        cleaned.reset_mock()
        assert promotion.cleanup_wap_branches(MagicMock()) is None
        return cleaned.called

    clean.gaps, clean.cleaned = gaps, cleaned
    return clean


def test_the_branch_of_a_run_that_ended_long_ago_goes(wap: Wap, old_branch: Any) -> None:
    assert old_branch()
    old_branch.cleaned.assert_called_once_with(wap.catalog, BRANCH, wap.engine, expected_hash=None)
    # What became of the run itself stays as it was.
    assert (wap.report()["status"], wap.report()["cleanup_state"]) == (
        "branch_created",
        "cleanup_complete",
    )
    assert (wap.seen[0]["operation"], wap.seen[0]["merge_outcome"]) == ("cleanup", "deleted")


def test_a_published_branch_goes_only_as_it_was_published(wap: Wap, old_branch: Any) -> None:
    wap.set(merge_state="merged", source_hash="new")
    assert old_branch()
    assert old_branch.cleaned.call_args.kwargs == {"expected_hash": "new"}


def test_a_published_run_cannot_become_a_launch_that_was_refused(wap: Wap) -> None:
    for status in ("launch_submitting", "launch_ambiguous"):
        assert write_wap_report("r1", status=status)
    assert write_wap_report("r1", merge_state="merged", source_hash="new")
    before = wap.report()
    assert not write_wap_report("r1", status="launch_rejected")
    assert wap.report() == before


def test_a_launch_that_was_refused_has_nothing_to_publish(wap: Wap) -> None:
    assert write_wap_report("r1", status="launch_submitting")
    assert not write_wap_report("r1", status="launch_rejected", merge_state="merged")
    assert write_wap_report("r1", status="launch_rejected")
    before = wap.report()
    assert not write_wap_report("r1", merge_state="merged", source_hash="new")
    assert wap.report() == before


def test_a_branch_that_would_not_go_is_said_so(wap: Wap, old_branch: Any) -> None:
    old_branch.cleaned.return_value = False
    assert old_branch()
    assert (wap.report()["cleanup_state"], wap.report()["failure_reason"]) == (
        "cleanup_incomplete",
        "branch_cleanup_incomplete",
    )
    assert wap.seen == []


@pytest.mark.parametrize(
    ("status", "report"),
    [
        ("FAILURE", {"merge_state": "merge_started"}),
        ("FAILURE", {"review_required": True}),
        ("SUCCESS", {"status": "promotion_pending"}),
    ],
)
def test_the_only_copy_of_data_that_may_still_be_published_stays(
    wap: Wap, old_branch: Any, status: str, report: dict[str, Any]
) -> None:
    wap.run.status = status
    wap.set(**report)
    assert not old_branch()


def test_a_branch_stays_a_day_and_while_its_age_is_not_known(wap: Wap, old_branch: Any) -> None:
    branch = wap.catalog.list_branches.return_value[0]
    for created, cleaned in (
        (datetime.now(UTC) - timedelta(hours=23), False),
        (datetime.now(UTC) - timedelta(hours=25), True),
    ):
        branch.created_at = created
        assert old_branch() is cleaned
    # The report knows, where the catalogue does not.
    branch.created_at = None
    wap.set(created_at=OLD.isoformat())
    assert old_branch()
    wap.set(created_at=None)
    assert not old_branch()


@pytest.mark.parametrize(
    ("change", "gap"),
    [
        ({"_run_of_branch": lambda *_a: None}, None),
        ({"_check_wap_run_context": lambda *_a: False}, None),
        ({"_normalized_run_status": lambda _run: None}, ("cleanup_run_active", ["run_status"])),
        (
            {"_project_id_for_run": lambda _run: None},
            ("cleanup_report_missing_correlation", ["project_id"]),
        ),
        (
            {"_attempt_for_run": lambda _run: None},
            ("cleanup_report_missing_correlation", ["attempt"]),
        ),
    ],
)
def test_a_branch_whose_run_is_not_known_to_have_ended_stays(
    wap: Wap, old_branch: Any, change: dict[str, Any], gap: Any
) -> None:
    for name, value in change.items():
        wap.patch.setattr(promotion, name, value)
    assert not old_branch()
    said = [(item["reason"], item["missing"]) for item in old_branch.gaps]
    assert said == ([gap] if gap else [])
