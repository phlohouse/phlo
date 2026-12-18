"""Databricks as a warehouse phlo pipelines read from and write to.

Registers the ``databricks`` connection type, so a ``connections:`` entry in
``phlo.yaml`` with ``type: databricks`` works as a Sling source or target, a dlt
source (through SQLAlchemy) and an export destination.
"""

from importlib.metadata import version

from phlo_databricks.connection import DatabricksConnectionType

__all__ = ["DatabricksConnectionType"]
__version__ = version("phlo-databricks")
