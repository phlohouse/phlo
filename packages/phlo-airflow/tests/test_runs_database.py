"""What ``phlo_airflow.runs`` reads back from Airflow's own tables."""

from __future__ import annotations

from datetime import UTC, datetime

from phlo_airflow import runs


def test_a_run_reports_what_its_own_task_returned(airflow_db, add_task):
    at = datetime(2026, 1, 1, tzinfo=UTC)
    for dag_id, asset in (("phlo_raw_orders", "raw_orders"), ("phlo_orders", "orders")):
        add_task(
            airflow_db,
            dag_id,
            "manual__1",
            {"return_value": {"asset": asset}},
            at=at,
            state="success",
        )
    run = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition=None)
    run.run_id = "manual__1"
    runs._observe(run)
    assert run.summary == {"asset": "orders"}
