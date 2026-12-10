"""phlo-catalog service plugin registration."""

from __future__ import annotations

from phlo.plugins import service_plugin_class

PhloCatalogServicePlugin = service_plugin_class(
    "PhloCatalogServicePlugin",
    name="catalog",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Lightweight data catalogue for Phlo lakehouses",
    author="Phlo Team",
    tags=["catalog", "metadata", "lineage", "glossary"],
)
