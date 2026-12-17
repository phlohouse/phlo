"""Airflow services phlo runs in its stack: API server, scheduler, DAG processor.

Each is defined by a YAML file shipped with this package and registered
through the ``phlo.plugins.services`` entry point.
"""

from __future__ import annotations

from phlo.plugins import service_plugin_class

AirflowServicePlugin = service_plugin_class(
    "AirflowServicePlugin",
    name="airflow",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Apache Airflow API server and UI",
    author="Phlo Team",
    tags=["orchestration", "core"],
)

AirflowSchedulerServicePlugin = service_plugin_class(
    "AirflowSchedulerServicePlugin",
    name="airflow-scheduler",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Airflow scheduler running the project's DAGs",
    author="Phlo Team",
    tags=["orchestration", "core"],
    service_definition_file="airflow-scheduler.yaml",
)

AirflowDagProcessorServicePlugin = service_plugin_class(
    "AirflowDagProcessorServicePlugin",
    name="airflow-dag-processor",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Airflow DAG processor parsing the project's workflows",
    author="Phlo Team",
    tags=["orchestration", "core"],
    service_definition_file="airflow-dag-processor.yaml",
)
