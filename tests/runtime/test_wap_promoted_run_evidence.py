"""WAP promotion reconciles each run against the providers that run used.

The WAP profile is composed per run: the orchestrator that observed the run
and the catalogue that published it always apply, the other providers apply
when the run's assets declared them or its evidence shows them.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.orchestrators.wap import promotion
from phlo.run_evidence.declared import evidence_providers_tag
from phlo.run_evidence.profiles import EvidenceProfileContribution
from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage


def _contribution(contribution_id: str, provider: str, stage: str | None, family: str):
    return EvidenceProfileContribution(
        contribution_id=contribution_id,
        provider=provider,
        profile_id="wap",
        profile_version="1",
        stages=(RequiredEvidenceStage(stage_type=stage, provider=provider),) if stage else (),
        required_records=(RequiredEvidenceRecord(family=family, minimum=1),),
        requires_terminal_event=stage is None,
    )


CONTRIBUTIONS = [
    _contribution("dlt.ingest", "dlt", "ingest", "resource"),
    _contribution("dbt.transform", "dbt", "transform", "artifact"),
    _contribution("pandera.check", "pandera", "check", "quality_result"),
    _contribution("iceberg.snapshot", "iceberg", "publish", "resource"),
    _contribution("nessie.catalog", "nessie", "publish", "catalog_change"),
    _contribution("dagster.terminal", "dagster", None, "resource"),
]


class _Store:
    def __init__(self, stages: list[dict[str, Any]]) -> None:
        self.stages = stages

    def list_stages(self, project_id: str, run_id: str) -> list[dict[str, Any]]:
        return self.stages


@pytest.fixture
def harness(monkeypatch):
    state: dict[str, Any] = {
        "stages": [],
        "reports": [],
        "profiles": [],
        "completeness": "complete",
    }

    @contextmanager
    def store():
        yield _Store(state["stages"])

    class Reconciler:
        def __init__(self, _store, _source) -> None:
            pass

        def reconcile(self, project_id, run_id, profile):
            state["profiles"].append(profile)
            return SimpleNamespace(evidence_completeness=state["completeness"], missing_evidence=())

    monkeypatch.setattr(promotion, "default_run_evidence_store", store)
    monkeypatch.setattr(promotion, "RunReconciler", Reconciler)
    monkeypatch.setattr(promotion, "discover_evidence_contributions", lambda: CONTRIBUTIONS)
    monkeypatch.setattr(promotion, "_project_id_for_run", lambda _run: "project")
    monkeypatch.setattr(
        promotion, "write_wap_report", lambda run_id, **fields: state["reports"].append(fields)
    )
    return state


def _instance(name: str = "dagster"):
    return SimpleNamespace(evidence_source=lambda project_id: SimpleNamespace(name=name))


def _run(*assets: str):
    return SimpleNamespace(
        run_id="physical", tags={"phlo/run_id": "logical"}, asset_selection=list(assets) or None
    )


def _reconcile(run, instance, *, asset_tags, catalog_provider="nessie") -> bool:
    token = promotion._EVIDENCE_CONTEXT.set(
        promotion.EvidenceContext(asset_tags=asset_tags, catalog_provider=catalog_provider)
    )
    try:
        return promotion._reconcile_promoted_wap_run(run, instance, report=True)
    finally:
        promotion._EVIDENCE_CONTEXT.reset(token)


def test_ingest_only_run_is_not_held_to_transform_evidence(harness) -> None:
    tags = {"events": evidence_providers_tag("dlt", "pandera"), "model": {}}
    harness["stages"] = [{"provider": "iceberg"}, {"provider": "hook"}, {"provider": "dagster"}]

    assert _reconcile(_run("events"), _instance(), asset_tags=tags) is True

    (report,) = harness["reports"]
    assert report["evidence_completeness"] == "complete"
    assert report["missing_evidence"] == []
    assert report["evidence_profile"]["available"] is True
    assert report["evidence_profile"]["contributions"] == [
        "dagster.terminal",
        "dlt.ingest",
        "iceberg.snapshot",
        "nessie.catalog",
        "pandera.check",
    ]
    (profile,) = harness["profiles"]
    assert {(stage.stage_type, stage.provider) for stage in profile.stages} == {
        ("ingest", "dlt"),
        ("check", "pandera"),
        ("publish", "iceberg"),
        ("publish", "nessie"),
    }


def test_run_that_declared_a_transform_must_show_its_evidence(harness) -> None:
    tags = {"events": evidence_providers_tag("dlt"), "model": evidence_providers_tag("dbt")}

    _reconcile(_run(), _instance(), asset_tags=tags)

    assert "dbt.transform" in harness["reports"][0]["evidence_profile"]["contributions"]


def test_unreadable_definitions_require_every_contribution(harness) -> None:
    _reconcile(_run("events"), _instance(), asset_tags=None)

    contributions = harness["reports"][0]["evidence_profile"]["contributions"]
    assert contributions == sorted(c.contribution_id for c in CONTRIBUTIONS)


def test_catalogue_without_evidence_reports_incomplete(harness) -> None:
    tags = {"events": evidence_providers_tag("dlt")}

    _reconcile(_run("events"), _instance(), asset_tags=tags, catalog_provider="unknowncat")

    (report,) = harness["reports"]
    assert report["evidence_completeness"] == "incomplete"
    assert report["evidence_profile"]["available"] is False
    assert "contribution:unknowncat.wap" in report["missing_evidence"]


def test_other_orchestrators_bring_their_own_terminal_evidence(harness) -> None:
    tags = {"events": evidence_providers_tag("dlt")}

    _reconcile(_run("events"), _instance("airflow"), asset_tags=tags)

    (report,) = harness["reports"]
    assert "dagster.terminal" not in report["evidence_profile"]["contributions"]
    assert "contribution:airflow.wap" in report["missing_evidence"]


def test_unnamed_evidence_source_is_refused(harness) -> None:
    assert _reconcile(_run("events"), _instance(""), asset_tags={}) is False
    assert harness["reports"] == []
