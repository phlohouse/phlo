"""The retention job and schedule exist only when retention is configured."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import dagster as dg
from phlo.retention import RetentionPolicy, TablePolicy
from phlo.retention.enforce import RetentionReport, TableOutcome

from phlo_dagster import retention as ext

if TYPE_CHECKING:
    import pytest

POLICY = TablePolicy(
    "raw.events", RetentionPolicy("ts", timedelta(days=30)), "grp.events", "grp.events"
)


def test_nothing_configured_contributes_no_job_and_no_schedule() -> None:
    defs = ext.build_retention_definitions([])
    assert not defs.jobs and not defs.schedules


def test_configured_retention_adds_a_daily_running_schedule() -> None:
    defs = ext.build_retention_definitions([POLICY])
    [schedule] = defs.schedules
    assert schedule.name == ext.RETENTION_SCHEDULE_NAME
    assert schedule.cron_schedule == ext.DEFAULT_RETENTION_CRON
    assert schedule.default_status is dg.DefaultScheduleStatus.RUNNING
    assert [job.name for job in defs.jobs] == [ext.RETENTION_JOB_NAME]


def test_extension_is_discoverable_as_a_dagster_extension() -> None:
    from phlo_dagster.dagster_ext import DagsterExtensionPlugin

    plugin = ext.RetentionDagsterExtension()
    assert isinstance(plugin, DagsterExtensionPlugin)
    assert plugin.metadata.name == "retention"


def _run(monkeypatch: pytest.MonkeyPatch, report: RetentionReport) -> Any:
    monkeypatch.setattr(ext, "collect_policies", lambda: [POLICY])
    monkeypatch.setattr(ext, "run_retention", lambda policies: report)
    return ext.retention_job.execute_in_process(raise_on_error=False)


def test_a_run_records_what_was_deleted_on_the_run_and_the_asset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcome = TableOutcome(
        "raw.events", "ts", "2026-11-03T12:00:00+00:00", "deleted", rows=5, asset_key="grp.events"
    )
    result = _run(monkeypatch, RetentionReport(dry_run=False, enforcer="fmt", outcomes=[outcome]))
    assert result.success
    observed = [e for e in result.all_events if e.event_type_value == "ASSET_OBSERVATION"]
    assert [e.asset_observation_data.asset_observation.asset_key for e in observed] == [
        dg.AssetKey(["grp", "events"])
    ]
    [step_output] = [e for e in result.all_events if e.event_type_value == "STEP_OUTPUT"]
    metadata = step_output.event_specific_data.metadata
    assert metadata["rows_deleted"].value == 5
    assert metadata["enforcer"].value == "fmt"


def test_a_table_that_could_not_be_processed_fails_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = TableOutcome("raw.events", "ts", "x", "error", detail="boom")
    result = _run(monkeypatch, RetentionReport(dry_run=False, outcomes=[outcome]))
    assert not result.success
