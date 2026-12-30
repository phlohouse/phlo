"""The project's schedule, the days it missed, and which tables are late."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import httpx
import pytest

from phlo.backup import cron
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import (
    AssetSpec,
    IsolatedWriteSpec,
    PartitionSpec,
    RunSpec,
    WatchSpec,
)
from phlo.config.project import ProjectConfigError, clear_config_cache, load_schedules_config
from phlo.exceptions import PhloConfigError
from phlo.orchestrators import platform_jobs
from phlo.orchestrators.asset_schedules import built_before, missed_partition_keys
from phlo.pipeline_validation import cron_problems

if TYPE_CHECKING:
    from pathlib import Path

DAILY = PartitionSpec(kind="daily")
NOW = datetime(2026, 3, 10, 9, tzinfo=UTC)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    def write(text: str) -> None:
        (tmp_path / "phlo.yaml").write_text(text, encoding="utf-8")
        clear_config_cache()

    write("name: shop\n")
    return write


def _asset(key: str, **run) -> AssetSpec:
    return AssetSpec(key=key, group=None, description=None, run=RunSpec(fn=lambda _: [], **run))


def _missed(slot: datetime, *loaded: str, on: str = "0 6 * * *", days: int = 7, zone=UTC):
    partitions = PartitionSpec(kind="daily", timezone=str(getattr(zone, "key", "UTC")))
    return missed_partition_keys(partitions, cron.parse(on), slot, zone, set(loaded), days)


def test_the_days_without_a_load_are_missed():
    slot = datetime(2026, 3, 10, 6, tzinfo=UTC)
    assert _missed(slot, "2026-03-04", "2026-03-06") == ["2026-03-05", "2026-03-07", "2026-03-08"]
    assert _missed(slot, "2026-03-04", days=2) == ["2026-03-07", "2026-03-08"]


def test_a_new_project_misses_nothing():
    assert _missed(datetime(2026, 3, 10, 6, tzinfo=UTC)) == []
    assert missed_partition_keys(None, cron.parse("0 6 * * *"), NOW, UTC, {"x"}, 7) == []


def test_only_days_the_schedule_had_a_run_for_are_missed():
    # Mondays: 2 March loaded 1 March, 9 March loads 8 March.
    slot = datetime(2026, 3, 9, 6, tzinfo=UTC)
    assert _missed(slot, "2026-02-15", on="0 6 * * 1", days=14) == ["2026-02-22", "2026-03-01"]


def test_a_day_on_which_the_clock_changes_is_missed_like_any_other():
    zone = ZoneInfo("America/New_York")
    slot = datetime(2026, 3, 10, 10, tzinfo=UTC)
    assert _missed(slot, "2026-03-06", zone=zone) == ["2026-03-07", "2026-03-08"]


def test_the_projects_schedule_starts_what_nothing_else_starts(project):
    project("schedules:\n  cron: 0 6 * * *\n")
    registry = CapabilityRegistry()
    for spec in (
        _asset("load"),
        _asset("own", cron="0 7 * * *"),
        _asset("never", cron="never"),
        _asset("watched", watch=WatchSpec(fn=lambda: None, with_assets=("follows",))),
        _asset("follows"),
        _asset("staged", isolated_write=IsolatedWriteSpec("staging", "loader")),
        AssetSpec(key="external", group=None, description=None),
    ):
        registry.register("asset", spec)
    crons = {spec.key: spec.run and spec.run.cron for spec in registry.list("asset")}
    assert crons == {
        "load": "0 6 * * *",
        "own": "0 7 * * *",
        "never": None,
        "watched": None,
        "follows": None,
        "staged": None,
        "external": None,
    }
    project("name: shop\n")
    assert [spec.run.cron for spec in registry.list("asset") if spec.key in {"load", "never"}] == [
        None,
        None,
    ]


def test_tables_that_missed_days_read_are_built_before_them():
    def table(key, *deps, daily=False):
        run = RunSpec(fn=lambda _: [], cron="@daily")
        days = DAILY if daily else None
        return AssetSpec(
            key=key, group="g", description=None, deps=list(deps), partitions=days, run=run
        )

    assets = [
        table("raw_shops"),
        table("shops", "raw_shops"),
        table("unrelated"),
        table("visits", daily=True),
        table("busy_shops", "visits"),
        table("orders", "shops", "busy_shops", daily=True),
        table("sales", "orders"),
    ]
    keys = [spec.key for spec in assets if spec.key != "raw_shops"]
    # Another schedule builds raw_shops; busy_shops reads days itself.
    assert built_before({"orders"}, keys, assets) == ["shops"]
    assert built_before(set(), keys, assets) == []


def test_never_is_a_valid_schedule():
    assert cron_problems("never") == []
    assert cron_problems("sometimes")


@pytest.mark.parametrize("bad", ["cron: hourly", "tidy: x", "catch_up_days: -1", "every: day"])
def test_a_wrong_setting_is_refused(project, bad):
    project(f"schedules:\n  {bad}\n")
    with pytest.raises(ProjectConfigError):
        load_schedules_config()


def _late(*assets, last=None, **options):
    return platform_jobs.freshness_events(assets, NOW, lambda _key: last, **options)


def test_a_scheduled_table_is_late_two_hours_after_its_time(project):
    orders = _asset("orders", cron="0 6 * * *")
    yesterday = NOW - timedelta(days=1)
    [event] = _late(orders, last=yesterday)
    assert event.title == "Late: orders"
    assert "due at 2026-03-10 06:00" in event.message
    assert not _late(orders, last=datetime(2026, 3, 10, 6, 1, tzinfo=UTC))
    assert not _late(orders), "one that never ran may be newer than its schedule's last run"
    assert not _late(_asset("orders"), last=yesterday)
    # Due at 08:00, so it has until 10:00.
    assert not _late(_asset("orders", cron="0 8 * * *"), last=yesterday)
    project("schedules: {late_after_hours: 0.5}\n")
    assert _late(_asset("orders", cron="0 8 * * *"), last=yesterday)


def test_a_table_is_not_late_right_after_a_pause_or_while_stopped(project):
    orders = _asset("orders", cron="0 6 * * *")
    last = NOW - timedelta(days=3)
    assert not _late(orders, last=last, awake_since=NOW - timedelta(minutes=5))
    assert _late(orders, last=last, awake_since=NOW - timedelta(hours=3))
    assert not _late(orders, last=last, stopped={"orders"})


def test_freshness_hours_warn_first_and_fail_later(project):
    def look(hours_ago):
        run = RunSpec(fn=lambda _: [], freshness_hours=(26, 48))
        spec = AssetSpec(key="orders", group="shop", description=None, run=run)
        return _late(spec, last=NOW - timedelta(hours=hours_ago))

    assert not look(26)
    [warned] = look(27)
    assert (warned.severity, warned.title) == ("warning", "Getting old: orders")
    assert "at least every 26 hours, and counts as late after 48;" in warned.message
    [failed] = look(49)
    assert (failed.severity, failed.title) == ("error", "Freshness check failed: orders")
    # The keys tell the two apart, or the warning would keep the failure quiet.
    assert warned.key != failed.key


def test_the_heartbeat_requests_its_address(project, monkeypatch):
    project("schedules: {heartbeat: 'https://hc.example/${HEARTBEAT_ID}'}\n")
    with pytest.raises(PhloConfigError, match="HEARTBEAT_ID"):
        platform_jobs.send_heartbeat()
    monkeypatch.setenv("HEARTBEAT_ID", "s3cret")
    asked = []

    def answer(url, **_options):
        asked.append(url)
        return httpx.Response(200 if len(asked) == 1 else 404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", answer)
    platform_jobs.send_heartbeat()
    assert asked == ["https://hc.example/s3cret"]
    with pytest.raises(RuntimeError) as failed:
        platform_jobs.send_heartbeat()
    assert "s3cret" not in str(failed.value)


def test_tidying_takes_every_table_and_fails_when_one_does(project, monkeypatch):
    project("schedules: {tidy: 0 4 * * 0}\n")
    assert platform_jobs.tidy_cron() == "0 4 * * 0"
    tables = ["raw.a", "raw.b"]
    monkeypatch.setattr(
        "phlo.storage.lake.lake_report", lambda _days: {"tables": [{"table": t} for t in tables]}
    )
    status = {"raw.a": "tidied", "raw.b": "tidied"}
    monkeypatch.setattr(
        "phlo.storage.lake.tidy_report",
        lambda names, **_: {"tables": [{"table": t, "status": status[t]} for t in names]},
    )
    assert [row["table"] for row in platform_jobs.tidy_tables()["tables"]] == tables
    status["raw.b"] = "failed"
    with pytest.raises(RuntimeError, match="raw.b"):
        platform_jobs.tidy_tables()


def test_a_start_date_is_the_first_day_that_can_be_missed():
    partitions = PartitionSpec(kind="daily", start_date=date(2026, 3, 8))
    slot = datetime(2026, 3, 10, 6, tzinfo=UTC)
    schedule = cron.parse("0 6 * * *")
    assert missed_partition_keys(partitions, schedule, slot, UTC, {"2026-03-07"}, 7) == [
        "2026-03-08"
    ]


def test_a_partitioning_no_orchestrator_knows_is_refused() -> None:
    """It would run as an asset without partitions, and nobody would be told."""
    with pytest.raises(ValueError, match="must be 'daily', not 'weekly'"):
        PartitionSpec(kind="weekly")
