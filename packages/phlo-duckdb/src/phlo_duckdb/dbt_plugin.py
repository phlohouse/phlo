"""A dbt-duckdb plugin for the settings that DuckDB takes only before the first attach.

dbt runs in a process of its own and loads this from the profile that
:meth:`phlo_duckdb.engine.DuckDBEngine.dbt_profile_output` gives it.
"""

from __future__ import annotations

from typing import Any

from dbt.adapters.duckdb.plugins import BasePlugin
from phlo.helpers.sql import quote_identifier


class Plugin(BasePlugin):
    """Apply the profile's ``before_attach`` settings to dbt's DuckDB."""

    def initialize(self, plugin_config: dict[str, Any]) -> None:
        """Keep the settings; the values were ``env_var()`` references in the profile."""
        self._settings = dict(plugin_config["before_attach"])

    def configure_connection(self, conn: Any) -> None:
        """Set them: dbt has loaded the extensions by now, and attached nothing."""
        for name, value in self._settings.items():
            literal = "'" + str(value).replace("'", "''") + "'"
            conn.execute(f"SET {quote_identifier(name)} = {literal}")
