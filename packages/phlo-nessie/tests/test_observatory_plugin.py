"""The Nessie Observatory extension adds the Branches page and ships its assets."""

from __future__ import annotations

from phlo_nessie.observatory_plugin import NessieObservatoryExtension


def test_extension_registers_branches_navigation_and_assets() -> None:
    """Verify metadata, the Branches nav entry and a packaged asset directory."""
    extension = NessieObservatoryExtension()

    assert extension.metadata.name == "nessie"
    manifest = extension.manifest
    assert manifest.name == "nessie"
    assert [(item.title, item.to) for item in manifest.ui.nav] == [("Branches", "/branches")]
    assert extension.asset_root.is_dir()
