"""A data product can be promoted once the checks of its latest run pass."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.capabilities.specs import AssetSpec
from phlo.config.settings import _get_config
from phlo.data_product.models import candidate_product_id
from phlo.data_product_projection import build_data_product_authority
from phlo.governance.surface import GovernanceSurface, GovernedTable
from phlo.run_evidence.models import PipelineRun, RunQualityResult, RunResource, RunStage
from phlo.run_evidence.store import SQLiteRunEvidenceStore

TABLE = "dlt_events"


@pytest.fixture
def evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "evidence.sqlite"
    monkeypatch.setenv("PHLO_PROJECT", "shop")
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_SQLITE_PATH", str(path))
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    _get_config.cache_clear()
    with SQLiteRunEvidenceStore(path) as store:
        yield store
    _get_config.cache_clear()


@pytest.fixture
def assets():
    """Say which asset writes which table."""

    def declare(tables: dict[str, dict]) -> None:
        for key, metadata in tables.items():
            register_capability(
                "asset", AssetSpec(key=key, group=None, description=None, metadata=metadata)
            )

    clear_capabilities("asset")
    yield declare
    clear_capabilities("asset")


def _run(store, day: int, checks: dict[str, bool], *, asset: str = TABLE, **result) -> None:
    run_id = f"run-{day}"
    store.append_pipeline_run(
        PipelineRun(
            project_id="shop",
            run_id=run_id,
            pipeline_name="materialize",
            started_at=datetime(2026, 1, day, tzinfo=UTC),
        )
    )
    store.append_stage(
        RunStage(
            project_id="shop",
            run_id=run_id,
            stage_id=f"load-{day}",
            stage_type="ingest",
            asset=asset,
            status="success",
        )
    )
    for check, passed in checks.items():
        store.append_quality_result(
            RunQualityResult(
                project_id="shop",
                run_id=run_id,
                quality_result_id=f"{run_id}-{check}",
                check_id=check,
                asset=asset,
                passed=passed,
                **result,
            )
        )


def _reasons(tmp_path: Path, name: str = TABLE, asked: str | None = None, **table) -> list[str]:
    details = {"owner": "data", "classifications": ("internal",), **table}
    authority = build_data_product_authority(
        str(tmp_path),
        store_mode="memory",
        surface=GovernanceSurface(tables={name: GovernedTable(table=name, **details)}),
    )
    return list(authority.readiness(candidate_product_id(asked or name), "promote").reasons)


def test_passing_checks_make_a_table_ready(tmp_path: Path, evidence) -> None:
    _run(evidence, 1, {"schema": False})
    _run(evidence, 2, {"schema": True, "count": True})

    assert _reasons(tmp_path) == []


def test_a_failed_check_in_the_latest_run_blocks(tmp_path: Path, evidence) -> None:
    _run(evidence, 1, {"schema": True})
    _run(evidence, 2, {"schema": True, "count": False})

    assert _reasons(tmp_path) == ["Every check that can stop a load has to pass first."]


def test_a_check_that_only_warns_does_not_block(tmp_path: Path, evidence) -> None:
    _run(evidence, 1, {"count": False}, severity="WARN", blocking=False)

    assert _reasons(tmp_path) == []


def test_a_load_without_checks_does_not_use_an_older_result(tmp_path: Path, evidence) -> None:
    _run(evidence, 1, {"schema": True})
    _run(evidence, 2, {})

    assert _reasons(tmp_path)


def test_a_table_that_never_ran_is_blocked(tmp_path: Path, evidence) -> None:
    del evidence

    assert _reasons(tmp_path)


def test_saying_that_a_table_has_personal_data_says_how_sensitive_it_is(
    tmp_path: Path, evidence
) -> None:
    _run(evidence, 1, {"schema": True})

    assert _reasons(tmp_path, classifications=(), pii=True) == []
    assert _reasons(tmp_path, classifications=()) == ["Nothing says how sensitive its data is."]


@pytest.mark.parametrize("declared", ["clinic.readings", "readings"])
@pytest.mark.parametrize("asked", ["clinic.readings", "readings", "Lake.Clinic.readings"])
def test_a_table_and_the_asset_that_writes_it_are_one(
    tmp_path: Path, evidence, assets, declared: str, asked: str
) -> None:
    assets({"readings": {"phlo/relation": "clinic.readings"}})
    _run(evidence, 1, {"range": True}, asset="readings")

    assert _reasons(tmp_path, declared, asked) == []

    _run(evidence, 2, {"range": False}, asset="readings")

    assert _reasons(tmp_path, declared, asked) == [
        "Every check that can stop a load has to pass first."
    ]


def test_a_table_of_the_same_name_in_another_schema_is_another_table(
    tmp_path: Path, evidence, assets
) -> None:
    assets(
        {
            "readings": {"phlo/relation": "clinic.readings"},
            "dlt_readings": {"phlo/relation": "raw.readings"},
        }
    )
    _run(evidence, 1, {"range": True}, asset="readings")

    assert _reasons(tmp_path, "clinic.readings") == []
    assert _reasons(tmp_path, "raw.readings")


def test_every_asset_that_writes_a_table_needs_checks(tmp_path: Path, evidence, assets) -> None:
    assets(
        {
            "dlt_old": {"phlo/relation": "raw.entries"},
            "dlt_new": {"phlo/relation": "raw.entries"},
        }
    )
    _run(evidence, 1, {"schema": True}, asset="dlt_old")
    assert _reasons(tmp_path, "raw.entries")

    _run(evidence, 2, {"schema": True}, asset="dlt_new")
    # Runs also say which table they wrote, which here does not tell whose run it was.
    for run in ("run-1", "run-2"):
        evidence.append_resource(
            RunResource(
                project_id="shop",
                run_id=run,
                resource_id=f"{run}-table",
                role="output",
                table_name="raw.entries",
            )
        )
    assert _reasons(tmp_path, "raw.entries") == []

    _run(evidence, 3, {}, asset="dlt_old")
    assert _reasons(tmp_path, "raw.entries")


def test_the_checks_of_a_table_say_nothing_about_its_refused_rows(
    tmp_path: Path, evidence, assets
) -> None:
    assets(
        {
            "dlt_events": {
                "phlo/relation": "raw.events",
                "rejected_rows_table": "raw.events__rejected",
            }
        }
    )
    _run(evidence, 1, {"schema": True}, asset="dlt_events")

    assert _reasons(tmp_path, "raw.events") == []
    assert _reasons(tmp_path, "raw.events__rejected")


def test_a_build_that_ran_no_checks_does_not_use_an_older_result(
    tmp_path: Path, evidence, assets
) -> None:
    """A build of several models has one stage without an asset, and names what it wrote."""
    assets({"readings": {"phlo/relation": "clinic.readings"}})
    _run(evidence, 1, {"range": True}, asset="readings")
    _run(evidence, 2, {}, asset="another")
    assert _reasons(tmp_path, "clinic.readings") == []

    evidence.append_resource(
        RunResource(
            project_id="shop",
            run_id="run-2",
            resource_id="written",
            resource_kind="transform_relation",
            role="output",
            table_name="clinic.readings",
        )
    )

    assert _reasons(tmp_path, "clinic.readings")
