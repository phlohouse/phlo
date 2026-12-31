"""Tests for the Prometheus service plugin.

Locks the shipped service definition: pinned upstream image digest, named
volume storage instead of a bind mount, and no local Dockerfile build.
"""

from phlo_prometheus.plugin import PrometheusServicePlugin


def test_prometheus_service_definition():
    """Validate Prometheus service definition defaults."""
    plugin = PrometheusServicePlugin()
    defn = plugin.service_definition

    assert defn["name"] == "prometheus"
    assert defn["profile"] == "observability"
    assert "prometheus-data:/prometheus" in defn["compose"]["volumes"]
    assert "./volumes/prometheus:/prometheus" not in defn["compose"]["volumes"]
    assert defn["image"] == (
        "${PROMETHEUS_IMAGE:-prom/prometheus:v3.17.0@"
        "sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c}"
    )
    assert "build" not in defn
    assert all(file_spec["source"] != "Dockerfile" for file_spec in defn["files"])


def test_prometheus_plugin_metadata():
    """Validate Prometheus plugin metadata."""
    plugin = PrometheusServicePlugin()
    meta = plugin.metadata

    assert meta.name == "prometheus"
    assert "observability" in meta.tags
