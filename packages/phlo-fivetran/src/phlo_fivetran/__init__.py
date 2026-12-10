"""Fivetran connections as phlo ingestion assets.

``@phlo.ingest.fivetran`` declares a connection set up in Fivetran as the
asset ``fivetran_<name>``: phlo starts its syncs (or records the ones Fivetran
schedules), waits for them to finish, fails closed on anything it does not
recognise, and records the landed tables as lineage. ``phlo fivetran`` lists
connections and their tables. Credentials are project secrets.
"""

from importlib.metadata import version

from phlo_fivetran.decorator import fivetran

__all__ = ["fivetran"]
__version__ = version("phlo-fivetran")
