"""Shared ingestion pipeline validation works with any provider by capability."""

from __future__ import annotations

import sys
import types
from typing import TYPE_CHECKING, Any

import click
import pytest

from phlo import pipeline_validation
from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.cli.commands import pipeline as pipeline_cli
from phlo.plugins.base import (
    IngestionPipeline,
    IngestionProviderPlugin,
    PipelineFinding,
    PluginMetadata,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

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
    """Expose the stand-in decorator to pipeline files as ``fake_ingest``."""
    module = types.ModuleType("fake_ingest")
    module.__dict__.update(fake_decorator=fake_decorator)
    monkeypatch.setitem(sys.modules, "fake_ingest", module)


class FakeProvider(IngestionProviderPlugin):
    """An ingestion provider that knows nothing about phlo's built-in packages."""

    def __init__(self, findings: Iterable[PipelineFinding] = ()) -> None:
        self.findings = list(findings)
        self.seen: list[IngestionPipeline] = []

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(name="fake", version="0")

    def get_decorator(self) -> Callable[..., Any]:
        return fake_decorator

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        return lambda: list(_REGISTERED)

    def check_pipeline(self, pipeline: IngestionPipeline) -> Iterable[PipelineFinding]:
        self.seen.append(pipeline)
        return self.findings


class SilentProvider(FakeProvider):
    """A provider that has registered nothing and keeps the default check."""

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        return list


def _use(monkeypatch: pytest.MonkeyPatch, **providers: IngestionProviderPlugin) -> None:
    monkeypatch.setattr(pipeline_validation, "_ingestion_providers", lambda: providers)


def _pipeline(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "project" / "domains" / "shop" / "ingest" / "orders.py"
    path.parent.mkdir(parents=True)
    path.write_text(f"from fake_ingest import fake_decorator\n\n{body}\n", encoding="utf-8")
    return path


def test_check_attributes_assets_to_the_provider_that_registered_them(monkeypatch, tmp_path):
    provider = FakeProvider([PipelineFinding("warning", "look at this", asset_key="orders")])
    _use(monkeypatch, fake=provider, other=SilentProvider())
    path = _pipeline(
        tmp_path, '@fake_decorator("orders", cron="0 2 * * *")\ndef orders():\n    pass'
    )

    check = pipeline_validation.check_pipeline_file(path)

    assert check.valid
    assert check.providers == ("fake",)
    assert check.asset_keys == ("orders",)
    assert [finding.text() for finding in check.warnings] == ["orders: look at this"]
    assert [asset.key for asset in provider.seen[0].assets] == ["orders"]
    assert provider.seen[0].module.orders.__name__ == "orders"


def test_check_counts_only_assets_the_file_registered(monkeypatch, tmp_path):
    _REGISTERED.append(AssetSpec(key="earlier", group="g", description=None))
    _use(monkeypatch, fake=FakeProvider())
    path = _pipeline(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    assert pipeline_validation.check_pipeline_file(path).asset_keys == ("orders",)
    # Validating again re-imports the file and still finds its own asset.
    assert pipeline_validation.check_pipeline_file(path).asset_keys == ("orders",)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("def orders():\n    pass", "defines no ingestion pipeline"),
        ("raise RuntimeError('broken source')", "RuntimeError: broken source"),
        ('@fake_decorator("orders", cron="0 25 * * *")\ndef orders():\n    pass', "hour field"),
    ],
)
def test_check_reports_errors(monkeypatch, tmp_path, body, message):
    _use(monkeypatch, fake=FakeProvider())
    check = pipeline_validation.check_pipeline_file(_pipeline(tmp_path, body))

    assert not check.valid
    assert message in check.errors[0].text()
    with pytest.raises(pipeline_validation.PipelineValidationError, match=message):
        pipeline_validation.validate_pipeline_file(check.path)


def test_provider_errors_and_crashes_make_the_pipeline_invalid(monkeypatch, tmp_path):
    class Crashes(FakeProvider):
        def check_pipeline(self, pipeline: IngestionPipeline) -> Iterable[PipelineFinding]:
            raise ValueError("cannot read config")

    _use(monkeypatch, fake=Crashes())
    path = _pipeline(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    check = pipeline_validation.check_pipeline_file(path)

    assert [finding.text() for finding in check.errors] == [
        "fake could not check the pipeline: ValueError: cannot read config"
    ]


def test_check_without_any_ingestion_provider(monkeypatch, tmp_path):
    _use(monkeypatch)
    path = _pipeline(tmp_path, "x = 1")

    assert "No ingestion package is installed" in (
        pipeline_validation.check_pipeline_file(path).errors[0].message
    )


def test_missing_file_is_an_error(tmp_path):
    check = pipeline_validation.check_pipeline_file(tmp_path / "missing.py")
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
    assert (not pipeline_validation.cron_problems(expression)) is valid


def test_cli_check_works_with_any_provider(monkeypatch, tmp_path):
    from click.testing import CliRunner

    _use(monkeypatch, fake=FakeProvider())
    path = _pipeline(tmp_path, '@fake_decorator("orders")\ndef orders():\n    pass')

    result = CliRunner().invoke(pipeline_cli.pipeline_group, ["check", str(path)])

    assert result.exit_code == 0, result.output
    assert "Pipeline valid" in result.output and "(fake)" in result.output
    assert "Next: phlo run orders" in result.output

    broken = tmp_path / "broken.py"
    broken.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(click.ClickException, match="defines no ingestion pipeline"):
        pipeline_cli._validate_pipeline_file(str(broken))


def test_project_schemas_win_over_another_pipelines_package(monkeypatch, tmp_path):
    other = tmp_path / "other"
    (other / "domains").mkdir(parents=True)
    (other / "domains" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(other))
    _use(monkeypatch, fake=FakeProvider())
    path = _pipeline(
        tmp_path,
        "from domains.shop.schemas import KEY\n\n@fake_decorator(KEY)\ndef orders():\n    pass",
    )
    schema = tmp_path / "project" / "domains" / "shop" / "schemas.py"
    schema.parent.mkdir(parents=True, exist_ok=True)
    schema.write_text('KEY = "orders"\n', encoding="utf-8")

    check = pipeline_validation.check_pipeline_file(path)

    assert check.valid, check.findings
    assert check.asset_keys == ("orders",)
    assert "domains" not in sys.modules or "other" not in str(sys.modules["domains"])
