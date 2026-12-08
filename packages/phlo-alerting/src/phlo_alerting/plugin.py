"""Service plugin for the opt-in alerts Docker proxy.

Loaded through the phlo plugin entry-point mechanism. The service joins the
stack only when phlo.yaml has an ``alerts:`` key (``enabled_by: alerts``).
"""

from __future__ import annotations

from phlo.plugins import service_plugin_class

AlertsDockerServicePlugin = service_plugin_class(
    "AlertsDockerServicePlugin",
    name="alerts-docker",
    version="0.1.0",
    description="Read-only container health for opt-in alerts",
    author="Phlo Team",
    tags=["observability", "alerting"],
    service_definition_file="alerts-docker.yaml",
    plugin_api=">=1.0,<2",
)
