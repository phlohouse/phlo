"""A watched asset gets a sensor that starts one run per distinct set of changes."""

from __future__ import annotations

import dagster as dg
import pytest
from phlo.capabilities.specs import AssetSpec, PartitionSpec, RunSpec, WatchSpec

from phlo_dagster import adapter


def _definitions(watch: WatchSpec | None, content_partitions=None, **run_options):
    specs = [
        AssetSpec(
            key="files_docs",
            group="files",
            description=None,
            run=RunSpec(fn=lambda runtime: [], watch=watch, **run_options),
        ),
        AssetSpec(
            key="files_docs_content",
            group="files",
            description=None,
            deps=["files_docs"],
            partitions=content_partitions,
            run=RunSpec(fn=lambda runtime: []),
        ),
    ]
    return adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=specs, checks=[], resources=[]
    )


@pytest.fixture(autouse=True)
def _wap_off(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=False)
    )


def test_change_key_starts_a_run_of_the_asset_and_its_companions():
    keys = iter(["abc", None])
    definitions = _definitions(
        WatchSpec(fn=lambda: next(keys), interval_seconds=30, with_assets=("files_docs_content",))
    )
    sensor = definitions.resolve_sensor_def("phlo_watch_files_docs")
    assert sensor.minimum_interval_seconds == 30
    assert sensor.default_status == dg.DefaultSensorStatus.RUNNING
    context = dg.build_sensor_context(definitions=definitions)
    [request] = sensor.evaluate_tick(context).run_requests
    assert request.run_key == "files_docs:abc"
    assert set(request.asset_selection) == {
        dg.AssetKey(["files_docs"]),
        dg.AssetKey(["files_docs_content"]),
    }
    assert request.tags["phlo/trigger"] == "watch"
    skipped = sensor.evaluate_tick(dg.build_sensor_context(definitions=definitions))
    assert skipped.run_requests == []
    assert "No changes" in (skipped.skip_message or "")


def test_no_watch_means_no_sensor():
    definitions = _definitions(None)
    assert not [
        sensor for sensor in definitions.sensors or [] if sensor.name.startswith("phlo_watch_")
    ]


def test_wap_watch_sensors_launch_one_wap_run_per_change(monkeypatch):
    """Under WAP a change is launched as a prepared WAP run, never a bare RunRequest."""
    from types import SimpleNamespace

    from phlo_dagster import wap_schedules

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    launches = []

    def launch(trigger, keys, partition, partitioned=()):
        launches.append((trigger, list(keys), partition))
        return f"Launched WAP run {trigger.logical_run_id}"

    monkeypatch.setattr(wap_schedules, "launch_unattended_wap", launch)
    changes = iter(["abc", None])
    definitions = _definitions(
        WatchSpec(fn=lambda: next(changes), with_assets=("files_docs_content",))
    )
    sensor = definitions.resolve_sensor_def("phlo_watch_files_docs")

    launched = sensor.evaluate_tick(dg.build_sensor_context(definitions=definitions))
    assert launched.run_requests == []
    [(trigger, keys, partition)] = launches
    assert (trigger.kind, trigger.name, trigger.occurrence) == (
        "watch",
        "phlo_watch_files_docs",
        "abc",
    )
    assert keys == ["files_docs", "files_docs_content"]
    assert partition is None
    assert trigger.tags == {"phlo/sensor_name": "phlo_watch_files_docs", "phlo/trigger": "watch"}
    assert "Launched WAP run" in (launched.skip_message or "")

    idle = sensor.evaluate_tick(dg.build_sensor_context(definitions=definitions))
    assert "No changes" in (idle.skip_message or "")
    assert len(launches) == 1


def test_sensor_names_are_safe():
    assert adapter._watch_sensor_name("raw.files/docs-1") == "phlo_watch_raw_files_docs_1"


def test_watch_interval_must_be_positive():
    with pytest.raises(ValueError, match="interval_seconds"):
        WatchSpec(fn=lambda: None, interval_seconds=0)


def test_a_watch_run_builds_the_latest_partition_of_partitioned_companions(monkeypatch):
    """A partitioned with_asset gets a partition; the unpartitioned watched one is rebuilt."""
    definitions = _definitions(
        WatchSpec(fn=lambda: "abc", with_assets=("files_docs_content",)),
        content_partitions=PartitionSpec(kind="daily"),
    )
    sensor = definitions.resolve_sensor_def("phlo_watch_files_docs")
    [request] = sensor.evaluate_tick(dg.build_sensor_context(definitions=definitions)).run_requests
    assert request.partition_key is not None

    from types import SimpleNamespace

    from phlo_dagster import wap_schedules

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    launches = []

    def launch(trigger, keys, partition, partitioned):
        launches.append((list(keys), partition, list(partitioned)))
        return "Launched WAP run"

    monkeypatch.setattr(wap_schedules, "launch_unattended_wap", launch)
    definitions = _definitions(
        WatchSpec(fn=lambda: "abc", with_assets=("files_docs_content",)),
        content_partitions=PartitionSpec(kind="daily"),
    )
    sensor = definitions.resolve_sensor_def("phlo_watch_files_docs")
    sensor.evaluate_tick(dg.build_sensor_context(definitions=definitions))
    [(keys, partition, partitioned)] = launches
    assert keys == ["files_docs", "files_docs_content"]
    assert partition == request.partition_key
    assert partitioned == ["files_docs_content"]
