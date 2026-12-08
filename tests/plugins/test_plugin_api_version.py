"""The plugin API version and the range check discovery applies to each plugin."""

from __future__ import annotations

import pytest

from phlo.plugins.base import PLUGIN_API_VERSION
from phlo.plugins.base.plugin_api import plugin_api_mismatch

pytestmark = pytest.mark.core_regression


def test_plugin_api_version_is_major_minor() -> None:
    major, minor = PLUGIN_API_VERSION.split(".")
    assert major.isdigit() and minor.isdigit()


@pytest.mark.parametrize("declared", [">=1.0,<2", ">=1.0", "~=1.0", "==1.*"])
def test_ranges_that_include_the_running_version_pass(declared: str) -> None:
    assert plugin_api_mismatch("p", declared, provided="1.0") is None


def test_a_minor_bump_keeps_plugins_built_for_the_same_major() -> None:
    assert plugin_api_mismatch("p", ">=1.0,<2", provided="1.3") is None


def test_a_major_bump_refuses_plugins_built_for_the_previous_major() -> None:
    mismatch = plugin_api_mismatch("p", ">=1.0,<2", provided="2.0")
    assert mismatch is not None and mismatch.reason == "plugin_api_incompatible"
    assert "2.0" in mismatch.message and ">=1.0,<2" in mismatch.message


def test_a_plugin_needing_a_newer_minor_is_refused() -> None:
    mismatch = plugin_api_mismatch("p", ">=1.2,<2", provided="1.0")
    assert mismatch is not None and mismatch.reason == "plugin_api_incompatible"


def test_undeclared_and_unreadable_ranges_fail_closed() -> None:
    undeclared = plugin_api_mismatch("p", "  ", provided="1.0")
    assert undeclared is not None and undeclared.reason == "plugin_api_undeclared"
    assert "plugin_api='>=1.0,<2'" in undeclared.message
    invalid = plugin_api_mismatch("p", "one", provided="1.0")
    assert invalid is not None and invalid.reason == "plugin_api_invalid"
