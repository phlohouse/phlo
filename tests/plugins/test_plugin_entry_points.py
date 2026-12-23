"""Entry points are scanned once per process, and again after a refresh.

Workspace-plugin discoverability is asserted by
test_plugin_system.py::test_workspace_entry_point_plugins_are_discoverable.
"""

from __future__ import annotations

import pytest

from phlo.plugins.discovery._entry_points import entry_points_for_group

pytestmark = pytest.mark.core_regression


def test_entry_points_stay_as_first_seen_until_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib.metadata import EntryPoint, EntryPoints

    from phlo.plugins.discovery import refresh

    group = "phlo.plugins.sources"
    first = EntryPoint(name="first", value="package:First", group=group)
    second = EntryPoint(name="second", value="package:Second", group=group)

    def install(*installed: EntryPoint) -> None:
        monkeypatch.setattr(
            "phlo.installed_packages.metadata.entry_points", lambda: EntryPoints(installed)
        )

    install(first)
    assert entry_points_for_group(group) == (first,)
    install(first, second)
    assert entry_points_for_group(group) == (first,)
    refresh()
    assert entry_points_for_group(group) == (first, second)
