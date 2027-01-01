"""Unattended WAP launches: identity per trigger, prepared launch, recorded author."""

from __future__ import annotations

import json
from datetime import UTC, datetime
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
    monkeypatch.setattr("phlo_dagster.operations.dagster_answers", lambda url: True)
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
    tick = datetime(2026, 12, 17, 2, 0, tzinfo=UTC)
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
    tick = datetime(2026, 12, 17, 2, 0, tzinfo=UTC)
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


def _running_report(root, logical, assets):
    from phlo.wap_evidence import WapEvidence

    evidence = WapEvidence(root)
    evidence.directory.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "launched",
        "created_at": datetime.now(UTC).isoformat(),
        "asset_selection": assets,
    }
    evidence.report_path(logical).write_text(json.dumps(report))
    return evidence.report_path(logical)


def test_a_tick_waits_while_an_earlier_run_of_its_assets_is_unsettled(launcher, monkeypatch):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    report = _running_report(launcher.root, "cron-earlier", ["events"])
    trigger = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:32:00+00:00")

    message = wap_schedules.launch_unattended_wap(trigger, ["events"], "2026-12-17")

    assert "waits for earlier runs" in message and "cron-earlier" in message
    assert launcher.calls == {}
    (queued,) = WapLaunchQueue(launcher.root).queued()
    assert queued.logical_run_id == trigger.logical_run_id
    assert queued.launch["partition_key"] == "2026-12-17"
    assert queued.launch["partitioned_keys"] == ["events"]

    # The queued-launch sensor starts it once the earlier run settles.
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    sensor = wap_schedules.build_wap_queued_launch_sensor()
    result = sensor.evaluate_tick(dg.build_sensor_context())
    assert launcher.calls == {}
    assert result.skip_message == "No queued WAP launch is ready."

    report.write_text(report.read_text().replace('"launched"', '"promoted"'))
    result = sensor.evaluate_tick(dg.build_sensor_context())
    assert launcher.calls["prepare"]["logical_run_id"] == trigger.logical_run_id
    assert launcher.calls["submit"]["partition_key"] == "2026-12-17"
    assert "dagster-run-1" in result.skip_message
    assert WapLaunchQueue(launcher.root).queued() == []


def test_runs_of_other_assets_launch_at_once(launcher):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    _running_report(launcher.root, "cron-earlier", ["orders"])
    trigger = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:32:00+00:00")

    wap_schedules.launch_unattended_wap(trigger, ["events"], None)

    assert launcher.calls["prepare"]["logical_run_id"] == trigger.logical_run_id
    assert WapLaunchQueue(launcher.root).queued() == []


def test_a_launch_that_fails_leaves_the_queue(launcher, monkeypatch):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    def refuse(**kwargs):
        raise RuntimeError("catalogue down")

    monkeypatch.setattr("phlo.orchestrators.wap.launch.prepare_wap_launch", refuse)
    trigger = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:32:00+00:00")

    with pytest.raises(RuntimeError, match="catalogue down"):
        wap_schedules.launch_unattended_wap(trigger, ["events"], None)
    assert WapLaunchQueue(launcher.root).queued() == []


def test_ticks_while_a_launch_waits_join_it(launcher):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    _running_report(launcher.root, "cron-earlier", ["events"])
    waiting = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:32:00+00:00")
    later = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:33:00+00:00")
    wap_schedules.launch_unattended_wap(waiting, ["events"], "2026-12-17")

    message = wap_schedules.launch_unattended_wap(later, ["events"], "2026-12-17")

    assert "already waiting" in message and waiting.logical_run_id in message
    assert [q.logical_run_id for q in WapLaunchQueue(launcher.root).queued()] == [
        waiting.logical_run_id
    ]


