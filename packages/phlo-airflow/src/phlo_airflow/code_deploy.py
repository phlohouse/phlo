"""Change the project's code between runs: what ``phlo deploy`` asks of Airflow.

Pausing a DAG would also keep the remaining tasks of its current run from
starting, so that run would never end. Runs are held at their start instead:
a DAG whose limit of active runs is 0 starts none, finishes the one it has,
and queues what becomes due. The DAG processor writes that limit from the
code, so it is stopped during the hold (``services_starting_runs``).

``python -m phlo_airflow.code_deploy`` does this in the scheduler, which has
Airflow's database and the project.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

from phlo.deploy.answers import answer

from phlo_airflow import naming

if TYPE_CHECKING:
    from collections.abc import Sequence

# Airflow's own record of the limits the hold replaced, by DAG.
_LIMITS_VARIABLE = "phlo_deploy_held_dags"


def dags_to_hold(limits: dict[str, bool], running: set[str]) -> set[str]:
    """Which DAGs start nothing more, given each DAG's "runs assets" and those with a run.

    A watch or a write-audit-publish batch starts the runs of the assets it
    builds and waits for them: while one is going, asset DAGs still start.
    """
    batch_going = any(not limits[dag_id] for dag_id in running if dag_id in limits)
    return {dag_id for dag_id, runs_assets in limits.items() if not (batch_going and runs_assets)}


def _hold() -> dict[str, Any]:
    from airflow.models.dag import DagModel
    from airflow.models.dagrun import DagRun
    from airflow.models.variable import Variable
    from airflow.utils.session import create_session
    from airflow.utils.state import DagRunState

    with create_session() as session:
        dags = [
            dag
            for dag in session.query(DagModel).with_for_update().all()
            if naming.TAG in {tag.name for tag in dag.tags}
        ]
        ids = [dag.dag_id for dag in dags]
        running = {
            dag_id
            for (dag_id,) in session.query(DagRun.dag_id)
            .filter(DagRun.state == DagRunState.RUNNING, DagRun.dag_id.in_(ids))
            .distinct()
        }
        runs_assets = {
            dag.dag_id: naming.ASSET_TAG in {tag.name for tag in dag.tags} for dag in dags
        }
        limits = json.loads(Variable.get(_LIMITS_VARIABLE, default_var="{}", session=session))
        held = dags_to_hold(runs_assets, running)
        for dag in dags:
            if dag.dag_id in held and dag.dag_id not in limits:
                limits[dag.dag_id] = dag.max_active_runs
                dag.max_active_runs = 0
        Variable.set(
            _LIMITS_VARIABLE,
            json.dumps(limits),
            description="Written by phlo deploy; removed when the deploy ends.",
            session=session,
        )
    return {"running": sorted(dag_id.removeprefix(naming.DAG_PREFIX) for dag_id in running)}


def _release() -> dict[str, Any]:
    from airflow.models.dag import DagModel
    from airflow.models.variable import Variable
    from airflow.utils.session import create_session

    with create_session() as session:
        limits = json.loads(Variable.get(_LIMITS_VARIABLE, default_var="{}", session=session))
        for dag in session.query(DagModel).filter(DagModel.dag_id.in_(limits)):
            # Else the DAG processor has written the new code's limit already.
            if dag.max_active_runs == 0:
                dag.max_active_runs = limits[dag.dag_id]
                dag.exceeds_max_non_backfill = False
        Variable.delete(_LIMITS_VARIABLE, session=session)
    return {"released": sorted(limits)}


def _load() -> dict[str, Any]:
    from phlo.capabilities.registry import get_capability_registry

    from phlo_airflow.loader import phlo_dags

    phlo_dags()
    return {"assets": len(list(get_capability_registry().list("asset")))}


def main(arguments: Sequence[str]) -> int:
    """Do one thing and print a JSON object on the last line of standard output."""
    return answer({"hold": _hold, "release": _release, "load": _load}[arguments[0]])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
