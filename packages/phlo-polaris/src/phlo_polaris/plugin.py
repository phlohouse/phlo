"""Polaris service and resource plugin registrations."""

from __future__ import annotations

from phlo.plugins import service_plugin_class

PolarisServicePlugin = service_plugin_class(
    "PolarisServicePlugin",
    name="polaris",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Apache Polaris Iceberg REST catalogue with OAuth/RBAC and credential vending",
    author="phlo Team",
    tags=["catalog", "iceberg", "polaris"],
)
