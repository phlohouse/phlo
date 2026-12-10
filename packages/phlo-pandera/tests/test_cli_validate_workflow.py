"""Tests for the ``phlo validate-workflow`` command.

The command delegates to phlo's shared workflow validation, so it works for
any installed ingestion provider; the providers' own checks are tested in
their packages.
"""

from __future__ import annotations

import sys
import types

from collections.abc import Callable
from pathlib import Path
from typing import Any

from click.testing import CliRunner
import pytest

from phlo import workflow_validation
from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.plugins.base import IngestionProviderPlugin, PluginMetadata

from phlo_pandera.cli_validate import validate_workflow

_REGISTERED: list[AssetSpec] = []


def register(key: str, cron: str | None = None) -> Callable[[Callable[..., Any]], Any]:
    """Stand-in ingestion decorator."""

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        _REGISTERED.append(
            AssetSpec(key=key, group="g", description=None, run=RunSpec(fn=func, cron=cron))
        )
        return func

    return decorate


@pytest.fixture(autouse=True)
def _fake_ingest_module(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose the stand-in decorator to workflow files as ``fake_ingest``."""
    module = types.ModuleType("fake_ingest")
    module.__dict__.update(register=register)
    monkeypatch.setitem(sys.modules, "fake_ingest", module)


class StandInProvider(IngestionProviderPlugin):
    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(name="standin", version="0")

    def get_decorator(self) -> Callable[..., Any]:
        return register

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        return lambda: list(_REGISTERED)


def _use_stand_in(monkeypatch) -> None:
    monkeypatch.setattr(
        workflow_validation, "_ingestion_providers", lambda: {"standin": StandInProvider()}
    )


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("from fake_ingest import register\n\n" + body + "\n", encoding="utf-8")
    return path


def test_validate_workflow_missing_file_prints_rerun_hint() -> None:
    result = CliRunner().invoke(validate_workflow, ["workflows/ingestion/missing.py"])

    assert result.exit_code != 0
    assert "phlo validate-workflow workflows/ingestion/missing.py" in result.output


def test_validate_workflow_accepts_any_providers_workflow(monkeypatch, tmp_path) -> None:
    _use_stand_in(monkeypatch)
    path = _write(
        tmp_path / "workflows" / "ingestion" / "shop" / "orders.py",
        '@register("orders", cron="0 2 * * *")\ndef orders():\n    pass',
    )

    result = CliRunner().invoke(validate_workflow, [str(path)])

    assert result.exit_code == 0, result.output
    assert "Providers: standin" in result.output


def test_validate_workflow_reports_errors(monkeypatch, tmp_path) -> None:
    _use_stand_in(monkeypatch)
    path = _write(
        tmp_path / "workflows" / "ingestion" / "shop" / "orders.py",
        '@register("orders", cron="0 99 * * *")\ndef orders():\n    pass',
    )

    result = CliRunner().invoke(validate_workflow, [str(path)])

    assert result.exit_code == 1
    assert "hour field" in result.output


def test_validate_workflow_directory(monkeypatch, tmp_path) -> None:
    _use_stand_in(monkeypatch)
    folder = tmp_path / "workflows" / "ingestion" / "shop"
    _write(folder / "orders.py", '@register("orders")\ndef orders():\n    pass')
    _write(folder / "notes.py", "VALUE = 1")
    (folder / "__init__.py").write_text("", encoding="utf-8")

    result = CliRunner().invoke(validate_workflow, [str(folder)])

    assert result.exit_code == 1
    assert "orders.py" in result.output
    assert "defines no ingestion workflow" in result.output
