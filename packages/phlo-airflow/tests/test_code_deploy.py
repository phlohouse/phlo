"""Tests for holding Airflow's runs while a deploy changes the code, on its real tables."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from airflow.models.dag import DagModel, DagTag
from airflow.models.dagrun import DagRun
from sqlalchemy import insert, select

from phlo_airflow import code_deploy, naming


@pytest.fixture
def dags(airflow_db):
    """The orders and customers assets, a watch, and a DAG that is not phlo's."""
    from airflow.models.dagbundle import DagBundleModel

    airflow_db.add(DagBundleModel(name="phlo"))
    airflow_db.flush()
    for dag_id, tags, limit in (
        ("phlo_orders", [naming.TAG, naming.ASSET_TAG], 1),
        ("phlo_customers", [naming.TAG, naming.ASSET_TAG], 4),
        ("phlo_watch_orders", [naming.TAG], 1),
        ("theirs", [], 16),
    ):
        airflow_db.add(
            DagModel(
                dag_id=dag_id,
                bundle_name="phlo",
                max_active_runs=limit,
                tags=[DagTag(name=tag, dag_id=dag_id) for tag in tags],
            )
        )
    airflow_db.commit()
    return airflow_db


def _run(session, dag_id: str) -> None:
    run = {"dag_id": dag_id, "run_id": f"{dag_id}-1", "state": "running", "run_type": "manual"}
    session.execute(insert(DagRun).values(**run, run_after=datetime.now(UTC)))
    session.commit()


def _end_runs(session) -> None:
    session.query(DagRun).update({"state": "success"})
    session.commit()


def _limits(session) -> dict[str, int]:
    session.expire_all()
    rows = session.execute(select(DagModel.dag_id, DagModel.max_active_runs)).all()
    session.commit()
    return {row.dag_id: row.max_active_runs for row in rows}


BEFORE = {"phlo_orders": 1, "phlo_customers": 4, "phlo_watch_orders": 1, "theirs": 16}
HELD = {"phlo_orders": 0, "phlo_customers": 0, "phlo_watch_orders": 0, "theirs": 16}


def test_no_dag_starts_a_run_until_the_limits_are_given_back(dags):
    _run(dags, "phlo_orders")
    assert code_deploy._hold() == {"running": ["orders"]}
    assert _limits(dags) == HELD
    _end_runs(dags)
    # Asked again, it does not take the 0 it wrote for the DAG's own limit.
    assert code_deploy._hold() == {"running": []}

    code_deploy._release()
    assert _limits(dags) == BEFORE
    assert code_deploy._release() == {"released": []}


def test_a_batch_still_starts_the_assets_it_waits_for(dags):
    _run(dags, "phlo_watch_orders")
    assert code_deploy._hold() == {"running": ["watch_orders"]}
    assert _limits(dags) == {**BEFORE, "phlo_watch_orders": 0}
    _end_runs(dags)
    assert code_deploy._hold() == {"running": []}
    assert _limits(dags) == HELD


def test_a_limit_the_new_code_wrote_is_kept(dags):
    code_deploy._hold()
    dags.query(DagModel).filter(DagModel.dag_id == "phlo_customers").update({"max_active_runs": 2})
    dags.commit()
    code_deploy._release()
    assert _limits(dags) == {**BEFORE, "phlo_customers": 2}
