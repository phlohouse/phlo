"""Platform DAGs, alert delivery and the asset state kept in Airflow Variables."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from phlo.capabilities.orchestrator_reads import OrchestratorUnavailable
from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.orchestrators.platform_jobs import freshness_events

from phlo_airflow import alerting, naming, platform

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)


@pytest.fixture
def variables(monkeypatch):
    """airflow.sdk.Variable backed by a dict, as tasks see it."""
    import airflow.sdk

    store: dict = {}

    class Variable:
        @staticmethod
        def get(key, default=None, deserialize_json=False):
            return store.get(key, default)

        @staticmethod
        def set(key, value, serialize_json=False):
            store[key] = value

    monkeypatch.setattr(airflow.sdk, "Variable", Variable)
    return store


def _fresh(key: str, hours: tuple[int, int] | None) -> AssetSpec:
    return AssetSpec(
        key=key, group="g", description=None, run=RunSpec(fn=lambda *_: [], freshness_hours=hours)
    )


def test_freshness_alerts_only_for_assets_past_their_window():
    assets = [_fresh("old", (1, 2)), _fresh("new", (1, 2)), _fresh("never", (1, 2))]
    assets.append(_fresh("unwatched", None))
    last = {"old": NOW - timedelta(hours=3), "new": NOW - timedelta(hours=1)}
    events = freshness_events(assets, NOW, last.get)
    assert {event.subject for event in events} == {"old", "never"}
    assert all(event.kind == "check_failed" for event in events)
    assert "never" in next(e for e in events if e.subject == "never").message


def test_send_alerts_sends_each_stale_spell_once(monkeypatch, variables):
    import phlo.alerts

    sent: list = []
    monkeypatch.setattr(phlo.alerts, "collect_source_events", lambda state: ([], {"seen": 1}))
    monkeypatch.setattr(phlo.alerts, "deliver", sent.append)
    monkeypatch.setattr(alerting, "last_materialized", lambda key: None)
    assets = [_fresh("orders", (1, 2))]
    assert platform.send_alerts(assets) == 1
    assert platform.send_alerts(assets) == 0
    assert [len(events) for events in sent] == [1, 0]
    assert variables[platform._SOURCE_STATE_VARIABLE] == {"seen": 1}
    assert variables[platform._STALE_SENT_VARIABLE] == ["freshness:orders:never"]


@pytest.mark.parametrize(
    ("paused", "titles"),
    [
        (set(), ["Late: orders", "Late: sales"]),
        ({naming.asset_dag_id("orders")}, ["Late: sales"]),
        ({naming.cron_dag_id("0 * * * *")}, []),
        ({naming.wap_cron_dag_id("0 * * * *")}, []),
        (OrchestratorUnavailable("Airflow is unavailable."), ["Late: orders", "Late: sales"]),
    ],
)
def test_a_table_whose_schedule_is_paused_is_not_late(monkeypatch, variables, paused, titles):
    import phlo.alerts

    from phlo_airflow.read_model import AirflowReadModel

    async def paused_dags(self):
        if isinstance(paused, Exception):
            raise paused
        return paused

    sent: list = []
    monkeypatch.setattr(AirflowReadModel, "paused_dags", paused_dags)
    monkeypatch.setattr(phlo.alerts, "collect_source_events", lambda state: ([], {}))
    monkeypatch.setattr(phlo.alerts, "deliver", sent.extend)
    now = datetime.now(UTC)
    monkeypatch.setattr(alerting, "last_materialized", lambda key: now - timedelta(hours=9))
    monkeypatch.setattr(platform, "_awake_since", lambda now: now - timedelta(days=1))
    platform.send_alerts(
        [
            AssetSpec(
                key=key,
                group="g",
                description=None,
                run=RunSpec(fn=lambda *_: [], cron="0 * * * *"),
            )
            for key in ("orders", "sales")
        ]
    )
    assert [event.title for event in sent] == titles


def test_retention_fails_the_task_when_a_table_failed(monkeypatch):
    import phlo.retention.collect
    import phlo.retention.enforce

    report = SimpleNamespace(rows=3, outcomes=[1], failed=False, to_dict=lambda: {"rows": 3})
    monkeypatch.setattr(phlo.retention.collect, "collect_policies", lambda: ["policy"])
    monkeypatch.setattr(phlo.retention.enforce, "run_retention", lambda policies: report)
    assert platform.enforce_retention() == {"rows": 3}
    report.failed = True
    with pytest.raises(RuntimeError, match="could not process"):
        platform.enforce_retention()


def test_platform_dags_follow_the_project_settings(monkeypatch):
    import phlo.alerts
    import phlo.retention

    monkeypatch.setattr(phlo.alerts, "alerts_enabled", lambda: False)
    monkeypatch.setattr(phlo.retention, "collect_policies", list)
    assert platform.platform_dags([]) == []
    monkeypatch.setattr(phlo.alerts, "alerts_enabled", lambda: True)
    monkeypatch.setattr(phlo.retention, "collect_policies", lambda: ["policy"])
    dags = platform.platform_dags([])
    assert [dag.dag_id for dag in dags] == [platform.ALERTS_DAG, platform.RETENTION_DAG]
    assert [task.task_id for task in dags[0].tasks] == ["send_alerts"]
    assert [task.task_id for task in dags[1].tasks] == ["enforce_retention"]


def test_failed_run_and_check_alerts():
    context = {
        "dag": SimpleNamespace(dag_id="phlo_orders"),
        "ti": SimpleNamespace(task_id="materialize"),
        "run_id": "manual__1",
        "exception": "boom",
    }
    run = alerting.run_failed_event(context)
    assert (run.kind, run.subject, run.run_id) == (
        "run_failed",
        "phlo_orders",
        "phlo_orders~manual__1",
    )
    # Airflow itself is searched by its own name for the run.
    assert run.message.startswith("boom\nRun id: manual__1.")
    check = alerting.run_failed_event(
        {
            **context,
            "ti": SimpleNamespace(task_id="check__orders__rows"),
            "task": SimpleNamespace(task_display_name="orders: rows"),
        }
    )
    assert check.kind == "check_failed"
    assert check.title == "Quality check failed: orders: rows"


def test_alerts_are_sent_only_when_enabled_and_never_raise(monkeypatch):
    import phlo.alerts

    sent: list = []
    monkeypatch.setattr(phlo.alerts, "alerts_enabled", lambda: False)
    monkeypatch.setattr(phlo.alerts, "deliver", lambda events: sent.extend(events))
    alerting.check_failed("orders", "rows", "r1", "too few rows")
    assert sent == []
    monkeypatch.setattr(phlo.alerts, "alerts_enabled", lambda: True)
    alerting.task_failed({"dag": SimpleNamespace(dag_id="phlo_orders"), "run_id": "r1"})
    alerting.check_failed("orders", "rows", "r1", "too few rows")
    assert [event.kind for event in sent] == ["run_failed", "check_failed"]
    assert sent[1].severity == "warning"

    def broken(events):
        raise ConnectionError("down")

    monkeypatch.setattr(phlo.alerts, "deliver", broken)
    alerting.check_failed("orders", "rows", "r1", "too few rows")


def test_materialized_state_round_trips(variables):
    assert alerting.last_materialized("shop/orders") is None
    alerting.record_materialized("shop/orders", NOW)
    assert alerting.last_materialized("shop/orders") == NOW
    variables[alerting._variable_key(alerting._MATERIALIZED_PREFIX, "shop/orders")] = "bad"
    assert alerting.last_materialized("shop/orders") is None


def test_watch_reports_each_change_once(variables):
    assert alerting.watch_changed("orders", lambda: None) is False
    assert alerting.watch_changed("orders", lambda: "v1") is True
    assert alerting.watch_changed("orders", lambda: "v1") is False
    assert alerting.watch_changed("orders", lambda: "v2") is True


def test_a_log_field_that_airflow_uses_itself_does_not_end_the_task(monkeypatch):
    """A refused alert did: Airflow raised, and the next minute sent the alert twice."""
    import structlog
    from airflow.sdk.execution_time.supervisor import _log_to_target

    from phlo_airflow.loader import keep_log_fields_apart

    written: list = []

    def written_as_line(_logger, _method, event):
        written.append(dict(event))
        raise structlog.DropEvent

    old = structlog.get_config()
    try:
        structlog.configure(processors=[written_as_line])
        keep_log_fields_apart()
        keep_log_fields_apart()
        structlog.get_logger().error("alert_delivery_failed", target="slack", msg="no", kind="x")
    finally:
        structlog.configure(**old)
    [event] = written
    seen: list = []
    receiver = SimpleNamespace(log=lambda level, msg, **fields: seen.append((msg, fields)))
    _log_to_target(receiver, 40, event.pop("event"), **event)
    assert seen == [("alert_delivery_failed", {"target_": "slack", "msg_": "no", "kind": "x"})]


def test_a_source_that_does_not_answer_is_told_once_until_it_does(monkeypatch, variables):
    from airflow.sdk.exceptions import AirflowTaskTimeout

    sent: list = []
    monkeypatch.setattr(alerting, "send", sent.extend)
    alerting.watch_unanswered("orders", {"exception": ValueError("the source said no")})
    assert sent == []
    for _look in range(3):
        alerting.watch_unanswered("orders", {"exception": AirflowTaskTimeout("300s")})
    assert [event.title for event in sent] == ["Source did not answer: orders"]

    assert alerting.watch_changed("orders", lambda: None) is False
    alerting.watch_unanswered("orders", {"exception": AirflowTaskTimeout("300s")})
    assert len(sent) == 2
