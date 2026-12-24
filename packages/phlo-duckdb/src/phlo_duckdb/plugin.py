"""Register DuckDB as Phlo's ``query_engine`` and its read-only notebook path.

Loaded through the ``phlo.plugins.resources`` entry point. Select it in phlo.yaml::

    capabilities:
      defaults:
        query_engine: duckdb
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, ResourceSpec
from phlo.capabilities.specs import (
    AccessPolicyEnforcerSpec,
    QueryEngineSpec,
    ReadOnlyQuerySpec,
    SqlWriteSpec,
)
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin
from phlo.security.access_policy import AccessPolicySurface

from phlo_duckdb.engine import DuckDBEngine

# Runs in-process, so there is no host or port to publish; no refs either.
DUCKDB_QUERY_ENGINE_SUPPORT = CapabilitySupport(supports_time_travel=True)


class DuckDBResourceProvider(ResourceProviderPlugin):
    """Expose the in-process DuckDB engine through Phlo's capability families."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="duckdb",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DuckDB query engine running in-process on the table store",
            support=DUCKDB_QUERY_ENGINE_SUPPORT,
        )

    def get_resources(self) -> list[ResourceSpec]:
        return [ResourceSpec(name="duckdb", resource=DuckDBEngine())]

    def get_query_engines(self) -> list[QueryEngineSpec]:
        return [
            QueryEngineSpec(
                name="duckdb",
                provider=DuckDBEngine(),
                metadata={"service_type": "DuckDB", "in_process": True},
                support=DUCKDB_QUERY_ENGINE_SUPPORT,
            )
        ]

    def get_read_only_queries(self) -> list[ReadOnlyQuerySpec]:
        from phlo_duckdb.read_only import DuckDBReadOnlyQuery

        return [ReadOnlyQuerySpec(name="duckdb", provider=DuckDBReadOnlyQuery())]

    def get_sql_writers(self) -> list[SqlWriteSpec]:
        from phlo_duckdb.writes import DuckDBSqlWrite

        return [SqlWriteSpec(name="duckdb", provider=DuckDBSqlWrite())]

    def get_access_policy_enforcers(self) -> list[AccessPolicyEnforcerSpec]:
        """Declare that DuckDB applies access policies where it serves people."""
        from phlo_duckdb.access_policies import DuckDBAccessPolicyEnforcer

        return [
            AccessPolicyEnforcerSpec(
                name="duckdb",
                provider=DuckDBAccessPolicyEnforcer(),
                metadata={"applies_to": "everyone on the read-only path and previews"},
                surfaces=(
                    AccessPolicySurface(
                        name="duckdb",
                        description=(
                            "Observatory's Query page, asset data previews and notebook SQL "
                            "cells; DuckDB has no users, so every reader is restricted"
                        ),
                        applies_to="everyone",
                        in_observatory=True,
                    ),
                    AccessPolicySurface(
                        name="duckdb-pipelines",
                        description="Pipelines, quality checks and phlo duckdb query read raw tables",
                        applies_to="nobody",
                    ),
                ),
            )
        ]