def test_a_launch_another_evaluation_is_preparing_is_not_launched_again(launcher):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    # A watch sensor and the queued-launch sensor found the same launch ready
    # at once: the one without the claim leaves it alone.
    trigger = wap_schedules.WapTrigger("watch", "phlo_watch_inbox", "change-1")
    queue = WapLaunchQueue(launcher.root)
    queue.enqueue(trigger.logical_run_id, ["inbox"], {"kind": "watch"})
    with queue.claim(trigger.logical_run_id):
        message = wap_schedules.launch_unattended_wap(trigger, ["inbox"], None)

    assert "being launched by another evaluation" in message
    assert launcher.calls == {}


def test_the_queued_launch_sensor_leaves_a_person_s_launch_to_their_command(launcher, monkeypatch):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    # phlo run waiting in line holds a queue entry with no trigger.
    WapLaunchQueue(launcher.root).enqueue("manual-1", ["events"], joinable=False)
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)

    result = wap_schedules.build_wap_queued_launch_sensor().evaluate_tick(dg.build_sensor_context())

    assert result.skip_message == "No queued WAP launch is ready."
    assert launcher.calls == {}
    assert [item.logical_run_id for item in WapLaunchQueue(launcher.root).queued()] == ["manual-1"]


def test_a_launch_requested_through_the_api_is_started_by_the_queued_launch_sensor(launcher):
    """The Observatory's Materialize button queues a WAP launch; Dagster prepares it."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(launcher.root)
    queued = request_launch(
        queue,
        assets=["orders"],
        requested_by="user:ana",
        request_id="idem-1",
        partition_key="2026-12-16",
        partitioned_keys=["orders"],
        tags={"phlo/actor": "user:ana", "phlo/materialize_mode": "latest"},
    )
    context = dg.build_sensor_context()

    wap_schedules._start_queued_launches(context)

    assert launcher.calls["prepare"] == {
        "logical_run_id": queued.logical_run_id,
        "asset_selection": ["orders"],
        "partitioning": WapPartitioning("2026-12-16", ("orders",)),
    }
    assert launcher.calls["submit"]["extra_tags"] == {
        "phlo/actor": "user:ana",
        "phlo/materialize_mode": "latest",
        "phlo/trigger": "request",
    }
    assert queue.get(queued.logical_run_id) is None


def test_a_requested_launch_waits_behind_an_unsettled_run_of_its_assets(launcher):
    from phlo.orchestrators.wap.launch import write_wap_report
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    write_wap_report("earlier", status="launched", asset_selection=["orders"])
    queue = WapLaunchQueue(launcher.root)
    queued = request_launch(queue, assets=["orders"], requested_by="a", request_id="k")

    wap_schedules._start_queued_launches(dg.build_sensor_context())

    assert launcher.calls == {}
    assert queue.get(queued.logical_run_id) is not None


def test_a_requested_launch_that_fails_to_prepare_ends_rejected(launcher, monkeypatch):
    """Nothing asks again for an Observatory request, so a failure must be visible."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch
    from phlo.wap_evidence import WapEvidence

    def prepare(**_):
        raise RuntimeError("catalogue unavailable")

    monkeypatch.setattr("phlo.orchestrators.wap.launch.prepare_wap_launch", prepare)
    queue = WapLaunchQueue(launcher.root)
    queued = request_launch(queue, assets=["orders"], requested_by="a", request_id="k")

    wap_schedules._start_queued_launches(dg.build_sensor_context())

    report = WapEvidence(launcher.root).read_report(queued.logical_run_id)
    assert report["status"] == "launch_rejected"
    assert report["failure_reason"] == "launch_failed"
    assert "catalogue unavailable" in report["launch_error"]
    assert queue.get(queued.logical_run_id) is None
    # A retried request finds the outcome instead of queueing again.
    request_launch(queue, assets=["orders"], requested_by="a", request_id="k")
    assert queue.get(queued.logical_run_id) is None


