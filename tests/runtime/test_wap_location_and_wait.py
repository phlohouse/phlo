"""WAP launch location defaults and the report-following wait shared by orchestrators."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo.orchestrators.wap import context
from phlo.orchestrators.wap.wait import RunEnded, wait_for_wap_outcome


def _wap(location):
    return SimpleNamespace(repository_location_name=location, strategy="branch")


def test_configured_location_wins(monkeypatch):
    monkeypatch.setattr(context, "load_wap_config", lambda: _wap("warehouse-code"))
    assert context.wap_location() == "warehouse-code"


def test_unset_location_is_the_active_orchestrators(monkeypatch):
    monkeypatch.setattr(context, "load_wap_config", lambda: _wap(None))
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(code_location=lambda: "airflow"),
    )
    targets = {"sandbox": SimpleNamespace(dagster_location="airflow", nessie_ref="main")}
    monkeypatch.setattr(context, "get_environment_targets", lambda: targets)
    monkeypatch.setattr(context, "get_default_environment", lambda: "sandbox")
    assert context.select_wap_target() == ("sandbox", targets["sandbox"])


def test_the_dagster_default_gives_way_to_the_active_orchestrator(monkeypatch):
    from phlo.config_schema import WapConfig

    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(code_location=lambda: "airflow"),
    )
    assert context.wap_location(WapConfig(enabled=True)) == "airflow"
    explicit = WapConfig(
        enabled=True, repository_location_name="phlo_dagster.framework.definitions"
    )
    assert context.wap_location(explicit) == "phlo_dagster.framework.definitions"


def test_no_known_location_refuses_the_launch(monkeypatch):
    from phlo.exceptions import PhloConfigError

    def missing():
        raise PhloConfigError(message="no orchestrator")

    monkeypatch.setattr(context, "load_wap_config", lambda: _wap(None))
    monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", missing)
    monkeypatch.setattr(
        context,
        "get_environment_targets",
        lambda: {"sandbox": SimpleNamespace(dagster_location="airflow", nessie_ref="main")},
    )
    monkeypatch.setattr(context, "get_default_environment", lambda: "sandbox")
    with pytest.raises(ValueError, match="cross-location"):
        context.select_wap_target()


@pytest.mark.parametrize(
    ("report", "ended", "published", "reason"),
    [
        ({"status": "promoted", "target_hash_after": "abc"}, None, True, "published"),
        (
            {"status": "promotion_blocked", "failure_reason": "approval_required"},
            None,
            False,
            "approval_required",
        ),
        (
            {"status": "launched"},
            RunEnded("airflow_run_failed", "failed"),
            False,
            "airflow_run_failed",
        ),
        ({"status": "launched"}, None, False, "wait_timeout"),
    ],
)
def test_wait_settles_on_the_report_or_the_orchestrator(
    monkeypatch, tmp_path, report, ended, published, reason
):
    from phlo.wap_evidence import WapEvidence

    monkeypatch.setattr(WapEvidence, "read_report", lambda self, logical: report)
    outcome = wait_for_wap_outcome(
        logical_run_id="airflow-1",
        run_id="airflow-batch-1",
        timeout_seconds=0,
        run_ended=lambda: ended,
        project_root=tmp_path,
        sleep=lambda seconds: None,
    )
    assert (outcome.published, outcome.reason_code) == (published, reason)
