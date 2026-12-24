"""Service and resource provider plugins for Trino.

This module implements the plugin interfaces for Trino integration with Phlo.
It provides service orchestration, resource provisioning, and capability
registration for the Trino query engine.

Classes:
    TrinoServicePlugin: Service plugin for Trino container orchestration.
    TrinoResourceProvider: Resource provider for Trino query capabilities.

The plugins register Trino as:
    - A query engine with time-travel and ref support
    - A governance backend for SQL-based access control
    - A service managed via Docker Compose

Example:
    Plugins are automatically discovered via entry points:
    >>> from phlo.plugins import discover_plugins
    >>> plugins = discover_plugins()


    Trino plugin module; its resource and service plugins register via phlo plugin entry points.
    Builds on phlo.capabilities.specs, the phlo.plugins interfaces, and phlo_trino internals.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.capabilities import (
    AccessPolicyEnforcerSpec,
    BackendReadinessSpec,
    CapabilitySupport,
    ResourceSpec,
    SecurityAdvisorSpec,
)
from phlo.capabilities.specs import (
    ConnectEndpointSpec,
    GovernanceBackendSpec,
    MaintenanceExecutorSpec,
    QueryEngineSpec,
    SqlWriteSpec,
)
from phlo.config.query_auth import query_auth_enabled
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class
from phlo.security.access_policy import AccessPolicySurface

from phlo_trino import access_control, guardrails, object_store_catalogs
from phlo_trino.governance import TrinoGovernanceBackend
from phlo_trino.query_audit import (
    generate_sink_files,
    with_audit_main,
    with_audit_preview,
)
from phlo_trino.resource import TRINO_QUERY_ENGINE_SUPPORT, TrinoResource
from phlo_trino.settings import get_settings as get_trino_settings
from phlo_trino.sign_in import with_query_auth

TRINO_COMPATIBILITY_METADATA = {
    "target": "apache-iceberg-1.11",
    "rest_catalog": {"trino_ref_strategy": "rest-catalog-prefix"},
    "engines": {
        "trino": {
            "catalog_type": "rest",
            "iceberg_table_spec_versions": [1, 2],
        }
    },
    "checks": ["trino-prefix-property", "trino-table-spec-v1-v2"],
}


def _trino_files(project_config: Mapping[str, Any]) -> Mapping[str, str | None]:
    """Guardrail files with the opt-in query audit listener and sign-in layered over them."""
    return with_query_auth(
        project_config,
        with_audit_main(
            project_config,
            {
                **guardrails.generate_service_files(project_config),
                **access_control.generate_service_files(project_config),
                **object_store_catalogs.generate_catalog_files(project_config),
            },
        ),
    )


def _preview_files(project_config: Mapping[str, Any]) -> Mapping[str, str | None]:
    """Preview guardrail files with the opt-in query audit listener layered over them."""
    return with_audit_preview(
        project_config,
        {
            **guardrails.generate_preview_files(project_config),
            **access_control.generate_preview_files(project_config),
        },
    )


TrinoServicePlugin = service_plugin_class(
    "TrinoServicePlugin",
    name="trino",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Distributed SQL query engine",
    author="Phlo Team",
    tags=["core", "query"],
    file_generator=_trino_files,
)


TrinoPreviewServicePlugin = service_plugin_class(
    "TrinoPreviewServicePlugin",
    name="trino-preview",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Read-only Trino for Observatory queries",
    author="Phlo Team",
    tags=["core", "query"],
    service_definition_file="preview-service.yaml",
    file_generator=_preview_files,
)


TrinoAuditServicePlugin = service_plugin_class(
    "TrinoAuditServicePlugin",
    name="trino-audit",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Opt-in query audit log sink for Trino",
    author="Phlo Team",
    tags=["core", "query", "audit"],
    service_definition_file="audit-service.yaml",
    file_generator=generate_sink_files,
)


class TrinoResourceProvider(ResourceProviderPlugin):
    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer Trino's SQL endpoint to tools outside the stack (phlo connect)."""
        from phlo_trino.connect import TrinoConnectEndpoint

        return [ConnectEndpointSpec(name="trino", provider=TrinoConnectEndpoint())]

    def get_security_advisor_checks(self) -> list[SecurityAdvisorSpec]:
        """Expose the trino security advisor checks (read-only)."""
        from phlo_trino.security_advisor import TrinoSecurityAdvisor

        return [SecurityAdvisorSpec(name="trino", provider=TrinoSecurityAdvisor())]

    def get_access_policy_enforcers(self) -> list[AccessPolicyEnforcerSpec]:
        """Declare that Trino enforces access policies through file-based access control."""
        return [
            AccessPolicyEnforcerSpec(
                name="trino",
                provider=access_control.TrinoAccessPolicyEnforcer(),
                metadata={"services": ["trino", "trino-preview"]},
                surfaces=(
                    AccessPolicySurface(
                        name="trino",
                        description=(
                            "SQL clients, dashboards and pipelines connecting to Trino as "
                            "their own user"
                        ),
                        applies_to="listed_users",
                        roles_hold=query_auth_enabled(),
                    ),
                    AccessPolicySurface(
                        name="trino-preview",
                        description=(
                            "Observatory's Query page, asset data previews and notebook SQL "
                            "cells, where phlo says who reads"
                        ),
                        applies_to="readers",
                        in_observatory=True,
                    ),
                ),
            )
        ]

    def get_sql_writers(self) -> list[SqlWriteSpec]:
        """Let people change tables with SQL through the main Trino."""
        from phlo_trino.writes import TrinoSqlWrite

        return [SqlWriteSpec(name="trino", provider=TrinoSqlWrite())]

    def get_backend_readiness(self) -> list[BackendReadinessSpec]:
        """Expose the trino security readiness inspector (read-only)."""
        from phlo_trino.security_readiness import TrinoReadinessProvider

        return [BackendReadinessSpec(name="trino", provider=TrinoReadinessProvider())]

    """Resource provider plugin for Trino."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata used by plugin discovery."""
        return PluginMetadata(
            name="trino",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Trino resource for Phlo",
            support=TRINO_QUERY_ENGINE_SUPPORT,
        )

    def get_resources(self) -> list[ResourceSpec]:
        """Return the Trino resource specification."""
        return [ResourceSpec(name="trino", resource=TrinoResource())]

    def get_query_engines(self) -> list[QueryEngineSpec]:
        """Return the Trino query-engine capability specification."""
        return [
            QueryEngineSpec(
                name="trino",
                provider=TrinoResource(),
                metadata={
                    "host": get_trino_settings().trino_host,
                    "port": get_trino_settings().trino_port,
                    "default_catalog": get_trino_settings().trino_catalog,
                    "default_ref": get_trino_settings().trino_default_ref,
                    "service_type": "Trino",
                    "sqlalchemy_uri_template": "trino://{host}:{port}/{default_catalog}",
                    "compatibility": TRINO_COMPATIBILITY_METADATA,
                },
                support=TRINO_QUERY_ENGINE_SUPPORT,
            )
        ]

    def get_maintenance_executors(self) -> list[MaintenanceExecutorSpec]:
        """Return the ref-aware Trino maintenance executor."""
        return [
            MaintenanceExecutorSpec(
                name="trino",
                provider=TrinoResource(),
                metadata={
                    "service_type": "Trino",
                    "default_catalog": get_trino_settings().trino_catalog,
                    "default_ref": get_trino_settings().trino_default_ref,
                },
                support=TRINO_QUERY_ENGINE_SUPPORT,
            )
        ]

    def get_governance_backends(self) -> list[GovernanceBackendSpec]:
        """Return the Trino governance backend specification for SQL grants."""
        return [
            GovernanceBackendSpec(
                name="trino",
                provider=TrinoGovernanceBackend(),
                support=CapabilitySupport(),
            )
        ]
