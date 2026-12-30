"""A data product can be promoted once the checks of its latest run pass."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from phlo.config.settings import _get_config
from phlo.data_product.models import candidate_product_id
from phlo.data_product_projection import build_data_product_authority
from phlo.governance.surface import GovernanceSurface, GovernedTable
from phlo.run_evidence.models import PipelineRun, RunQualityResult, RunStage
from phlo.run_evidence.store import SQLiteRunEvidenceStore

if TYPE_CHECKING:
    from pathlib import Path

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


def _run(store, day: int, checks: dict[str, bool], **result) -> None:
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
            asset=TABLE,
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
                asset=TABLE,
                passed=passed,
                **result,
            )
        )


def _reasons(tmp_path: Path, **table) -> list[str]:
    details = {"owner": "data", "classifications": ("internal",), **table}
    authority = build_data_product_authority(
        str(tmp_path),
        store_mode="memory",
        surface=GovernanceSurface(tables={TABLE: GovernedTable(table=TABLE, **details)}),
    )
    return list(authority.readiness(candidate_product_id(TABLE), "promote").reasons)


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
