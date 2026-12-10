"""Shared ingestion workflow validation works with any provider by capability."""

from __future__ import annotations

import sys
import types
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import click
import pytest

from phlo import workflow_validation
from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.cli.commands import workflow as workflow_cli
from phlo.plugins.base import (
    IngestionProviderPlugin,
    IngestionWorkflow,
    PluginMetadata,
    WorkflowFinding,
)

_REGISTERED: list[AssetSpec] = []


def fake_decorator(key: str, cron: str | None = None) -> Callable[[Callable[..., Any]], Any]:
    """Register one asset per decorated function, like a real provider."""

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
    module.__dict__.update(fake_decorator=fake_decorator)
    monkeypatch.setitem(sys.modules, "fake_ingest", module)


class FakeProvider(IngestionProviderPlugin):
    """An ingestion provider that knows nothing about phlo's built-in packages."""

    def __init__(self, findings: Iterable[WorkflowFinding] = ()) -> None:
        self.findings = list(findings)
        self.seen: list[IngestionWorkflow] = []

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(name="fake", version="0")

    def get_decorator(self) -> Callable[..., Any]:
        return fake_decorator

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        return lambda: list(_REGISTERED)

    def check_workflow(self, workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]:
        self.seen.append(workflow)
        return self.findings


class SilentProvider(FakeProvider):
    """A provider that has registered nothing and keeps the default check."""

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        return list


def _use(monkeypatch: pytest.MonkeyPatch, **providers: IngestionProviderPlugin) -> None:
    monkeypatch.setattr(workflow_validation, "_ingestion_providers", lambda: providers)


def _workflow(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "project" / "workflows" / "ingestion" / "shop" / "orders.py"
    path.parent.mkdir(parents=True)
    path.write_text(f"from fake_ingest import fake_decorator\n\n{body}\n", encoding="utf-8")
    return path


def test_check_attributes_assets_to_the_provider_that_registered_them(monkeypatch, tmp_path):
    provider = FakeProvider([WorkflowFinding("warning", "look at this", asset_key="orders")])
    _use(monkeypatch, fake=provider, other=SilentProvider())
    path = _workflow(
        tmp_path, '@fake_decorator("orders", cron="0 2 * * *")\ndef orders():\n    pass'
    )

    check = workflow_validation.check_workflow_file(path)

    assert check.valid
    assert check.providers == ("fake",)
    assert check.asset_keys == ("orders",)
    assert [finding.text() for finding in check.warnings] == ["orders: look at this"]
    assert [asset.key for asset in provider.seen[0].assets] == ["orders"]
    assert provider.seen[0].module.orders.__name__ == "orders"


def test_check_counts_only_assets_the_file_registered(monkeypatch, tmp_path):
    _REGISTERED.append(AssetSpec(key="earlier", group="g", description=None))
    _use(monkeypatch, fake=FakeProvider())
    path = _workflow(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    assert workflow_validation.check_workflow_file(path).asset_keys == ("orders",)
    # Validating again re-imports the file and still finds its own asset.
    assert workflow_validation.check_workflow_file(path).asset_keys == ("orders",)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("def orders():\n    pass", "defines no ingestion workflow"),
        ("raise RuntimeError('broken source')", "RuntimeError: broken source"),
        ('@fake_decorator("orders", cron="0 25 * * *")\ndef orders():\n    pass', "hour field"),
    ],
)
def test_check_reports_errors(monkeypatch, tmp_path, body, message):
    _use(monkeypatch, fake=FakeProvider())
    check = workflow_validation.check_workflow_file(_workflow(tmp_path, body))

    assert not check.valid
    assert message in check.errors[0].text()
    with pytest.raises(workflow_validation.WorkflowValidationError, match=message):
        workflow_validation.validate_workflow_file(check.path)


def test_provider_errors_and_crashes_make_the_workflow_invalid(monkeypatch, tmp_path):
    class Crashes(FakeProvider):
        def check_workflow(self, workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]:
            raise ValueError("cannot read config")

    _use(monkeypatch, fake=Crashes())
    path = _workflow(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    check = workflow_validation.check_workflow_file(path)

    assert [finding.text() for finding in check.errors] == [
        "fake could not check the workflow: ValueError: cannot read config"
    ]


def test_check_without_any_ingestion_provider(monkeypatch, tmp_path):
    _use(monkeypatch)
    path = _workflow(tmp_path, "x = 1")

    assert "No ingestion provider is installed" in (
        workflow_validation.check_workflow_file(path).errors[0].message
    )


def test_missing_file_is_an_error(tmp_path):
    check = workflow_validation.check_workflow_file(tmp_path / "missing.py")
    assert check.errors[0].message == "File does not exist."


@pytest.mark.parametrize(
    ("expression", "valid"),
    [
        ("0 */1 * * *", True),
        ("*/15 9-17 * * 1-5", True),
        ("0 0 1,15 * 0", True),
        ("0 2 * * 7", True),
        ("0 0 * * MON", True),
        ("0 0 * * mon-fri", True),
        ("0 0 1 JAN,jul *", True),
        ("0 0 * * FRI-MON", False),
        ("0 0 * * MONDAY", False),
        ("0 0 JAN * *", False),
        ("0 2 * *", False),
        ("60 * * * *", False),
        ("0 0 0 * *", False),
        ("0 0 * 13 *", False),
        ("0 0 * * 8", False),
        ("*/0 * * * *", False),
        ("5-1 * * * *", False),
    ],
)
def test_cron_problems(expression, valid):
    assert (not workflow_validation.cron_problems(expression)) is valid


def test_cli_check_works_with_any_provider(monkeypatch, tmp_path):
    from click.testing import CliRunner

    _use(monkeypatch, fake=FakeProvider())
    path = _workflow(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    result = CliRunner().invoke(workflow_cli.workflow_group, ["check", str(path)])

    assert result.exit_code == 0, result.output
    assert "Workflow valid" in result.output and "(fake)" in result.output
    assert "Next: phlo materialize orders" in result.output

    broken = tmp_path / "broken.py"
    broken.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(click.ClickException, match="defines no ingestion workflow"):
        workflow_cli._validate_workflow_file(str(broken))


def test_project_schemas_win_over_another_workflows_package(monkeypatch, tmp_path):
    other = tmp_path / "other"
    (other / "workflows").mkdir(parents=True)
    (other / "workflows" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(other))
    _use(monkeypatch, fake=FakeProvider())
    path = _workflow(
        tmp_path,
        "from workflows.schemas.shop import KEY\n\n@fake_decorator(KEY)\ndef orders():\n    pass",
    )
    schema = tmp_path / "project" / "workflows" / "schemas" / "shop.py"
    schema.parent.mkdir(parents=True)
    schema.write_text('KEY = "orders"\n', encoding="utf-8")

    check = workflow_validation.check_workflow_file(path)

    assert check.valid, check.findings
    assert check.asset_keys == ("orders",)
    assert "workflows" not in sys.modules or "other" not in str(sys.modules["workflows"])
