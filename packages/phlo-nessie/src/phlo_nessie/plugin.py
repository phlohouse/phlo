"""Nessie service plugin registration.

Declares the core Nessie catalogue service plugin through the shared service
plugin factory; the module carries metadata only.

Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
"""

from __future__ import annotations

from phlo.plugins import service_plugin_class

NessieServicePlugin = service_plugin_class(
    "NessieServicePlugin",
    name="nessie",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Git-like catalogue for Iceberg tables with branch/merge support",
    author="phlo Team",
    tags=["core", "catalog", "iceberg"],
)


NessieReaderServicePlugin = service_plugin_class(
    "NessieReaderServicePlugin",
    name="nessie-reader",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Read-only Iceberg REST catalogue for tools outside the stack",
    author="phlo Team",
    tags=["core", "catalog", "iceberg"],
    service_definition_file="reader-service.yaml",
)
