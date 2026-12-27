"""The operator that phlo's own tasks run in."""

from __future__ import annotations

from airflow.providers.standard.operators.python import PythonOperator

from phlo_airflow.execution import stop_asked


class PhloTask(PythonOperator):
    """A Python task that ends when Airflow stops it.

    Airflow tells a task to stop by calling ``on_kill`` in the middle of its work,
    and kills the process a minute later. The plain operator ignores the call, so a
    cancelled load still wrote its rows.
    """

    def on_kill(self) -> None:
        # A library that the task is in can swallow the interrupt and fail in its own way.
        stop_asked.set()
        raise KeyboardInterrupt("Airflow stopped this task.")
