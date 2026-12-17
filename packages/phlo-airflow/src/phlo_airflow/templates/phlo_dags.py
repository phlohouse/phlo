"""The DAG file Airflow parses: every DAG of the mounted phlo project."""

from phlo_airflow import phlo_dags

globals().update(phlo_dags())
