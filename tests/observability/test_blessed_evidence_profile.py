"""Blessed WAP evidence profile — full composition matrix (Plan 008).

Proves the ADR 0048 six-contributor profile composes deterministically and
that every missing required contributor yields an unavailable profile.
"""

from __future__ import annotations

from phlo.run_evidence.profiles import (
    EvidenceProfileContribution,
    compose_evidence_profile,
    resolve_composed_evidence_profile,
)
from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage

BLESSED_ROOT = (
    "dlt.ingest",
    "dbt.transform",
    "pandera.check",
    "iceberg.snapshot",
    "nessie.catalog",
    "dagster.terminal",
)


def _blessed_contributions() -> list[EvidenceProfileContribution]:
    specs = [
        ("dlt.ingest", "dlt", "ingest", "resource"),
        ("dbt.transform", "dbt", "transform", "artifact"),
        ("pandera.check", "pandera", "check", "quality_result"),
        ("iceberg.snapshot", "iceberg", "publish", "resource"),
        ("nessie.catalog", "nessie", "publish", "catalog_change"),
        ("dagster.terminal", "dagster", "lineage", "resource"),
    ]
    return [
        EvidenceProfileContribution(
            contribution_id=contribution_id,
            provider=provider,
            profile_id="wap",
            profile_version="1",
            stages=(RequiredEvidenceStage(stage_type=stage, provider=provider),),
            required_records=(RequiredEvidenceRecord(family=family, minimum=1),),
        )
        for contribution_id, provider, stage, family in specs
    ]


def test_blessed_profile_is_complete_and_deterministic() -> None:
    composed = compose_evidence_profile("wap", "1", BLESSED_ROOT, _blessed_contributions())
    assert composed.available is True
    assert composed.missing_contribution_ids == ()
    assert composed.discovered_contribution_ids == tuple(sorted(BLESSED_ROOT))
    assert len(composed.profile.stages) == 6
    assert (
        composed.digest
        == compose_evidence_profile(
            "wap", "1", BLESSED_ROOT, list(reversed(_blessed_contributions()))
        ).digest
    )


def test_each_missing_contributor_yields_unavailable_profile() -> None:
    for missing_id in BLESSED_ROOT:
        contributions = [c for c in _blessed_contributions() if c.contribution_id != missing_id]
        composed = compose_evidence_profile("wap", "1", BLESSED_ROOT, contributions)
        assert composed.available is False
        assert composed.missing_contribution_ids == (missing_id,)


def test_each_stage_and_record_family_is_required() -> None:
    composed = compose_evidence_profile("wap", "1", BLESSED_ROOT, _blessed_contributions())
    stage_types = {stage.stage_type for stage in composed.profile.stages}
    assert stage_types == {"ingest", "transform", "check", "publish", "lineage"}
    assert all(stage.provider for stage in composed.profile.stages)
    families = {record.family for record in composed.profile.required_records}
    assert families == {"resource", "artifact", "quality_result", "catalog_change"}
    assert {record.family: record.minimum for record in composed.profile.required_records} == {
        "resource": 1,
        "artifact": 1,
        "quality_result": 1,
        "catalog_change": 1,
    }


def test_blessed_profile_resolves_from_the_capability_registry() -> None:
    """The installed providers must discover every blessed contribution.

    This is the executable inventory for the run_evidence gate: the
    hand-built matrix above proves composition semantics; this resolution
    proves the real registered providers supply a complete profile.
    """
    composed = resolve_composed_evidence_profile("wap", "1", BLESSED_ROOT)
    assert composed.available is True
    assert composed.missing_contribution_ids == ()
    # Every installed orchestrator contributes; the profile only requires the run's own.
    assert set(BLESSED_ROOT) <= set(composed.discovered_contribution_ids)
    # The orchestrator proves the run ended through its terminal event, not a stage.
    stage_types = {stage.stage_type for stage in composed.profile.stages}
    assert stage_types == {"ingest", "transform", "check", "publish"}
    assert composed.profile.run_terminal_event_types == ("run.terminal",)


def _registered_contributions() -> list[EvidenceProfileContribution]:
    from phlo.run_evidence.profiles import discover_evidence_contributions

    return list(discover_evidence_contributions())


def test_phlo_transform_fills_the_transform_slot_from_the_registry() -> None:
    """A phlo-transform project composes a full WAP profile without dbt's slot."""
    root = tuple(
        "phlo-transform.transform" if item == "dbt.transform" else item for item in BLESSED_ROOT
    )
    composed = resolve_composed_evidence_profile("wap", "1", root)
    assert composed.available is True
    transform = [stage for stage in composed.profile.stages if stage.stage_type == "transform"]
    assert [stage.provider for stage in transform] == ["transform"]


def test_wap_profile_requires_the_observing_orchestrators_terminal_evidence() -> None:
    from phlo.orchestrators.wap.promotion import wap_run_contributions

    contributions = _registered_contributions()
    used = ("dlt", "pandera", "iceberg", "dbt")
    assert wap_run_contributions(
        "dagster", catalog_provider="nessie", used_providers=used, contributions=contributions
    ) == tuple(sorted(BLESSED_ROOT))
    airflow = wap_run_contributions(
        "airflow", catalog_provider="nessie", used_providers=used, contributions=contributions
    )
    composed = resolve_composed_evidence_profile("wap", "1", airflow)


    assert set(wap_required_contributions("dagster")) == set(BLESSED_ROOT)
    composed = resolve_composed_evidence_profile("wap", "1", wap_required_contributions("airflow"))
    assert composed.available is True
    assert "dagster.terminal" not in composed.required_contribution_ids
    assert "airflow.terminal" in composed.required_contribution_ids
    assert composed.profile.run_terminal_event_types == ("run.terminal",)


def test_wap_profile_only_requires_what_the_run_used() -> None:
    """A dlt-only run is not held to transform evidence it never produced."""
    from phlo.orchestrators.wap.promotion import wap_run_contributions

    required = wap_run_contributions(
        "dagster",
        catalog_provider="nessie",
        used_providers=("dlt", "pandera", "iceberg"),
        contributions=_registered_contributions(),
    )
    assert "dbt.transform" not in required
    assert {"dlt.ingest", "pandera.check", "iceberg.snapshot", "nessie.catalog"} <= set(required)
    assert "dagster.terminal" in required


def test_wap_profile_fails_closed_without_a_catalogue_contribution() -> None:
    """A catalogue that declares no evidence leaves the profile unavailable."""
    from phlo.orchestrators.wap.promotion import wap_run_contributions

    required = wap_run_contributions(
        "dagster",
        catalog_provider="unknowncat",
        used_providers=("dlt",),
        contributions=_registered_contributions(),
    )
    composed = resolve_composed_evidence_profile("wap", "1", required)
    assert composed.available is False
    assert "unknowncat.wap" in composed.missing_contribution_ids
