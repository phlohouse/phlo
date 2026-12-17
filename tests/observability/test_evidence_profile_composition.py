"""Tests for deterministic run-evidence profile composition (Plan 007)."""

from __future__ import annotations

from phlo.run_evidence.profiles import (
    EvidenceProfileCompositionError,
    EvidenceProfileContribution,
    compose_evidence_profile,
    stage_contribution_ids,
)
from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage


def _contribution(
    contribution_id: str,
    *,
    stage: str = "check",
    provider: str = "pandera",
    profile_version: str = "1",
    requires_terminal: bool = True,
    requires_contributions: tuple[str, ...] = (),
) -> EvidenceProfileContribution:
    return EvidenceProfileContribution(
        contribution_id=contribution_id,
        provider=provider,
        profile_id="wap",
        profile_version=profile_version,
        stages=(RequiredEvidenceStage(stage_type=stage, provider=provider),),
        requires_terminal_event=requires_terminal,
        requires_contributions=requires_contributions,
    )


ROOT = (
    "dlt.ingest",
    "dbt.transform",
    "pandera.check",
    "iceberg.snapshot",
    "nessie.catalog",
    "dagster.terminal",
)


def _six() -> list[EvidenceProfileContribution]:
    return [
        _contribution("dlt.ingest", stage="ingest", provider="dlt"),
        _contribution("dbt.transform", stage="transform", provider="dbt"),
        _contribution("pandera.check", stage="check", provider="pandera"),
        _contribution("iceberg.snapshot", stage="publish", provider="iceberg"),
        _contribution("nessie.catalog", stage="publish", provider="nessie"),
        _contribution("dagster.terminal", stage="lineage", provider="dagster"),
    ]


def test_composition_is_deterministic_regardless_of_registration_order() -> None:
    contributions = _six()
    import random

    baseline = compose_evidence_profile("wap", "1", ROOT, contributions).digest
    for _ in range(5):
        random.shuffle(contributions)
        composed = compose_evidence_profile("wap", "1", ROOT, contributions)
        assert composed.available is True
        assert composed.missing_contribution_ids == ()
        assert len(composed.profile.stages) == 6
        assert composed.digest == baseline


def test_missing_required_contribution_is_unavailable_never_healthy() -> None:
    contributions = _six()[:-1]  # drop dagster.terminal
    composed = compose_evidence_profile("wap", "1", ROOT, contributions)
    assert composed.available is False
    assert composed.missing_contribution_ids == ("dagster.terminal",)
    assert composed.profile.stages == ()


def test_duplicate_contribution_id_is_rejected() -> None:
    contributions = _six() + [_contribution("dlt.ingest", stage="ingest", provider="dlt")]
    try:
        compose_evidence_profile("wap", "1", ROOT, contributions)
    except EvidenceProfileCompositionError as exc:
        assert exc.code == "duplicate_contribution"
    else:
        raise AssertionError("expected duplicate_contribution error")


def test_version_mismatch_is_not_merged() -> None:
    contributions = [
        _contribution("dlt.ingest", stage="ingest", provider="dlt", profile_version="2")
    ]
    composed = compose_evidence_profile("wap", "1", ROOT, contributions)
    assert composed.available is False
    assert composed.discovered_contribution_ids == ()


def test_missing_dependency_is_rejected() -> None:
    contributions = _six()
    contributions.append(
        _contribution(
            "extra.stage",
            stage="lineage",
            provider="extra",
            requires_contributions=("missing.dep",),
        )
    )
    try:
        compose_evidence_profile("wap", "1", ROOT + ("extra.stage",), contributions)
    except EvidenceProfileCompositionError as exc:
        assert exc.code == "missing_dependency"
    else:
        raise AssertionError("expected missing_dependency error")


