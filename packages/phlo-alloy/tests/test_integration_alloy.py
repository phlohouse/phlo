"""Integration tests for phlo-alloy plugin registration.

Pins the plugin metadata name and verifies the service definition loads as
a mapping, so registry wiring cannot silently break.
"""

import pytest

pytestmark = pytest.mark.integration


def test_alloy_plugin_initializes():
    """Test that Alloy plugin can be instantiated."""
    from phlo_alloy.plugin import AlloyServicePlugin

    plugin = AlloyServicePlugin()
    assert plugin is not None
    assert plugin.metadata.name == "alloy"


def test_alloy_service_definition():
    """Test that the service definition pins the upstream image."""
    from phlo_alloy.plugin import AlloyServicePlugin

    plugin = AlloyServicePlugin()
    service_def = plugin.service_definition

    assert service_def["name"] == "alloy"
    assert service_def["image"] == (
        "grafana/alloy:v1.23.0@"
        "sha256:b209f37fad4426ba7ce4bc9911a5b4db3d369502543558845c7d3699fd48fb74"
    )
    assert "build" not in service_def
