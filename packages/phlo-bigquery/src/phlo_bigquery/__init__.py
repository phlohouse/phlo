"""BigQuery as a warehouse phlo pipelines read from and write to.

Registers the ``bigquery`` connection type, so a ``connections:`` entry in
``phlo.yaml`` with ``type: bigquery`` works as a Sling source or target, a dlt
source (through SQLAlchemy) and an export destination.
"""

from importlib.metadata import version

from phlo_bigquery.connection import BigQueryConnectionType

__all__ = ["BigQueryConnectionType"]
__version__ = version("phlo-bigquery")
