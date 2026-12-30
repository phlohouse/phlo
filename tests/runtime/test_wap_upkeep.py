"""What the upkeep of staged runs believes, deletes and leaves alone."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from phlo.capabilities import CapabilitySupport
from phlo.orchestrators.wap import promotion
from phlo.orchestrators.wap.promotion import write_wap_report
from phlo.wap_discard import WapDiscards
from phlo.wap_evidence import WapEvidence
from phlo.wap_settle import WapSettlements

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
BRANCH = "pipeline-run-r1"


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return tmp_path


def _report(project: Path, run: str = "r1") -> dict[str, Any]:
    report = WapEvidence(project).read_report(run)
    assert report is not None
    return report


def _set(project: Path, run: str = "r1", **values: Any) -> None:
    path = project / ".phlo" / "wap-reports" / f"{run}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **values}))


def _instance(*runs: Any) -> Any:
    return SimpleNamespace(runs_with_logical_id=lambda logical: list(runs))


def _run(status: str = "SUCCESS", run_id: str = "d1", **tags: str) -> SimpleNamespace:
    own = {"phlo/run_id": "r1", "phlo/wap_branch": BRANCH}
    return SimpleNamespace(run_id=run_id, status=status, tags={**own, **tags})


# -- the catalogue ---------------------------------------------------------------------------


def _resolved(monkeypatch: pytest.MonkeyPatch, provider: Any, **support: bool) -> None:
    found = (
        None
        if provider is None
        else SimpleNamespace(provider=provider, support=CapabilitySupport(**support))
    )
    monkeypatch.setattr(promotion, "resolve_capability", lambda kind: found)


@pytest.mark.parametrize(
    ("load", "needs"),
    [
        (promotion._load_versioned_catalog, "supports_refs"),
        (promotion._load_snapshot_promotion_catalog, "supports_snapshots"),
    ],
)
def test_a_catalogue_that_cannot_publish_is_refused(
    monkeypatch: pytest.MonkeyPatch, load: Any, needs: str
) -> None:
    _resolved(monkeypatch, None)
    with pytest.raises(RuntimeError, match="require a catalogue capability with"):
        load()
    for support in ({needs: True}, {"supports_promote": True}):
        _resolved(monkeypatch, object(), **support)
        with pytest.raises(RuntimeError, match="that supports"):
            load()
    _resolved(monkeypatch, object(), supports_promote=True, **{needs: True})
    with pytest.raises(RuntimeError, match="compatible provider"):
        load()


def test_a_query_engine_without_catalogues_per_ref_has_none_to_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolved(monkeypatch, None)
    assert promotion._load_ref_query_catalog_manager() is None
    _resolved(monkeypatch, object())
    assert promotion._load_ref_query_catalog_manager() is None


def test_a_catalogue_that_does_not_answer_is_not_an_answer() -> None:
    away = MagicMock()
    away.get_branch_hash.side_effect = ConnectionError
    away.release_revision.side_effect = ConnectionError
    away.published_source_hash.side_effect = ConnectionError
    away.list_candidates.side_effect = ConnectionError
    away.abort_candidates.side_effect = ConnectionError
    assert promotion._branch_hash(away, BRANCH) is None
    assert promotion._branch_gone(away, BRANCH) is False
    assert promotion._release_revision(away) == -1
    assert promotion._published_source(away, "main", "abc") == "abc"
    assert promotion._candidate_rows(away, _run(), BRANCH) is None
    assert promotion._cleanup_owned_candidates(away, BRANCH) is False
    assert promotion._release_resolved_for_run(away, BRANCH, "rel") is False


def test_a_catalogue_without_branch_hashes_cannot_say_a_branch_is_gone() -> None:
    assert promotion._branch_hash(object(), BRANCH) is None
    assert promotion._branch_gone(object(), BRANCH) is False


@pytest.mark.parametrize(
    ("answer", "gone"), [("abc", False), ("", True), (None, True)], ids=["there", "empty", "none"]
)
def test_a_branch_without_a_hash_is_gone(answer: str | None, gone: bool) -> None:
    assert promotion._branch_gone(MagicMock(get_branch_hash=lambda name: answer), "b") is gone


def test_candidates_that_phlo_did_not_make_are_left_alone() -> None:
    catalog = MagicMock()
    assert promotion._cleanup_owned_candidates(catalog, "someones-work") is False
    catalog.abort_candidates.assert_not_called()


@pytest.mark.parametrize(
    ("releases", "resolved"),
    [
        ({"a": "rel", "b": "rel"}, True),
        ({"a": "rel", "b": "older"}, False),
        ({"a": "rel", "b": None}, False),
        ({}, False),
    ],
)
def test_a_release_counts_when_every_table_has_it(
    releases: dict[str, str | None], resolved: bool
) -> None:
    catalog = SimpleNamespace(
        list_candidates=lambda namespace: [SimpleNamespace(table_name=name) for name in releases],
        resolve_release=lambda table_name: (
            SimpleNamespace(release_id=releases[table_name]) if releases[table_name] else None
        ),
    )
    assert promotion._release_resolved_for_run(catalog, BRANCH, "rel") is resolved


@pytest.mark.parametrize(
    ("report", "revision"),
    [
        ({"launch_target_hash_before": "12"}, 12),
        ({"launch_target_hash_before": "main"}, -1),
        ({"launch_target_hash_before": None}, -1),
        ({}, -1),
    ],
)
def test_the_revision_a_run_was_launched_on(report: dict[str, Any], revision: int) -> None:
    assert promotion._launch_revision(report) == revision


def test_revisions_as_reports_hold_them() -> None:
    assert [promotion._revision_hash(number) for number in (-1, 0, 7)] == [None, "0", "7"]


# -- what became of an interrupted publication ------------------------------------------------


@pytest.mark.parametrize(
    ("target", "source", "settled"),
    [
        ("new", "new", True),  # the target is at what was to be published
        ("new", None, True),
        ("old", "new", True),  # nothing moved: it was not published
        ("old", "newer", False),  # the branch changed meanwhile
        ("other", "new", False),  # someone else moved the target
        (None, "new", False),
    ],
)
def test_what_the_two_hashes_prove(target: str | None, source: str | None, settled: bool) -> None:
    report = {"source_hash": "new", "target_hash_before": "old"}
    assert promotion._publication_settled(report, target, source) is settled
    assert promotion._publication_settled(None, target, source) is False
    for missing in report:
        half = {**report, missing: None}
        assert promotion._publication_settled(half, target, source) is False


def test_a_refused_publication_that_an_earlier_try_made_counts() -> None:
    catalog = MagicMock(spec=["merge_branch", "get_branch_hash"])
    catalog.merge_branch.return_value = False

    def publish() -> bool:
        return promotion._publish_pinned(
            catalog, BRANCH, "main", message="m", source_hash="new", target_hash="old"
        )

    catalog.get_branch_hash.return_value = "new"
    assert publish() is True
    catalog.get_branch_hash.return_value = "other"
    assert publish() is False
    catalog.merge_branch.return_value = True
    assert publish() is True
    assert catalog.merge_branch.call_args.kwargs == {
        "source": BRANCH,
        "target": "main",
        "message": "m",
        "expected_target_hash": "old",
        "expected_source_hash": "new",
        "commit_meta": None,
    }


# -- views and query catalogues ----------------------------------------------------------------


class _Rebinder:
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str]] = []

    def rebind_published_views(self, ref: str, target_ref: str) -> list[str]:
        self.asked.append((ref, target_ref))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_views_are_pointed_at_the_target_once(project: Path) -> None:
    write_wap_report("r1", status="promotion_pending", branch=BRANCH, merge_state="merge_started")
    engine = _Rebinder(["gold.daily"])

    def rebind(prior: dict[str, Any] | None) -> bool:
        return promotion._rebind_published_views(engine, "r1", BRANCH, "main", prior, {})

    assert rebind(None) is True
    assert engine.asked == [(BRANCH, "main")]
    assert _report(project)["views_rebound"] == ["gold.daily"]
    assert rebind({"views_rebound": []}) is True
    assert len(engine.asked) == 1
    engine.answer = ConnectionError("trino is away")
    assert rebind({}) is False
    plain = promotion._rebind_published_views(object(), "r1", BRANCH, "main", None, {})
    assert plain is True


def test_the_query_catalogue_of_an_ended_run_is_dropped_if_it_is_phlos() -> None:
    manager = MagicMock()
    promotion._release_run_query_catalog(None, BRANCH)
    promotion._release_run_query_catalog(manager, "someones-work")
    manager.drop_ref_query_catalog.assert_not_called()
    manager.drop_ref_query_catalog.side_effect = ConnectionError
    promotion._release_run_query_catalog(manager, BRANCH)
    manager.drop_ref_query_catalog.assert_called_once_with(BRANCH)
    assert promotion._drop_ref_query_catalog(None, BRANCH) is True
    assert promotion._drop_ref_query_catalog(manager, BRANCH) is False


# -- launches that were never handed over ------------------------------------------------------


def _abandoned(project: Path, **changes: Any) -> None:
    values = {"branch": BRANCH, "launch_source_hash": "h0", **changes}
    write_wap_report("r1", status="branch_created", **values)
    _set(project, created_at=(NOW - timedelta(minutes=11)).isoformat())


def _settle(instance: Any, catalog: Any, manager: Any = None, strategy: str = "branch") -> None:
    promotion._settle_abandoned_launches(instance, strategy, catalog, manager, NOW)


def test_a_run_store_that_does_not_answer_settles_nothing(project: Path) -> None:
    _abandoned(project)

    def away(logical: str) -> list:
        raise ConnectionError

    catalog = MagicMock()
    _settle(SimpleNamespace(runs_with_logical_id=away), catalog)
    assert _report(project)["status"] == "branch_created"
    catalog.delete_branch.assert_not_called()


@pytest.mark.parametrize(
    ("created", "settled"),
    [
        (NOW - timedelta(minutes=10), True),
        (NOW - timedelta(minutes=9, seconds=59), False),
    ],
)
def test_a_launch_is_abandoned_after_ten_minutes(
    project: Path, created: datetime, settled: bool
) -> None:
    _abandoned(project)
    _set(project, created_at=created.isoformat())
    _settle(_instance(), MagicMock(get_branch_hash=lambda name: "h0"))
    assert (_report(project)["status"] == "launch_rejected") is settled


@pytest.mark.parametrize("created", [None, "", "yesterday", 12])
def test_a_launch_of_unknown_age_is_left_alone(project: Path, created: Any) -> None:
    _abandoned(project)
    _set(project, created_at=created)
    _settle(_instance(), MagicMock())
    assert _report(project)["status"] == "branch_created"


def test_a_branch_with_data_in_it_outlives_its_launch(project: Path) -> None:
    _abandoned(project)
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = "h1"
    _settle(_instance(), catalog)
    catalog.delete_branch.assert_not_called()
    report = _report(project)
    assert report["failure_reason"] == "launch_abandoned"
    assert report.get("cleanup_state") != "cleanup_complete"


def test_a_launch_of_another_strategy_is_not_cleaned_with_the_wrong_catalogue(
    project: Path,
) -> None:
    _abandoned(project, strategy="snapshot")
    catalog = MagicMock()
    _settle(_instance(), catalog)
    assert _report(project)["status"] == "launch_rejected"
    catalog.delete_branch.assert_not_called()
    catalog.abort_candidates.assert_not_called()


def test_the_query_catalogue_of_a_branch_already_gone_is_tried_again(project: Path) -> None:
    _abandoned(project)
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = None
    manager = MagicMock()
    manager.drop_ref_query_catalog.side_effect = [ConnectionError, None]
    _settle(_instance(), catalog, manager)
    assert _report(project).get("cleanup_state") != "cleanup_complete"
    _settle(_instance(), catalog, manager)
    assert _report(project)["cleanup_state"] == "cleanup_complete"
    manager.drop_ref_query_catalog.assert_called_with(BRANCH)


def test_without_reports_there_is_nothing_to_settle() -> None:
    _settle(_instance(), MagicMock())
    assert promotion._iter_snapshot_strategy_reports() == []


# -- what a person said about a held run -------------------------------------------------------


def _held(project: Path, *, outcome: str = "published", **answered: Any) -> dict[str, Any]:
    reason = "merge_outcome_unknown"
    write_wap_report("r1", status="promotion_blocked", branch=BRANCH, failure_reason=reason)
    _set(project, source_hash="new", launch_target_hash_before="old")
    values = {"held_for": reason, "source_hash": "new", **answered}
    WapSettlements(project).record("r1", actor="ana", reason="saw it", outcome=outcome, **values)
    return _report(project)


def test_an_answer_counts_only_for_what_was_asked(project: Path) -> None:
    report = _held(project)
    request = promotion._settlement("r1", report)
    assert request is not None
    kept = promotion._settled_by(request)
    assert kept["settlement"]["decided_by"] == "ana"
    assert kept["settlement"]["outcome"] == "published"
    assert kept["settlement"]["reason"] == "saw it"
    assert kept["settlement_refused"] is None
    assert promotion._settlement("r1", None) is None
    assert promotion._settlement("another", report) is None
    assert promotion._settlement("r1", {**report, "source_hash": "newer"}) is None
    held_for_more = {**report, "failure_reason": "independent_gold_review_required"}
    assert promotion._settlement("r1", held_for_more) is None
    assert promotion._settlement("r1", {**report, "merge_state": "merged"}) is None


def test_answers_that_no_longer_apply_are_dropped(project: Path) -> None:
    _held(project)
    settlements = WapSettlements(project)
    promotion._drop_answered_settlements()
    assert settlements.requested() == ["r1"]
    _set(project, status="promoted", merge_state="merged")
    promotion._drop_answered_settlements()
    assert settlements.requested() == []


@pytest.mark.parametrize("target", ["old", None])
def test_published_is_not_believed_while_the_target_never_moved(
    project: Path, monkeypatch: pytest.MonkeyPatch, target: str | None
) -> None:
    report = _held(project)
    request = promotion._settlement("r1", report)
    monkeypatch.setattr(promotion, "_publication_target", lambda run: "main")
    monkeypatch.setattr(
        promotion, "_finish_branch_promotion", lambda *args: pytest.fail("it was finished")
    )
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = target
    settled = promotion._settle_reviewed_run(
        _run(), None, catalog, None, BRANCH, "r1", report, request
    )
    assert settled == (0, 1)
    refused = _report(project).get("settlement_refused")
    # A catalogue that does not answer refuses nothing: the answer is kept for the next look.
    assert bool(refused) is (target == "old")
    assert WapSettlements(project).requested() == ([] if target == "old" else ["r1"])


def test_a_run_a_person_published_is_finished(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _held(project)
    request = promotion._settlement("r1", report)
    finished: list[tuple] = []

    def finish(*args: Any) -> tuple[int, int]:
        finished.append(args)
        return (1, 0)

    monkeypatch.setattr(promotion, "_publication_target", lambda run: "main")
    monkeypatch.setattr(promotion, "_finish_branch_promotion", finish)
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = lambda name: {"main": "moved"}.get(name)
    settled = promotion._settle_reviewed_run(
        _run(), None, catalog, None, BRANCH, "r1", report, request
    )
    assert settled == (1, 0)
    ((*_, seen, source, launched_on, _),) = finished
    assert seen["settlement"]["outcome"] == "published" and seen["review_required"] is False
    # The branch is gone, so the report says what was published.
    assert (source, launched_on) == ("new", "old")


# -- discards ----------------------------------------------------------------------------------


def _discard(project: Path) -> WapDiscards:
    write_wap_report("r1", status="failed", branch=BRANCH, failure_reason="dagster_run_failure")
    discards = WapDiscards(project)
    discards.record("r1", actor="ana", reason="bad extract")
    return discards


def test_a_discard_that_could_not_be_finished_is_kept(project: Path) -> None:
    discards = _discard(project)
    catalog = MagicMock()
    catalog.delete_branch.side_effect = [ConnectionError, True]
    promotion._carry_out_discards(_instance(_run("FAILURE")), catalog, None)
    assert discards.requested() == ["r1"]
    assert "discarded_by" not in _report(project)
    promotion._carry_out_discards(_instance(_run("FAILURE")), catalog, None)
    assert discards.requested() == []
    assert _report(project)["discarded_by"] == "ana"


def test_a_discard_waits_while_any_run_of_it_goes_on(project: Path) -> None:
    discards = _discard(project)
    catalog = MagicMock()
    promotion._carry_out_discards(_instance(_run("FAILURE"), _run("STARTED", "d2")), catalog, None)
    assert discards.requested() == ["r1"]
    catalog.delete_branch.assert_not_called()


def test_a_discard_of_a_run_without_a_report_is_dropped(project: Path) -> None:
    discards = WapDiscards(project)
    discards.record("unknown", actor="ana", reason=None)
    promotion._carry_out_discards(_instance(), MagicMock(), None)
    assert discards.requested() == []


# -- which run wrote a branch ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("runs", "registered", "found", "reason"),
    [
        ([_run()], None, "d1", None),
        ([], None, None, "cleanup_no_exact_tagged_run"),
        ([_run(**{"phlo/wap_branch": "another"})], None, None, "cleanup_no_exact_tagged_run"),
        (
            [_run(**{"phlo/attempt": "1"}), _run(run_id="d2", **{"phlo/attempt": "2"})],
            "d1",
            None,
            "cleanup_correlation_conflict",
        ),
        ([_run(), _run(run_id="d2")], "d2", "d2", None),
        ([_run(), _run("STARTED", "d2")], "d1", None, "cleanup_ambiguous_tagged_runs"),
        ([_run(), _run(run_id="d2")], None, None, "cleanup_ambiguous_tagged_runs"),
        ([_run(), _run(run_id="d2")], "d3", None, "cleanup_ambiguous_tagged_runs"),
    ],
)
def test_the_run_that_wrote_a_branch(
    project: Path, runs: list, registered: str | None, found: str | None, reason: str | None
) -> None:
    run = promotion._run_of_branch(_instance(*runs), BRANCH, "r1", {"dagster_run_id": registered})
    assert getattr(run, "run_id", None) == found
    written = WapEvidence(project).read_report("r1")
    assert (written or {}).get("maintenance_observation", {}).get("reason") == reason


def test_a_gap_does_not_change_what_became_of_a_run(project: Path) -> None:
    write_wap_report("r1", status="failed", branch=BRANCH)
    for run in ("r1", "r2"):
        promotion._record_uncorrelated_gap(run, branch=BRANCH, missing=["x"], reason="why")
    assert _report(project)["status"] == "failed"
    assert _report(project, "r2")["status"] == "incomplete"
    assert _report(project, "r2")["missing_evidence"] == ["x"]


@pytest.mark.parametrize(
    ("report", "may"),
    [
        (None, False),
        ({"status": "launched"}, True),
        ({"status": "promotion_pending"}, True),
        ({"status": "promotion_pending", "merge_state": "merged"}, False),
        ({"status": "incomplete"}, True),
        ({"status": "failed"}, False),
        ({"status": "promotion_blocked", "failure_reason": "catalog_hash_unavailable"}, True),
        ({"status": "promotion_blocked", "failure_reason": "asset_checks_failed"}, False),
    ],
)
def test_whether_a_good_run_may_still_be_published(report: Any, may: bool) -> None:
    assert promotion._may_still_publish(report) is may


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("SUCCESS", "success"),
        (SimpleNamespace(value="FAILURE"), "failed"),
        ("DagsterRunStatus.CANCELED", "cancelled"),
        ("STARTED", None),
        (None, None),
    ],
)
def test_the_end_of_a_run_in_one_word(status: Any, said: str | None) -> None:
    assert promotion._normalized_run_status(SimpleNamespace(status=status)) == said


@pytest.mark.parametrize(
    ("severity", "blocks"),
    [
        ("WARN", False),
        ("warning", False),
        (SimpleNamespace(value="WARN"), False),
        ("ERROR", True),
        ("critical", True),
        ("odd", True),
        (None, True),
    ],
)
def test_only_a_warning_does_not_block(severity: Any, blocks: bool) -> None:
    assert promotion._check_is_blocking(severity) is blocks


# -- old candidates ----------------------------------------------------------------------------


@pytest.fixture
def candidates(project: Path, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """A catalogue of snapshots with one run whose staging data is two days old."""
    catalog = MagicMock()
    catalog.abort_candidates.return_value = True
    monkeypatch.setattr(promotion, "_wap_disabled_skip", lambda strategy=None: None)
    monkeypatch.setattr(promotion, "_load_snapshot_promotion_catalog", lambda: catalog)
    monkeypatch.setattr(promotion, "_check_wap_run_context", lambda run, branch, catalog: True)
    monkeypatch.setattr(promotion, "_emit_wap_observation", lambda **kw: None)
    write_wap_report("r1", status="failed", branch=BRANCH, strategy="snapshot")
    old = datetime.now(UTC) - timedelta(days=2)
    _set(project, updated_at=old.isoformat())
    return catalog


def test_old_candidates_of_an_ended_run_are_aborted(project: Path, candidates: MagicMock) -> None:
    assert promotion.cleanup_wap_candidates(_instance(_run("FAILURE"))) is None
    candidates.abort_candidates.assert_called_once_with(namespace=BRANCH)
    assert _report(project)["cleanup_state"] == "cleanup_complete"


def test_candidates_that_could_not_be_aborted_are_said_so(
    project: Path, candidates: MagicMock
) -> None:
    candidates.abort_candidates.return_value = False
    promotion.cleanup_wap_candidates(_instance(_run("FAILURE")))
    assert _report(project)["cleanup_state"] == "cleanup_incomplete"


@pytest.mark.parametrize(
    "changes",
    [
        {"review_required": True},
        {"merge_state": "merge_started"},
        {"branch": None},
        {"run_id": None},
        {"updated_at": None},
        {"updated_at": "yesterday"},
        {"updated_at": datetime(2999, 1, 1, tzinfo=UTC).isoformat()},
        {"strategy": "branch"},
    ],
    ids=lambda changes: next(iter(changes)),
)
def test_candidates_someone_may_still_need_are_kept(
    project: Path, candidates: MagicMock, changes: dict[str, Any]
) -> None:
    _set(project, **changes)
    promotion.cleanup_wap_candidates(_instance(_run("FAILURE")))
    candidates.abort_candidates.assert_not_called()


@pytest.mark.parametrize("runs", [[], [_run("STARTED")], [_run(), _run(run_id="d2")]])
def test_candidates_of_a_run_that_is_not_known_to_have_ended_are_kept(
    candidates: MagicMock, runs: list
) -> None:
    promotion.cleanup_wap_candidates(_instance(*runs))
    candidates.abort_candidates.assert_not_called()


def test_candidates_of_a_run_of_another_project_are_kept(
    candidates: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(promotion, "_check_wap_run_context", lambda run, branch, catalog: False)
    promotion.cleanup_wap_candidates(_instance(_run("FAILURE")))
    candidates.abort_candidates.assert_not_called()


def test_no_upkeep_while_the_project_has_it_off(
    candidates: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(promotion, "_wap_disabled_skip", lambda strategy=None: f"not {strategy}")
    assert promotion.cleanup_wap_candidates(_instance(_run("FAILURE"))) == "not snapshot"
    assert promotion.cleanup_wap_branches(_instance(_run("FAILURE"))) == "not branch"
    assert promotion.promote_wap_runs(_instance(), cursor="c", approval_policy=None) == "c"
    candidates.abort_candidates.assert_not_called()


# -- after a publication -----------------------------------------------------------------------


def test_a_failed_delivery_is_written_down_and_nothing_more(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_wap_report("r1", status="promoted", branch=BRANCH, merge_state="merged")

    def refuse(run: str, root: Path) -> dict[str, str]:
        raise ConnectionError("the bucket is away")

    monkeypatch.setattr("phlo.exports.release_wap_exports", refuse)
    promotion._release_exports("r1")
    assert _report(project)["export_releases"] == {"*": "release failed: the bucket is away"}
    monkeypatch.setattr("phlo.exports.release_wap_exports", lambda run, root: {"daily": "sent"})
    promotion._release_exports("r1")
    assert _report(project)["export_releases"] == {"daily": "sent"}


def test_counts_are_published_only_for_phlos_own_branches(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    published: list[tuple] = []

    def publish(*args: Any) -> None:
        published.append(args)
        raise PermissionError

    monkeypatch.setattr("phlo.row_counts.publish_counts", publish)
    promotion._publish_row_counts("someones-work", "main")
    promotion._publish_row_counts(BRANCH, "main")
    assert published == [(BRANCH, "main", project)]


# -- one look ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cursor", "back"),
    [
        ("2026-12-10T11:00:00+00:00", None),
        (None, timedelta(hours=1)),
        ("yesterday", timedelta(hours=1)),
    ],
)
def test_a_look_goes_back_a_little_before_the_last_one(
    monkeypatch: pytest.MonkeyPatch, cursor: str | None, back: timedelta | None
) -> None:
    asked: list[datetime] = []
    instance = SimpleNamespace(
        terminal_runs=lambda updated_after: asked.append(updated_after) or [],
        terminal_runs_by_id=lambda ids: pytest.fail("nothing is pending"),
        runs_with_logical_id=lambda logical: [],
    )
    before = datetime.now(UTC)
    after = promotion._promote_runs(
        instance,
        cursor=cursor,
        approval_policy=None,
        configured_strategy="branch",
        catalog=MagicMock(),
        query_catalog_manager=None,
    )
    assert after is not None and datetime.fromisoformat(after) >= before
    if back is None:
        assert asked == [datetime(2026, 12, 10, 10, 55, tzinfo=UTC)]
    else:
        assert asked == [datetime.fromisoformat(after) - back]


def test_a_cut_off_publication_is_settled_first_and_one_bad_run_stops_no_other(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    write_wap_report("r2", status="promotion_pending", merge_state="merge_started")
    runs = [
        SimpleNamespace(run_id="d1", tags={"phlo/run_id": "r1"}, status="SUCCESS"),
        SimpleNamespace(run_id="d2", tags={"phlo/run_id": "r2"}, status="SUCCESS"),
        SimpleNamespace(run_id="d3", tags={"phlo/run_id": "r3"}, status="SUCCESS"),
    ]
    seen: list[str] = []

    def promote(run: Any, *args: Any, **options: Any) -> tuple[int, int]:
        seen.append(run.run_id)
        if run.run_id == "d1":
            raise RuntimeError("damaged report")
        return (1, 0)

    monkeypatch.setattr(promotion, "_promote_terminal_run", promote)
    promotion._promote_runs(
        SimpleNamespace(
            terminal_runs=lambda updated_after: runs,
            terminal_runs_by_id=lambda ids: [],
            runs_with_logical_id=lambda logical: [],
        ),
        cursor=None,
        approval_policy=None,
        configured_strategy="branch",
        catalog=MagicMock(),
        query_catalog_manager=None,
    )
    assert seen == ["d2", "d1", "d3"]
