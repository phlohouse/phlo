"""Days that a schedule missed are loaded one by one, then the models that read them."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime

import dagster as dg
import pytest
from phlo.capabilities.load_history import AssetLoad
from phlo.capabilities.specs import AssetSpec, MaterializeResult, PartitionSpec, RunSpec

from phlo_dagster import catch_up, wap_schedules
from phlo_dagster.adapter import CRON_SENSOR_NAME, DagsterOrchestratorAdapter
from phlo_dagster.load_history import _record
from phlo_dagster.pauses import paused_assets

CRON = "0 6 * * *"
NOW = datetime(2026, 3, 10, 6, 5, tzinfo=UTC)
DAILY = PartitionSpec(kind="daily")


def _asset(key: str, deps: tuple[str, ...] = (), partitions=None) -> AssetSpec:
    return AssetSpec(
        key=key,
        group=None,
        description=None,
        deps=list(deps),
        partitions=partitions,
        run=RunSpec(fn=lambda _context: [MaterializeResult()], cron=CRON),
    )


ASSETS = [_asset("orders", partitions=DAILY), _asset("sales", ("orders",)), _asset("other")]


def _definitions() -> dg.Definitions:
    return DagsterOrchestratorAdapter().build_definitions(assets=ASSETS, checks=[], resources=[])


def _load(instance, *days: str) -> None:
    for day in days:
        _record(instance, dg.AssetKey("orders"), AssetLoad("orders", day, NOW, None))


@pytest.fixture
def ticks(monkeypatch):
    """Evaluate the sensor and run what it asks for, as the daemon would."""
    definitions = _definitions()
    assert catch_up.CATCH_UP_SENSOR_NAME in {sensor.name for sensor in definitions.sensors or []}

    def run(instance, sensor, cursor=None, *, launch=True):
        with dg.build_sensor_context(instance=instance, cursor=cursor) as context:
            result = sensor(context)
        for request in result.run_requests if launch else ():
            dg.materialize(
                list(definitions.assets),
                selection=request.asset_selection,
                partition_key=request.partition_key,
                tags=request.tags,
                instance=instance,
            )
        asked = [
            (request.partition_key, [key.to_user_string() for key in request.asset_selection])
            for request in result.run_requests
        ]
        return asked, result.cursor

    return run


def test_missed_days_run_one_after_the_other_and_models_last(ticks):
    sensor = catch_up.build_catch_up_sensor({CRON: ASSETS}, ASSETS, now=lambda: NOW)
    with dg.instance_for_test() as instance:
        _load(instance, "2026-03-05", "2026-03-07")
        seen, cursor = [], None
        for _ in range(5):
            asked, cursor = ticks(instance, sensor, cursor)
            seen += asked
        assert seen == [
            ("2026-03-06", ["orders"]),
            ("2026-03-08", ["orders"]),
            (None, ["sales"]),
        ]


def test_what_the_missed_days_read_is_built_before_them(monkeypatch):
    assets = [
        _asset("shops"),
        _asset("orders", ("shops",), partitions=DAILY),
        _asset("sales", ("orders",)),
    ]
    steps = catch_up._steps({"2026-03-08": [assets[1]]}, assets, assets)
    assert [(step["day"], step["keys"]) for step in steps] == [
        (None, ["shops"]),
        ("2026-03-08", ["orders"]),
        (None, ["sales"]),
    ]

    launched = []
    monkeypatch.setattr(
        wap_schedules,
        "launch_unattended_wap",
        lambda _trigger, keys, partition, partitioned: launched.append(
            (keys, partition, list(partitioned))
        ),
    )
    days = {"2026-03-07": [assets[1]], "2026-03-08": [assets[1]]}
    monkeypatch.setattr(catch_up, "missed_days", lambda *_args: days)
    keys = ["orders", "sales", "shops"]
    with (
        dg.instance_for_test() as instance,
        dg.build_schedule_context(instance=instance) as context,
    ):
        wap_schedules._launch_missed_days(context, "s", CRON, [assets[1]], keys, assets, NOW)
    assert launched == [
        (["shops", "orders"], "2026-03-07", ["orders"]),
        (["orders"], "2026-03-08", ["orders"]),
    ]


def test_the_next_day_waits_for_the_run_of_the_one_before(ticks):
    sensor = catch_up.build_catch_up_sensor({CRON: ASSETS}, ASSETS, now=lambda: NOW)
    with dg.instance_for_test() as instance:
        _load(instance, "2026-03-05")
        asked, cursor = ticks(instance, sensor)
        name = json.loads(cursor)[CRON]["running"]
        run = instance.create_run_for_job(
            _waiting,
            tags={"phlo/catch_up": name},
        )
        assert asked == [("2026-03-06", ["orders"])]
        assert ticks(instance, sensor, cursor)[0] == []
        instance.report_run_canceled(run)
        assert ticks(instance, sensor, cursor)[0] == [("2026-03-07", ["orders"])]


@dg.job
def _waiting() -> None: ...


def test_nothing_is_missed_in_a_new_project_or_when_turned_off(ticks, tmp_path, monkeypatch):
    sensor = catch_up.build_catch_up_sensor({CRON: ASSETS}, ASSETS, now=lambda: NOW)
    with dg.instance_for_test() as instance:
        assert ticks(instance, sensor)[0] == []
    assert catch_up.build_catch_up_sensor({CRON: ASSETS[1:]}, ASSETS) is None
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("schedules: {catch_up_days: 0}\n")
    assert catch_up.build_catch_up_sensor({CRON: ASSETS}, ASSETS) is None


def test_under_wap_the_schedule_launches_missed_days_before_its_own_run(monkeypatch):
    launched = []

    def launch(trigger, keys, partition, partitioned=None):
        launched.append((trigger.occurrence, keys, partition))
        if partition == "2026-03-07":
            raise RuntimeError("no catalogue")
        return "ok"

    monkeypatch.setattr(wap_schedules, "launch_unattended_wap", launch)
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    key = dg.AssetKey("orders")
    schedule = wap_schedules.build_wap_cron_schedule(
        CRON, [key], dg.DailyPartitionsDefinition("2026-01-01"), daily=ASSETS[:1]
    )
    tick = datetime(2026, 3, 10, 6, tzinfo=UTC)
    with dg.instance_for_test() as instance:
        _load(instance, "2026-03-06")
        with dg.build_schedule_context(instance=instance, scheduled_execution_time=tick) as context:
            schedule.evaluate_tick(context)
    assert launched == [
        ("2026-03-09:missed:2026-03-07", ["orders"], "2026-03-07"),
        ("2026-03-09:missed:2026-03-08", ["orders"], "2026-03-08"),
        (tick.isoformat(), ["orders"], "2026-03-09"),
    ]


def test_a_table_on_another_schedule_is_built_again_with_the_day(monkeypatch):
    """``lines`` and ``late`` ran at their own time, without the day of ``orders`` that failed."""
    since = PartitionSpec(kind="daily", start_date=date(2026, 3, 1))
    assets = [
        ASSETS[0],
        replace(_asset("lines", ("orders",), DAILY), run=RunSpec(fn=lambda _c: [], cron="@daily")),
        replace(_asset("late", ("lines",), since), run=RunSpec(fn=lambda _c: [], cron="@daily")),
    ]
    launched = []
    monkeypatch.setattr(
        wap_schedules,
        "launch_unattended_wap",
        lambda trigger, keys, day, _partitioned: launched.append((trigger.occurrence, keys, day)),
    )
    with dg.instance_for_test() as instance:
        _load(instance, "2026-03-06", "2026-03-08")
        for key in ("lines", "late"):
            for day in ("2026-03-06", "2026-03-07", "2026-03-08"):
                _record(instance, dg.AssetKey(key), AssetLoad(key, day, NOW, None))
        missed = catch_up.missed_days(instance, CRON, ASSETS[:1], NOW, assets)
        # A context opens this folder once more, and later tests find it gone unless it is closed.
        with dg.build_schedule_context(instance=instance) as context:
            wap_schedules._launch_missed_days(
                context, "s", CRON, ASSETS[:1], ["orders"], assets, NOW
            )
        sensor = catch_up.build_catch_up_sensor({CRON: ASSETS[:1]}, assets, now=lambda: NOW)
        assert sensor is not None
        with dg.build_sensor_context(instance=instance) as context:
            [request] = sensor(context).run_requests
    assert {day: [spec.key for spec in late] for day, late in missed.items()} == {
        "2026-03-07": ["orders", "lines", "late"]
    }
    assert launched == [
        ("2026-03-09:missed:2026-03-07", ["orders", "lines"], "2026-03-07"),
        ("2026-03-09:missed:2026-03-07:1", ["late"], "2026-03-07"),
    ]
    assert {key.to_user_string() for key in request.asset_selection} == {"orders", "lines"}


def test_a_paused_schedule_loads_no_missed_days_until_it_is_resumed(turn):
    repository = _definitions().get_repository_def()
    with dg.instance_for_test() as instance:
        _load(instance, "2026-03-08")

        def look(day: int, cursor=None):
            sensor = catch_up.build_catch_up_sensor(
                {CRON: ASSETS}, ASSETS, now=lambda: NOW.replace(day=day)
            )
            with dg.build_sensor_context(
                instance=instance, cursor=cursor, repository_def=repository
            ) as context:
                result = sensor(context)
            return [request.partition_key for request in result.run_requests], result.cursor

        turn(instance, repository, CRON_SENSOR_NAME, on=False)
        asked, cursor = look(10)
        assert asked == []
        asked, cursor = look(11, cursor)
        assert asked == []
        # The days of the pause are missed days now.
        turn(instance, repository, CRON_SENSOR_NAME, on=True)
        assert look(11, cursor)[0] == ["2026-03-09"]


def test_a_pause_holds_for_the_assets_that_nothing_else_starts(turn):
    repository = dg.Definitions(
        assets=_definitions().assets,
        sensors=[
            dg.AutomationConditionSensorDefinition(
                name, target=[key], default_status=dg.DefaultSensorStatus.RUNNING
            )
            for name, key in (("theirs", "orders"), ("ours", "sales"))
        ],
        schedules=[
            dg.ScheduleDefinition(
                name="nightly",
                cron_schedule=CRON,
                target=dg.AssetSelection.assets("sales", "other"),
                default_status=dg.DefaultScheduleStatus.RUNNING,
            )
        ],
    ).get_repository_def()
    with dg.instance_for_test() as instance:
        assert paused_assets(instance, repository) == set()
        turn(instance, repository, "ours", on=False)
        assert paused_assets(instance, repository) == set()
        turn(instance, repository, "nightly", on=False)
        assert paused_assets(instance, repository) == {dg.AssetKey("sales"), dg.AssetKey("other")}
