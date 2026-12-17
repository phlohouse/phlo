"""Unattended WAP launches: identity per trigger, prepared launch, recorded author."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import dagster as dg
import pytest

from phlo.config_schema import WapConfig
from phlo.orchestrators.wap.context import WapPartitioning
from phlo.orchestrators.wap.promotion import _publication_commit_meta
from phlo_dagster import wap_schedules


@pytest.fixture
def launcher(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: WapConfig(enabled=True, dagster_url="http://localhost:3000/graphql"),
    )
    calls: dict = {}

    class Launch:
        logical_run_id = ""

    def prepare(**kwargs):
        calls["prepare"] = kwargs
        return Launch()

    async def submit(launch, **kwargs):
        calls["submit"] = kwargs
        return "dagster-run-1"

    monkeypatch.setattr("phlo.orchestrators.wap.launch.prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.wap_launch.submit_wap_launch", submit)
    return SimpleNamespace(calls=calls, root=tmp_path)


def test_a_trigger_prepares_seals_and_submits_one_wap_launch(launcher):
    trigger = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:30:00+00:00")

    message = wap_schedules.launch_unattended_wap(
        trigger, ["raw/a", "raw/b", "seed"], "2026-12-16", ["raw/a", "raw/b"]
    )

    assert launcher.calls["prepare"] == {
        "logical_run_id": trigger.logical_run_id,
        "asset_selection": ["raw/a", "raw/b", "seed"],
        "partitioning": WapPartitioning("2026-12-16", ("raw/a", "raw/b")),
    }
    submit = launcher.calls["submit"]
    assert submit["partition_key"] == "2026-12-16"
    assert submit["extra_tags"] == {
        "phlo/schedule_name": "phlo_wap_cron_abc",
        "phlo/trigger": "cron",
    }
    # The CLI's in-stack launcher keeps its journal in the same place.
    assert str(submit["journal_store"]._directory).endswith(".phlo/operations-journal")
    assert trigger.logical_run_id in message and "dagster-run-1" in message


def test_a_launched_trigger_is_never_launched_twice(launcher, monkeypatch):
    trigger = wap_schedules.WapTrigger("watch", "phlo_watch_docs", "change-7")
    monkeypatch.setattr(
        "phlo.wap_evidence.WapEvidence.read_report",
        lambda self, logical_id: (
            {"status": "promoted"} if logical_id == trigger.logical_run_id else None
        ),
    )

    message = wap_schedules.launch_unattended_wap(trigger, ["docs"], None)

    assert "already launched (promoted)" in message
    assert launcher.calls == {}


def test_trigger_identity_is_stable_and_distinct():
    tick = wap_schedules.WapTrigger("cron", "s", "2026-12-17T10:30:00+00:00")
    assert (
        tick.logical_run_id == wap_schedules.WapTrigger("cron", "s", tick.occurrence).logical_run_id
    )
    assert tick.logical_run_id.startswith("cron-")
    assert tick.logical_run_id != wap_schedules.WapTrigger("cron", "s", "other").logical_run_id
    assert (
        tick.logical_run_id
        != wap_schedules.WapTrigger("watch", "s", tick.occurrence).logical_run_id
    )


def test_a_partitioned_schedule_builds_the_latest_partition_at_its_tick(monkeypatch):
    launches = []
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    monkeypatch.setattr(
        wap_schedules,
        "launch_unattended_wap",
        lambda trigger, keys, partition, partitioned: (
            launches.append((partition, partitioned)) or "launched"
        ),
    )
    schedule = wap_schedules.build_wap_cron_schedule(
        "0 2 * * *",
        [dg.AssetKey("events")],
        dg.DailyPartitionsDefinition(start_date="2026-01-01"),
    )
    tick = datetime(2026, 12, 17, 2, 0, tzinfo=timezone.utc)
    with dg.build_schedule_context(scheduled_execution_time=tick) as context:
        schedule.evaluate_tick(context)
    assert launches == [("2026-12-16", ("events",))]


def test_a_schedule_skips_once_wap_is_turned_off(monkeypatch):
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: False)
    monkeypatch.setattr(
        wap_schedules,
        "launch_unattended_wap",
        lambda *_a: (_ for _ in ()).throw(AssertionError("must not launch")),
    )
    schedule = wap_schedules.build_wap_cron_schedule("0 2 * * *", [dg.AssetKey("events")], None)
    tick = datetime(2026, 12, 17, 2, 0, tzinfo=timezone.utc)
    with dg.build_schedule_context(scheduled_execution_time=tick) as context:
        result = schedule.evaluate_tick(context)
    assert "WAP is disabled" in (result.skip_message or "")


@pytest.mark.parametrize(
    ("tags", "author"),
    [
        ({"phlo/schedule_name": "phlo_wap_cron_abc"}, "schedule:phlo_wap_cron_abc"),
        ({"phlo/sensor_name": "phlo_watch_docs"}, "sensor:phlo_watch_docs"),
        ({"dagster/schedule_name": "nightly"}, "schedule:nightly"),
    ],
)
def test_the_schedule_or_sensor_authors_the_publication(monkeypatch, tmp_path, tags, author):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run = SimpleNamespace(tags=tags, run_id="r", job_name="__ASSET_JOB", asset_selection=None)
    assert _publication_commit_meta(run, "logical").authors == (author,)
