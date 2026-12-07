"""DuckDB query engine for Phlo: queries run in-process on the selected table store."""

from phlo_duckdb.engine import DuckDBEngine
from phlo_duckdb.plugin import DuckDBResourceProvider
from phlo_duckdb.settings import DuckDBSettings, get_settings

__all__ = ["DuckDBEngine", "DuckDBResourceProvider", "DuckDBSettings", "get_settings"]
