"""Snowflake as a phlo query engine.

The engine talks to Snowflake through its SQL API with a programmatic access
token or key-pair authentication, answers queries and previews for shared
code (the Observatory, quality checks), and describes its session so tools
that run their own SQL, such as phlo-transform, build models in Snowflake.
"""

from importlib.metadata import version

from phlo_snowflake.engine import SnowflakeQueryEngine

__all__ = ["SnowflakeQueryEngine"]
__version__ = version("phlo-snowflake")
