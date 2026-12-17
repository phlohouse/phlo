"""Phlo Airbyte integration package.

Runs syncs of connections in an Airbyte the project runs itself (``abctl``,
Helm) or in Airbyte Cloud, through Airbyte's public API, inside phlo's
Dagster-owned lifecycle with job-state evidence.
"""

from importlib.metadata import version

from phlo_airbyte.assets import phlo_airbyte_connection

__all__ = ["phlo_airbyte_connection"]
__version__ = version("phlo-airbyte")
