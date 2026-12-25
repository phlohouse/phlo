"""The operator that phlo's own tasks run in."""

from __future__ import annotations

from airflow.providers.standard.operators.python import PythonOperator


class PhloTask(PythonOperator):
    """A Python task that ends when Airflow stops it.

    Airflow tells a task to stop by calling ``on_kill`` in the middle of its work,
    and kills the process a minute later. The plain operator ignores the call, so a
    cancelled load still wrote its rows.
    """

    def on_kill(self) -> None:
        raise KeyboardInterrupt("Airflow stopped this task.")