def test_a_tick_is_not_lost_while_the_webserver_is_down(launcher, monkeypatch):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    monkeypatch.setattr("phlo_dagster.operations.dagster_answers", lambda url: False)
    trigger = wap_schedules.WapTrigger("cron", "phlo_wap_cron_abc", "2026-12-17T10:32:00+00:00")

    with pytest.raises(wap_schedules.DagsterUnavailable, match="stays in line"):
        wap_schedules.launch_unattended_wap(trigger, ["events"], "2026-12-17")
    assert launcher.calls == {}  # No staging branch is left behind.

    monkeypatch.setattr("phlo_dagster.operations.dagster_answers", lambda url: True)
    wap_schedules._start_queued_launches(dg.build_sensor_context())
    assert launcher.calls["prepare"]["logical_run_id"] == trigger.logical_run_id
    assert WapLaunchQueue(launcher.root).queued() == []


def test_a_launch_dagster_refused_is_made_again_a_few_times(launcher, monkeypatch):
    from phlo.orchestrators.wap.launch import WapLaunchError, write_wap_report
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    prepared: list[str] = []
    refusing = [True]

    def prepare(**kwargs):
        prepared.append(kwargs["logical_run_id"])
        return SimpleNamespace(logical_run_id=kwargs["logical_run_id"])

    async def submit(launch, **_kwargs):
        if refusing[0]:
            write_wap_report(
                launch.logical_run_id, status="launch_rejected", failure_reason="launch_rejected"
            )
            raise WapLaunchError("the code location is loading", rejected=True)
        return "dagster-run-9"

    monkeypatch.setattr("phlo.orchestrators.wap.launch.prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.wap_launch.submit_wap_launch", submit)
    trigger = wap_schedules.WapTrigger("watch", "phlo_watch_docs", "change-7")

    with pytest.raises(WapLaunchError):
        wap_schedules.launch_unattended_wap(trigger, ["docs"], None)
    refusing[0] = False
    result = wap_schedules.build_wap_queued_launch_sensor().evaluate_tick(dg.build_sensor_context())
    assert "dagster-run-9" in result.skip_message
    assert len(set(prepared)) == 2
    assert prepared[0] == trigger.logical_run_id

    # One that is always refused ends after a few attempts.
    refusing[0] = True
    prepared.clear()
    other = wap_schedules.WapTrigger("watch", "phlo_watch_docs", "change-8")
    with pytest.raises(WapLaunchError):
        wap_schedules.launch_unattended_wap(other, ["docs"], None)
    for _ in range(10):
        wap_schedules._start_queued_launches(dg.build_sensor_context())
    assert len(set(prepared)) == len(prepared) == wap_schedules.LAUNCH_ATTEMPTS
    assert WapLaunchQueue(launcher.root).queued() == []
    # The source still shows the same change: it is not launched for ever.
    message = wap_schedules.launch_unattended_wap(other, ["docs"], None)
    assert "already launched (launch_rejected)" in message


def test_a_launch_overtaken_while_it_prepared_is_not_submitted(launcher, monkeypatch):
    """Its process slept meanwhile; the schedule goes on to its next attempt, behind the other."""
    from phlo.orchestrators.wap import launch, serial

    trigger = wap_schedules.WapTrigger("cron", "nightly", "2026-12-17T10:30:00+00:00")
    other = serial.WapLaunchQueue(launcher.root)

    def prepare(**kwargs):
        earlier = other.enqueue(
            "watch-1", ["events"], build="other", now=datetime(2026, 1, 1, tzinfo=UTC)
        )
        later = datetime.now(UTC) + serial.CLAIM_STALE_AFTER * 2
        assert other.start(earlier, now=later) == []
        assert launch.write_wap_report(kwargs["logical_run_id"], status="branch_created")

    monkeypatch.setattr("phlo.orchestrators.wap.launch.prepare_wap_launch", prepare)
    with pytest.raises(serial.StartOvertaken):
        wap_schedules.launch_unattended_wap(trigger, ["events"], None)

    assert "submit" not in launcher.calls
    again = wap_schedules.WapTrigger("cron", "nightly", trigger.occurrence, 2)
    assert {queued.logical_run_id for queued in other.queued()} == {
        "watch-1",
        again.logical_run_id,
    }
