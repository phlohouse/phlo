"""Apache Airflow orchestrator for Phlo.

Runs a phlo project's assets, checks and schedules as Airflow DAGs, in the
Airflow phlo starts in its stack or in one a team already runs. A DAG file
needs only ``globals().update(phlo_dags())``.
"""

from __future__ import annotations

from typing import Any


def phlo_dags(project_dir: Any = None) -> dict[str, Any]:
    """Every DAG of the phlo project (see :mod:`phlo_airflow.loader`)."""
    from phlo_airflow.loader import phlo_dags as load

    return load(project_dir)


__all__ = ["phlo_dags"]
