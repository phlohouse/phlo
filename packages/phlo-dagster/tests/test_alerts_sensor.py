"""The phlo.yaml alerts sensor against a real Dagster instance."""

from __future__ import annotations

import json
from pathlib import Path

import dagster as dg
import pytest

import phlo.alerts as alerts
from phlo.capabilities import AlertDestinationSpec
from phlo.capabilities.alerts import AlertDeliveryError
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.config.project import clear_config_cache
from phlo_dagster.alerts_sensor import phlo_alerts_sensor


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
    destination = Recorder()
    register_capability(
        "alert_destination", AlertDestinationSpec(name="hook", provider=destination)
    )
    yield destination
    clear_capabilities("alert_destination")
    clear_config_cache()


def _tick(instance, cursor):
    result = phlo_alerts_sensor(dg.build_sensor_context(instance=instance, cursor=cursor))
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


def test_cursor_does_not_advance_when_delivery_fails(recorder) -> None:
    with dg.instance_for_test() as instance:
        cursor = _tick(instance, None)
        broken_job.execute_in_process(instance=instance, raise_on_error=False)
        recorder.fail = True
        with pytest.raises(AlertDeliveryError):
            _tick(instance, cursor)
        recorder.fail = False
        _tick(instance, cursor)
        assert [event.kind for event in recorder.events] == ["run_failed"]
        assert json.loads(cursor)["runs"] >= 0


def test_sensor_is_registered_only_when_alerts_are_on(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    clear_config_cache()
    assert not alerts.alerts_enabled()
    (tmp_path / "phlo.yaml").write_text("name: demo\nalerts: hook://x\n", encoding="utf-8")
    clear_config_cache()
    assert alerts.alerts_enabled()
    assert phlo_alerts_sensor.default_status == dg.DefaultSensorStatus.RUNNING
