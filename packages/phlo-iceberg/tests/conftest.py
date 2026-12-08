"""Shared fixtures for phlo-iceberg tests."""

import pytest


@pytest.fixture(autouse=True)
def _no_installed_catalog_references(monkeypatch):
    """Keep live-file checks independent of whichever catalog plugins are installed.

    Tests that exercise a reference-keeping catalog patch their own providers.
    """
    monkeypatch.setattr(
        "phlo_iceberg.live_files._catalog_live_providers", lambda: ([], []), raising=True
    )