def test_dependency_cycle_is_rejected() -> None:
    a = _contribution(
        "a.contribution", stage="lineage", provider="a", requires_contributions=("b.contribution",)
    )
    b = _contribution(
        "b.contribution", stage="lineage", provider="b", requires_contributions=("a.contribution",)
    )
    try:
        compose_evidence_profile("wap", "1", ("a.contribution", "b.contribution"), [a, b])
    except EvidenceProfileCompositionError as exc:
        assert exc.code == "dependency_cycle"
    else:
        raise AssertionError("expected dependency_cycle error")


def test_digest_changes_when_requirements_change() -> None:
    base = compose_evidence_profile("wap", "1", ROOT, _six())
    altered = _six()
    altered[0] = _contribution("dlt.ingest", stage="ingest", provider="dlt")  # same
    record_version = EvidenceProfileContribution(
        contribution_id="dlt.ingest",
        provider="dlt",
        profile_id="wap",
        profile_version="1",
        stages=(RequiredEvidenceStage(stage_type="ingest", provider="dlt"),),
        required_records=(RequiredEvidenceRecord(family="resource", minimum=2),),
    )
    altered[0] = record_version
    composed2 = compose_evidence_profile("wap", "1", ROOT, altered)
    assert composed2.digest != base.digest


def test_serialization_is_stable() -> None:
    composed = compose_evidence_profile("wap", "1", ROOT, _six())
    payload = composed.to_dict()

    assert payload == composed.to_dict()
    assert set(payload) == {
        "profile_id",
        "profile_version",
        "available",
        "required_contribution_ids",
        "discovered_contribution_ids",
        "missing_contribution_ids",
        "conflicts",
        "digest",
    }
    assert payload["profile_id"] == "wap"
    assert payload["profile_version"] == "1"
    assert payload["available"] is True
    assert payload["digest"]


def _with_second_engine() -> list[EvidenceProfileContribution]:
    return [
        *_six(),
        _contribution("phlo-transform.transform", stage="transform", provider="transform"),
    ]


def test_unrequired_contribution_is_discovered_but_adds_no_requirement() -> None:
    composed = compose_evidence_profile("wap", "1", ROOT, _with_second_engine())
    assert composed.available is True
    assert "phlo-transform.transform" in composed.discovered_contribution_ids
    providers = {stage.provider for stage in composed.profile.stages}
    assert "transform" not in providers
    assert "dbt" in providers


def test_required_dependency_still_adds_its_requirements() -> None:
    contributions = [
        *_six(),
        _contribution("extra.stage", stage="lineage", provider="extra"),
    ]
    contributions[0] = _contribution(
        "dlt.ingest", stage="ingest", provider="dlt", requires_contributions=("extra.stage",)
    )
    composed = compose_evidence_profile("wap", "1", ROOT, contributions)
    assert "extra" in {stage.provider for stage in composed.profile.stages}


def test_stage_slot_follows_the_selected_provider() -> None:
    contributions = _with_second_engine()
    assert stage_contribution_ids("wap", "1", "transform", "transform", contributions) == (
        "phlo-transform.transform",
    )
    assert stage_contribution_ids("wap", "1", "transform", "dbt", contributions) == (
        "dbt.transform",
    )


def test_stage_slot_without_a_selection_requires_every_provider() -> None:
    assert stage_contribution_ids("wap", "1", "transform", None, _with_second_engine()) == (
        "dbt.transform",
        "phlo-transform.transform",
    )


def test_stage_slot_with_no_provider_is_reported_missing() -> None:
    contributions = [c for c in _six() if c.contribution_id != "dbt.transform"]
    assert stage_contribution_ids("wap", "1", "transform", "transform", contributions) == (
        "transform.transform",
    )
    assert stage_contribution_ids("wap", "1", "transform", None, contributions) == ("transform",)
    required = (*[r for r in ROOT if r != "dbt.transform"], "transform")
    composed = compose_evidence_profile("wap", "1", required, contributions)
    assert composed.available is False
    assert composed.missing_contribution_ids == ("transform",)
