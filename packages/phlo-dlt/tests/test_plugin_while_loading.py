"""Listing dlt's assets while another thread still loads the decorator."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

import phlo_dlt
from phlo_dlt.plugin import DltAssetProvider

SLOW = """
import builtins
builtins.phlo_test_loading.set()
builtins.phlo_test_go_on.wait(10)
def get_ingestion_assets():
    return ["orders"]
"""


def test_assets_wait_for_a_decorator_that_is_still_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "decorator.py").write_text(SLOW, encoding="utf-8")
    loading, go_on = threading.Event(), threading.Event()
    monkeypatch.setattr("builtins.phlo_test_loading", loading, raising=False)
    monkeypatch.setattr("builtins.phlo_test_go_on", go_on, raising=False)
    monkeypatch.setattr(phlo_dlt, "__path__", [str(tmp_path)])
    monkeypatch.delitem(sys.modules, "phlo_dlt.decorator", raising=False)
    monkeypatch.setattr(phlo_dlt, "decorator", None, raising=False)

    first = threading.Thread(target=__import__, args=("phlo_dlt.decorator",))
    first.start()
    assert loading.wait(10)
    release = threading.Timer(0.2, go_on.set)
    release.start()
    try:
        assert DltAssetProvider().get_assets() == ["orders"]
    finally:
        go_on.set()
        first.join(10)
        sys.modules.pop("phlo_dlt.decorator")
