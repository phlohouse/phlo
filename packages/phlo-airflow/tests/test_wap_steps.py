"""Behavioral checks for Airflow WAP batch preparation and schedule request guards."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from airflow.sdk.exceptions import AirflowFailException

from phlo_airflow import wap, wap_schedules


@pytest.mark.parametrize("enabled", [True, False])
def test_wap_enabled_returns_boolean_from_config(monkeypatch, enabled: bool) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=enabled),
    )
    assert wap.wap_enabled() is enabled


def test_start_batch_sets_deadline_after_now_plus_timeout_and_abandoned_window(
    monkeypatch,
) -> None:
    written: list[dict] = []

    class FakeLaunch:
        logical_run_id = "airflow-123"
        branch = "pipeline-run-airflow-123"
        tags = {"phlo/run_id": "airflow-123"}

        def record_launch_result(self, **kwargs) -> bool:
            return True

    monkeypatch.setattr(wap, "prepare_wap_launch", lambda **kwargs: FakeLaunch())
    monkeypatch.setattr(
        wap, "write_wap_report", lambda lid, **fields: written.append(fields) or True
    )

    before = datetime.now(UTC)
    batch = wap.start_batch(["orders"], logical_run_id="airflow-123", run_timeout=120)
    after = datetime.now(UTC)

    assert batch.batch_id == "airflow-batch-123"
    deadline = datetime.fromisoformat(written[0]["airflow_batch_deadline"])
    assert deadline >= before + timedelta(seconds=120) + wap.ABANDONED_AFTER
    assert deadline <= after + timedelta(seconds=120) + wap.ABANDONED_AFTER


def test_requested_launch_only_records_failure_when_missing_and_request_prefixed(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    recorded: list[str] = []

    class FakeQueue:
        def __init__(self, item) -> None:
            self._item = item

        def get(self, logical: str):
            return self._item

        def hold(self, logical: str):
            return None

    monkeypatch.setattr(
        "phlo.orchestrators.wap.serial.record_failed_request",
        lambda lid, err: recorded.append(lid),
    )

    # Non-request logical ID when missing: must NOT call record_failed_request.
    monkeypatch.setattr(
        "phlo.orchestrators.wap.serial.project_launch_queue", lambda: FakeQueue(None)
    )
    with pytest.raises(AirflowFailException):
        wap_schedules.start_request(
            assets=(), dag_ids={}, dag_run=SimpleNamespace(conf={"logical_run_id": "cron-1"})
        )
    assert recorded == []

    # Request-prefixed logical ID when present as a non-request (found is not None): must NOT record failed request.
    monkeypatch.setattr(
        "phlo.orchestrators.wap.serial.project_launch_queue",
        lambda: FakeQueue(SimpleNamespace(launch={"kind": "other"})),
    )
    with pytest.raises(AirflowFailException):
        wap_schedules.start_request(
            assets=(), dag_ids={}, dag_run=SimpleNamespace(conf={"logical_run_id": "request-2"})
        )
    assert recorded == []

    # Request-prefixed logical ID when missing (found is None): MUST record failed request.
    monkeypatch.setattr(
        "phlo.orchestrators.wap.serial.project_launch_queue", lambda: FakeQueue(None)
    )
    with pytest.raises(AirflowFailException):
        wap_schedules.start_request(
            assets=(), dag_ids={}, dag_run=SimpleNamespace(conf={"logical_run_id": "request-3"})
        )
    assert recorded == ["request-3"]


def test_airflow_check_records_skips_non_dict_summaries(monkeypatch) -> None:
    now = datetime(2026, 12, 17, 12, tzinfo=UTC)

    class FakeApi:
        def task_summaries(self, dag_id: str, run_id: str):
            return [
                ("t1", '"not-a-dict"'),
                ("t2", {"checks": [{"name": "ok", "passed": True, "severity": "error"}]}),
            ]

    monkeypatch.setattr(
        wap,
        "_reports",
        lambda: [{"dagster_run_id": "airflow-batch-1", "airflow_batch_runs": [["d1", "r1"]]}],
    )
    store = wap.AirflowWapRunStore(api=FakeApi(), now=now)
    records = store.check_records("airflow-batch-1")
    assert records is not None
    assert len(records) == 1
    assert records[0]["passed"] is True
