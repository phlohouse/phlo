"""The phlo.yaml alerts sensor against a real Dagster instance."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import dagster as dg
import phlo.alerts as alerts
import pytest
from phlo.capabilities import AlertDestinationSpec
from phlo.capabilities.alerts import AlertDeliveryError
from phlo.capabilities.load_history import AssetLoad
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.config.project import clear_config_cache

from phlo_dagster.adapter import CRON_SENSOR_NAME, DagsterOrchestratorAdapter
from phlo_dagster.alerts_sensor import phlo_alerts_sensor
from phlo_dagster.load_history import _record

if TYPE_CHECKING:
    from pathlib import Path


class Recorder:
    def __init__(self) -> None:
        self.events = []
        self.fail = False

    def match(self, url: str) -> int:
        return 10 if url.startswith("hook://") else 0

    def check(self, url: str) -> None:
        return None

    def send(self, url, event) -> None:
        if self.fail:
            raise AlertDeliveryError("HTTP 503")
        self.events.append(event)


@dg.asset
def orders() -> int:
    return 1


@dg.asset_check(asset=orders)
def orders_not_empty() -> dg.AssetCheckResult:
    return dg.AssetCheckResult(passed=False, description="0 rows")


@dg.op
def explode() -> None:
    raise RuntimeError("source API returned 500")


@dg.job
def broken_job() -> None:
    explode()


@pytest.fixture()
def recorder(tmp_path: Path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text(
        "name: demo\nalerts:\n  to: hook://x\n  events: [run_failed, check_failed]\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_config_cache()
    clear_capabilities("alert_destination")
    clear_capabilities("alert_source")
    # The sensor alerts on every late table, also one another test registered.
    clear_capabilities("asset")
    destination = Recorder()
    register_capability(
        "alert_destination", AlertDestinationSpec(name="hook", provider=destination)
    )
    yield destination
    clear_capabilities("alert_destination")
    clear_capabilities("asset")
    clear_config_cache()


def _tick(instance, cursor, repository=None):
    result = phlo_alerts_sensor(
        dg.build_sensor_context(instance=instance, cursor=cursor, repository_def=repository)
    )
    return result.cursor


def _consolidated(tmp_path: Path) -> dict:
    return {
        "event_log_storage": {
            "module": "dagster._core.storage.event_log",
            "class": "ConsolidatedSqliteEventLogStorage",
            "config": {"base_dir": str(tmp_path / "events")},
        }
    }


@pytest.mark.parametrize("storage", ["run_sharded", "consolidated"])
def test_failed_run_and_failed_check_alert_once(recorder, storage, tmp_path) -> None:
    overrides = _consolidated(tmp_path) if storage == "consolidated" else None
    with dg.instance_for_test(overrides=overrides) as instance:
        # Earlier history is not replayed when alerting is turned on.
        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        cursor = _tick(instance, None)
        assert recorder.events == []

        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        dg.materialize([orders, orders_not_empty], instance=instance)
        cursor = _tick(instance, cursor)

        kinds = sorted(event.kind for event in recorder.events)
        assert kinds == ["check_failed", "run_failed"]
        run = next(e for e in recorder.events if e.kind == "run_failed")
        assert run.title == "Run failed: broken_job" and run.project == "demo"
        assert "explode: RuntimeError: source API returned 500" in run.message
        check = next(e for e in recorder.events if e.kind == "check_failed")
        assert check.subject == "orders" and "0 rows" in check.message

        _tick(instance, cursor)
        assert len(recorder.events) == 2


def _wait_is_over(monkeypatch) -> None:
    monkeypatch.setattr("phlo.alerts.outbox._FIRST_WAIT", timedelta(0))


def test_an_alert_that_did_not_arrive_is_sent_on_a_later_tick(recorder, monkeypatch) -> None:
    _wait_is_over(monkeypatch)
    with dg.instance_for_test() as instance:
        cursor = _tick(instance, None)
        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        recorder.fail = True
        cursor = _tick(instance, cursor)
        recorder.fail = False
        cursor = _tick(instance, cursor)
        _tick(instance, cursor)
        assert [event.kind for event in recorder.events] == ["run_failed"]
        assert json.loads(cursor)["runs"] >= 0


def _materialized(instance, key: str, hours_ago: float) -> None:
    when = datetime.now(UTC) - timedelta(hours=hours_ago)
    _record(instance, dg.AssetKey(key), AssetLoad(key, None, when, None))


@pytest.fixture()
def dated_assets():
    clear_capabilities("asset")
    for key, window in (("late", (1, 2)), ("fresh", (23, 24)), ("undated", None)):
        register_capability(
            "asset",
            AssetSpec(
                key=key,
                group="demo",
                description=None,
                kinds=set(),
                tags={},
                metadata={},
                run=RunSpec(fn=lambda _: [], freshness_hours=window),
            ),
        )
    yield
    clear_capabilities("asset")


def test_late_table_alerts_once_per_late_spell(recorder, dated_assets) -> None:
    with dg.instance_for_test() as instance:
        for key in ("late", "fresh", "undated"):
            _materialized(instance, key, 5)
        cursor = _tick(instance, None)
        (event,) = recorder.events
        assert event.kind == "check_failed" and event.subject == "late"
        assert "at least every 2 hours" in event.message

        cursor = _tick(instance, cursor)
        assert len(recorder.events) == 1, "still late: already sent"

        _materialized(instance, "late", 0)
        cursor = _tick(instance, cursor)
        assert json.loads(cursor)["late"] == []
        assert len(recorder.events) == 1


@pytest.mark.parametrize("storage", ["run_sharded", "consolidated"])
def test_every_failed_check_is_sent_however_many_there_are(
    recorder, storage, tmp_path, monkeypatch
) -> None:
    # More failures than one page holds and than the sensor otherwise remembers.
    monkeypatch.setattr("phlo_dagster.alerts_sensor._PAGE_SIZE", 3)
    monkeypatch.setattr("phlo_dagster.alerts_sensor._SEEN_LIMIT", 2)
    many = [dg.AssetCheckSpec(name=f"check_{number}", asset="orders") for number in range(7)]

    @dg.multi_asset_check(specs=many)
    def broken_checks():
        for spec in many:
            yield dg.AssetCheckResult(asset_key=spec.asset_key, check_name=spec.name, passed=False)

    overrides = _consolidated(tmp_path) if storage == "consolidated" else None
    with dg.instance_for_test(overrides=overrides) as instance:
        cursor = _tick(instance, None)
        dg.materialize([orders, broken_checks], instance=instance)
        for _ in range(4):
            cursor = _tick(instance, cursor)

        assert sorted(event.title for event in recorder.events) == [
            f"Quality check failed: orders / check_{number}" for number in range(7)
        ]


def test_a_late_table_is_sent_again_when_delivery_failed(
    recorder, dated_assets, monkeypatch
) -> None:
    _wait_is_over(monkeypatch)
    with dg.instance_for_test() as instance:
        for key in ("late", "fresh"):
            _materialized(instance, key, 5)
        recorder.fail = True
        cursor = _tick(instance, None)
        recorder.fail = False
        _tick(instance, cursor)
        assert [event.subject for event in recorder.events] == ["late"]


def test_a_staged_write_does_not_make_a_table_fresh(recorder, dated_assets) -> None:
    @dg.asset
    def late() -> None: ...

    with dg.instance_for_test() as instance:
        for key in ("late", "fresh"):
            _materialized(instance, key, 5)
        # A held run wrote the table on its own branch; readers still see the old rows.
        dg.materialize([late], instance=instance, tags={"phlo/ref": "pipeline-run-held"})
        _tick(instance, None)
        assert [event.subject for event in recorder.events] == ["late"]


def test_sensor_is_registered_only_when_alerts_are_on(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    clear_config_cache()
    assert not alerts.alerts_enabled()
    (tmp_path / "phlo.yaml").write_text("name: demo\nalerts: hook://x\n", encoding="utf-8")
    clear_config_cache()
    assert alerts.alerts_enabled()
    assert phlo_alerts_sensor.default_status == dg.DefaultSensorStatus.RUNNING


def test_alerts_turned_off_and_on_again_bring_news_and_no_history(recorder, tmp_path):
    settings = tmp_path / "phlo.yaml"
    on = settings.read_text()
    with dg.instance_for_test() as instance:
        settings.write_text("name: demo\n")
        assert _tick(instance, None) == ""
        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        assert _tick(instance, "") == ""
        settings.write_text(on)
        cursor = _tick(instance, "")
        assert recorder.events == []
        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        _tick(instance, cursor)
    assert [event.kind for event in recorder.events] == ["run_failed"]


def test_a_table_whose_schedule_is_paused_is_not_late(recorder, turn) -> None:
    spec = AssetSpec(
        key="hourly", group=None, description=None, run=RunSpec(fn=lambda _: [], cron="0 * * * *")
    )
    register_capability("asset", spec)
    definitions = DagsterOrchestratorAdapter().build_definitions(
        assets=[spec], checks=[], resources=[]
    )
    repository = definitions.get_repository_def()
    # The sensor has run without a break for a day.
    now = datetime.now(UTC)
    cursor = json.dumps(
        {"at": now.isoformat(), "awake_since": (now - timedelta(days=1)).isoformat()}
    )
    with dg.instance_for_test() as instance:
        _materialized(instance, "hourly", 9)
        turn(instance, repository, CRON_SENSOR_NAME, on=False)
        _tick(instance, cursor, repository)
        assert recorder.events == []
        turn(instance, repository, CRON_SENSOR_NAME, on=True)
        _tick(instance, cursor, repository)
        assert [event.title for event in recorder.events] == ["Late: hourly"]
